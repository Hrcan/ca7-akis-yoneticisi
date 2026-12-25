"""CA-7 İş Akışı Yöneticisi — FastAPI arka uç sunucusu."""

from __future__ import annotations

import os
import tempfile
import threading
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import __version__
from app.ca7.db import CA7Veritabani
from app.ca7.graf import beraber_calismaz_mi
from app.ca7.parser import ca7_dosya_ayristir, ca7_metin_ayristir, saat_bicimle
from app.ca7.sablon import ca7_akis_excel_olustur, ca7_akis_metni_uret
from app.sabitler import ASSETS_DIZINI, WEB_DIZINI

OTO_DERINLIK_ESIK = 80
OTO_VARSAYILAN_SEVIYE = 3


def _bfs_taraf_katmanla(
    baslangic: str,
    komsu_haritasi: dict[str, list[str]],
    maks_derinlik: int | None = None,
    bc_goster: bool = True,
) -> tuple[dict[str, int], list[tuple[str, str, bool]], int, int]:
    """
    Seçili işten başlayarak en kısa mesafeye (BFS) göre düğüm seviyelerini ve ileri kenarları hesaplar.
    Dönüş: (mesafeler{job: seviye}, kenarlar[(yakin_job, uzak_job, bc)], normal_sayisi, bc_sayisi)
    - '/' önekli (beraber çalışmaz) düğümler yaprak bırakılır, alt dalları açılmaz.
    - Her kenar kesinlikle seviye d -> d+1 (veya daha küçük seviye -> daha büyük seviye) yönündedir.
    """
    kok_bc = beraber_calismaz_mi(baslangic)
    mesafe: dict[str, int] = {baslangic: 0}
    kuyruk: deque[str] = deque([baslangic])
    bc_kume: set[str] = set()
    normal_kume: set[str] = set()

    while kuyruk:
        cur = kuyruk.popleft()
        d = mesafe[cur]
        if maks_derinlik is not None and d >= maks_derinlik:
            continue
        if d > 0 and beraber_calismaz_mi(cur):
            continue
        if kok_bc and d >= 1:
            continue
        for komsu in sorted(set(komsu_haritasi.get(cur, []))):
            if komsu == baslangic:
                continue
            komsu_bc = beraber_calismaz_mi(komsu)
            if komsu_bc:
                bc_kume.add(komsu)
                if not bc_goster:
                    continue
            if komsu not in mesafe:
                mesafe[komsu] = d + 1
                if not komsu_bc:
                    normal_kume.add(komsu)
                    kuyruk.append(komsu)

    # Sadece kesinlikle ileri (mesafe[u] < mesafe[v]) akan kenarları ekle
    kenarlar: set[tuple[str, str, bool]] = set()
    for u, du in mesafe.items():
        if du > 0 and beraber_calismaz_mi(u):
            continue
        if kok_bc and du >= 1:
            continue
        for v in komsu_haritasi.get(u, []):
            dv = mesafe.get(v)
            if dv is not None and dv > du:
                kenarlar.add((u, v, beraber_calismaz_mi(u) or beraber_calismaz_mi(v)))

    return mesafe, sorted(kenarlar), len(normal_kume), len(bc_kume)


def _kritik_yol_taraf(
    baslangic: str,
    mesafe: dict[str, int],
    kenarlar: list[tuple[str, str, bool]],
    dongu_refler: set[str],
) -> list[str]:
    """
    Katmanlı DAG üzerinde seçili işten başlayarak en uzun (ana) normal iş zincirini bulur.
    Dönüş: [baslangic, adim1, adim2, ...] (normal işler; beraber çalışmaz ve döngü ref hariç).
    """
    ileri: dict[str, list[str]] = defaultdict(list)
    for u, v, bc in kenarlar:
        if bc or v in dongu_refler or beraber_calismaz_mi(v):
            continue
        if mesafe.get(v, 0) > mesafe.get(u, 0):
            ileri[u].append(v)

    memo: dict[str, tuple[int, int, str, list[str]]] = {}

    def _en_uzun(node: str) -> tuple[int, int, str, list[str]]:
        if node in memo:
            return memo[node]
        cocuklar = sorted(set(ileri.get(node, [])))
        if not cocuklar:
            res = (0, 0, node, [node])
            memo[node] = res
            return res
        en_iyi: tuple[int, int, str, list[str]] | None = None
        for c in cocuklar:
            uzunluk, derece, son_ad, yol = _en_uzun(c)
            aday = (uzunluk + 1, derece + len(cocuklar), son_ad, [node, *yol])
            if en_iyi is None or (aday[0], aday[1], -len(aday[2]), aday[2]) > (
                en_iyi[0], en_iyi[1], -len(en_iyi[2]), en_iyi[2]
            ):
                en_iyi = aday
        memo[node] = en_iyi or (0, 0, node, [node])
        return memo[node]

    return _en_uzun(baslangic)[3]


def sema_verisi_uret(
    secili_job: str,
    is_bilgileri: dict[str, dict[str, Any]],
    on_komsu: dict[str, list[str]],
    dev_komsu: dict[str, list[str]],
    derinlik: str = "oto",
    bc_goster: bool = True,
) -> dict[str, Any]:
    """
    Sabit BFS katmanlaması + on/dev taraf izolasyonu + Kritik Yol (Ana Akış) ile
    60 FPS HTML5 Canvas graf verisini üretir.
    """
    # Önce tam toplamları (sınırsız BFS ile) hızlıca hesapla
    _, _, on_toplam_normal, on_toplam_bc = _bfs_taraf_katmanla(
        secili_job, on_komsu, maks_derinlik=300, bc_goster=True
    )
    _, _, dev_toplam_normal, dev_toplam_bc = _bfs_taraf_katmanla(
        secili_job, dev_komsu, maks_derinlik=300, bc_goster=True
    )
    toplam_bagli = on_toplam_normal + dev_toplam_normal + on_toplam_bc + dev_toplam_bc

    oto_kisitlandi = False
    maks_seviye: int | None = None
    if derinlik == "oto":
        if toplam_bagli > OTO_DERINLIK_ESIK:
            maks_seviye = OTO_VARSAYILAN_SEVIYE
            oto_kisitlandi = True
    elif derinlik.isdigit():
        val = int(derinlik)
        if val > 0:
            maks_seviye = val

    on_mesafe, on_kenar_ham, _, _ = _bfs_taraf_katmanla(
        secili_job, on_komsu, maks_derinlik=maks_seviye or 300, bc_goster=bc_goster
    )
    dev_mesafe, dev_kenar_ham, _, _ = _bfs_taraf_katmanla(
        secili_job, dev_komsu, maks_derinlik=maks_seviye or 300, bc_goster=bc_goster
    )

    # Karşı tarafta daha yakın seviyede bulunan işleri döngü referansı olarak işaretle
    on_dongu_ref: set[str] = set()
    dev_dongu_ref: set[str] = set()
    for job, d_on in on_mesafe.items():
        if d_on == 0 or beraber_calismaz_mi(job):
            continue
        d_dev = dev_mesafe.get(job)
        if d_dev is not None and d_dev > 0:
            if d_dev <= d_on:
                on_dongu_ref.add(job)
            else:
                dev_dongu_ref.add(job)

    # Kritik Yol (Ana Akış): Sol en uzun zincir + Seçili İş + Sağ en uzun zincir
    sol_kritik_ham = _kritik_yol_taraf(secili_job, on_mesafe, on_kenar_ham, on_dongu_ref)
    sag_kritik_ham = _kritik_yol_taraf(secili_job, dev_mesafe, dev_kenar_ham, dev_dongu_ref)

    sol_kritik_ids = [f"on:{j}" for j in reversed(sol_kritik_ham[1:])]
    sag_kritik_ids = [f"dev:{j}" for j in sag_kritik_ham[1:]]
    kritik_id_zincir = [*sol_kritik_ids, secili_job, *sag_kritik_ids]
    kritik_id_set = set(kritik_id_zincir)
    kritik_kenar_set = {
        (kritik_id_zincir[i], kritik_id_zincir[i + 1])
        for i in range(len(kritik_id_zincir) - 1)
    }
    kritik_zincir_adlar = [
        *reversed(sol_kritik_ham[1:]),
        secili_job,
        *sag_kritik_ham[1:],
    ]

    # Düğümleri oluştur (on: ve dev: kesinlikle izole!)
    tum_dugum: dict[str, dict[str, Any]] = {}

    def _bilgi(job: str) -> dict[str, Any]:
        return is_bilgileri.get(
            job, {"job_adi": job, "zaman_ozeti": "-", "tur": "REF", "aktif": True}
        )

    is_b = _bilgi(secili_job)
    tum_dugum[secili_job] = {
        "id": secili_job,
        "job_adi": secili_job,
        "seviye": 0,
        "katman": 0,
        "zaman_ozeti": str(is_b.get("zaman_ozeti", "-") or "-"),
        "tur": str(is_b.get("tur", "-") or "-"),
        "aktif": bool(is_b.get("aktif", True)),
        "dongu": False,
        "dongu_ref": False,
        "beraber_calismaz": beraber_calismaz_mi(secili_job),
        "kritik": True,
        "rol": "secili",
    }

    for job, d in on_mesafe.items():
        if d == 0:
            continue
        b = _bilgi(job)
        nid = f"on:{job}"
        tum_dugum[nid] = {
            "id": nid,
            "job_adi": job,
            "seviye": d,
            "katman": -d,
            "zaman_ozeti": str(b.get("zaman_ozeti", "-") or "-"),
            "tur": str(b.get("tur", "-") or "-"),
            "aktif": bool(b.get("aktif", True)),
            "dongu": False,
            "dongu_ref": job in on_dongu_ref,
            "beraber_calismaz": beraber_calismaz_mi(job),
            "kritik": nid in kritik_id_set,
            "rol": "on",
        }

    for job, d in dev_mesafe.items():
        if d == 0:
            continue
        b = _bilgi(job)
        nid = f"dev:{job}"
        tum_dugum[nid] = {
            "id": nid,
            "job_adi": job,
            "seviye": d,
            "katman": d,
            "zaman_ozeti": str(b.get("zaman_ozeti", "-") or "-"),
            "tur": str(b.get("tur", "-") or "-"),
            "aktif": bool(b.get("aktif", True)),
            "dongu": False,
            "dongu_ref": job in dev_dongu_ref,
            "beraber_calismaz": beraber_calismaz_mi(job),
            "kritik": nid in kritik_id_set,
            "rol": "devam",
        }

    # Kenarları soldan sağa yönlü olarak oluştur
    kenar_listesi: list[dict[str, Any]] = []
    eklenen_kenar: set[tuple[str, str]] = set()

    for yakin, uzak, bc in on_kenar_ham:
        k_id = f"on:{uzak}"
        h_id = secili_job if yakin == secili_job else f"on:{yakin}"
        if k_id in tum_dugum and h_id in tum_dugum and (k_id, h_id) not in eklenen_kenar:
            eklenen_kenar.add((k_id, h_id))
            kenar_listesi.append(
                {
                    "kaynak": k_id,
                    "hedef": h_id,
                    "dongu": bool(tum_dugum[k_id]["dongu_ref"]),
                    "beraber_calismaz": bc,
                    "kritik": (k_id, h_id) in kritik_kenar_set,
                }
            )

    for yakin, uzak, bc in dev_kenar_ham:
        k_id = secili_job if yakin == secili_job else f"dev:{yakin}"
        h_id = f"dev:{uzak}"
        if k_id in tum_dugum and h_id in tum_dugum and (k_id, h_id) not in eklenen_kenar:
            eklenen_kenar.add((k_id, h_id))
            kenar_listesi.append(
                {
                    "kaynak": k_id,
                    "hedef": h_id,
                    "dongu": bool(tum_dugum[h_id]["dongu_ref"]),
                    "beraber_calismaz": bc,
                    "kritik": (k_id, h_id) in kritik_kenar_set,
                }
            )

    # Katmanlara göre dikey yerleşim (Kritik yol üstte, normal işler ortada, döngü/beraber çalışmaz altta)
    katman_gruplari: dict[int, list[str]] = defaultdict(list)
    for k, v in tum_dugum.items():
        katman_gruplari[int(v["katman"])].append(k)

    kart_g, kart_y, yatay_aralik, dikey_aralik = 216, 82, 76, 22
    dugum_listesi: list[dict[str, Any]] = []
    katman_basliklari: list[dict[str, Any]] = []
    normal_adaylar: list[tuple[int, int, str]] = []

    for katman, anahtarlar in sorted(katman_gruplari.items()):
        anahtarlar.sort(
            key=lambda k: (
                0 if tum_dugum[k].get("kritik") else 1,
                1 if tum_dugum[k].get("beraber_calismaz") else 0,
                1 if tum_dugum[k].get("dongu_ref") else 0,
                str(tum_dugum[k].get("job_adi", k)),
            )
        )
        toplam_y = len(anahtarlar) * kart_y + (len(anahtarlar) - 1) * dikey_aralik
        bas_y = -toplam_y / 2.0
        x = katman * (kart_g + yatay_aralik)
        baslik = (
            "SEÇİLİ İŞ"
            if katman == 0
            else (f"ÖN ŞART S{abs(katman)}" if katman < 0 else f"DEVAM S{katman}")
        )
        katman_basliklari.append({"katman": katman, "x": x, "y": bas_y - 22, "baslik": baslik})

        for idx, anahtar in enumerate(anahtarlar):
            v = tum_dugum[anahtar]
            y = bas_y + idx * (kart_y + dikey_aralik)
            dugum_listesi.append({**v, "x": x, "y": y})
            if not v.get("beraber_calismaz") and not v.get("dongu_ref"):
                normal_adaylar.append((katman, idx, anahtar))

    if normal_adaylar:
        ilk_id = min(normal_adaylar, key=lambda t: (t[0], t[1]))[2]
        son_id = min(normal_adaylar, key=lambda t: (-t[0], t[1]))[2]
    else:
        ilk_id = secili_job
        son_id = secili_job

    return {
        "secili_id": secili_job,
        "ilk_id": ilk_id,
        "son_id": son_id,
        "on_sart_toplam": on_toplam_normal,
        "devam_toplam": dev_toplam_normal,
        "beraber_calismaz_toplam": on_toplam_bc + dev_toplam_bc,
        "maks_seviye": maks_seviye,
        "oto_kisitlandi": oto_kisitlandi,
        "kritik_zincir": kritik_zincir_adlar,
        "katmanlar": katman_basliklari,
        "dugumler": dugum_listesi,
        "kenarlar": kenar_listesi,
    }


class SabitDosyaIstegi(BaseModel):
    yol: str


def uygulama_olustur(db_yolu: Path | str | None = None) -> FastAPI:
    app = FastAPI(title="CA-7 İş Akışı Yöneticisi", version=__version__)
    ca7_db = CA7Veritabani(db_yolu)
    app.state.ca7_db = ca7_db

    if WEB_DIZINI.exists():
        app.mount("/static", StaticFiles(directory=str(WEB_DIZINI)), name="static")
    if ASSETS_DIZINI.exists():
        app.mount("/assets", StaticFiles(directory=str(ASSETS_DIZINI)), name="assets")

    @app.get("/", response_class=HTMLResponse)
    def ana_sayfa() -> HTMLResponse:
        index_yol = WEB_DIZINI / "index.html"
        if not index_yol.exists():
            return HTMLResponse("<h1>Web arayüz dosyası bulunamadı.</h1>", status_code=500)
        return HTMLResponse(index_yol.read_text(encoding="utf-8"))

    @app.get("/api/ozet")
    def ozet_getir() -> dict[str, Any]:
        ozet = ca7_db.ozet_istatistikler()
        ozet["surum"] = __version__
        ozet["sabit_dosya_yolu"] = ca7_db.ayar_getir("sabit_dosya_yolu", "")
        return ozet

    @app.get("/api/isler")
    def isleri_listele(
        arama: str = Query("", description="Job adı arama"),
        sadece_aktif: bool = Query(False),
        sadece_bagli: bool = Query(False),
        bc_goster: bool = Query(False),
        offset: int = Query(0, ge=0),
        limit: int = Query(500, ge=1, le=20000),
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        satirlar = ca7_db.is_listele(
            arama=arama,
            sadece_aktif=sadece_aktif,
            sadece_bagli=sadece_bagli,
            beraber_calismaz_goster=bc_goster,
        )
        toplam = len(satirlar)
        dilim = satirlar[offset : offset + limit]
        return {
            "toplam": toplam,
            "offset": offset,
            "limit": limit,
            "sure_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            "satirlar": dilim,
        }

    @app.get("/api/is/{job_adi:path}/agac")
    def is_agaci_getir(job_adi: str, schid: str = Query("")) -> dict[str, Any]:
        hedef = job_adi.strip().upper()
        try:
            detay = ca7_db.is_detay(hedef, schid=schid or None)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=f"İş bulunamadı: {hedef}") from exc
        return {
            "on_sart_agaci": detay["on_sart_agaci"],
            "devam_agaci": detay["devam_agaci"],
        }

    @app.get("/api/is/{job_adi:path}/sablon.txt", response_class=PlainTextResponse)
    def is_sablon_txt(job_adi: str, schid: str = Query("")) -> PlainTextResponse:
        hedef = job_adi.strip().upper()
        try:
            detay = ca7_db.is_detay(hedef, schid=schid or None)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=f"İş bulunamadı: {hedef}") from exc
        metin = ca7_akis_metni_uret(detay)
        guvenli_ad = hedef.replace("/", "_")
        return PlainTextResponse(
            metin,
            headers={"Content-Disposition": f'inline; filename="CA7_Akis_{guvenli_ad}.txt"'},
        )

    @app.get("/api/is/{job_adi:path}/sablon.xlsx")
    def is_sablon_xlsx(job_adi: str, schid: str = Query("")) -> FileResponse:
        hedef = job_adi.strip().upper()
        try:
            detay = ca7_db.is_detay(hedef, schid=schid or None)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=f"İş bulunamadı: {hedef}") from exc
        guvenli_ad = hedef.replace("/", "_")
        gecici_dir = Path(tempfile.gettempdir()) / "ca7_akis_export"
        gecici_dir.mkdir(parents=True, exist_ok=True)
        dosya = gecici_dir / f"CA7_Akis_{guvenli_ad}.xlsx"
        ca7_akis_excel_olustur(dosya, detay)
        return FileResponse(
            path=str(dosya),
            filename=f"CA7_Akis_{guvenli_ad}.xlsx",
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    @app.get("/api/is/{job_adi:path}")
    def is_detay_getir(
        job_adi: str,
        schid: str = Query(""),
        derinlik: str = Query("oto"),
        bc_goster: bool = Query(True),
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        hedef = job_adi.strip().upper()
        # Beraber çalışmaz (/JCL) tıklandıysa asıl iş varsa ona yönlendir
        if beraber_calismaz_mi(hedef):
            asil = hedef.lstrip("/")
            if asil and ca7_db.is_var_mi(asil):
                hedef = asil
        schid_temiz = schid.strip() if schid else ""
        is_bilgileri, on_komsu, dev_komsu, zaman_map = ca7_db.komsu_haritalari(schid_temiz or None)
        if hedef not in is_bilgileri:
            raise HTTPException(status_code=404, detail=f"İş bulunamadı: {hedef}")

        zamanlar_ham = zaman_map.get(hedef, [])
        zaman_satirlar = []
        for z in zamanlar_ham:
            tekrar = "-"
            if z.get("repeat_int"):
                tekrar = (
                    f"Her {saat_bicimle(z['repeat_int'])} "
                    f"(x{z.get('repeat_count', '')}, bitiş {saat_bicimle(z.get('repeat_stop', ''))})"
                )
            gun_ay = str(z.get("gunler", ""))
            if z.get("aylar"):
                gun_ay += f" | Ay: {z['aylar']}"
            if z.get("haftalar"):
                gun_ay += f" | Hafta: {z['haftalar']}"
            zaman_satirlar.append(
                {
                    "schid": str(z.get("schid", "")),
                    "startm": saat_bicimle(z.get("startm", "")) or "-",
                    "subtm": saat_bicimle(z.get("subtm", "")) or "-",
                    "dotm": saat_bicimle(z.get("dotm", "")) or "-",
                    "leadtm": saat_bicimle(z.get("leadtm", "")) or "-",
                    "tekrar": tekrar,
                    "periyot": str(z.get("periyot_tipi", "") or "-"),
                    "gun_ay": gun_ay or "-",
                }
            )

        tum_schidler = sorted(
            {str(z.get("schid", "")) for z in zamanlar_ham if z.get("schid")}
        )
        sema = sema_verisi_uret(
            hedef,
            is_bilgileri,
            on_komsu,
            dev_komsu,
            derinlik=derinlik,
            bc_goster=bc_goster,
        )
        return {
            "is": is_bilgileri[hedef],
            "schidler": tum_schidler,
            "aktif_schid": schid_temiz,
            "dogrudan_on_sart_sayisi": len(set(on_komsu.get(hedef, []))),
            "dogrudan_devam_sayisi": len(set(dev_komsu.get(hedef, []))),
            "zamanlamalar": zaman_satirlar,
            "sema": sema,
            "sure_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        }

    @app.get("/api/silinenler")
    def silinenleri_listele(limit: int = Query(500, ge=1, le=5000)) -> dict[str, Any]:
        satirlar = ca7_db.silinen_listele(limit=limit)
        return {"toplam": len(satirlar), "satirlar": satirlar}

    @app.post("/api/yukle")
    async def dosya_yukle(
        dosya: UploadFile = File(...),
        temizle: bool = Form(True),
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        ham = await dosya.read()
        if not ham:
            raise HTTPException(status_code=400, detail="Boş dosya yüklendi.")
        metin = ""
        for enc in ("utf-8-sig", "cp1254", "latin-1"):
            try:
                metin = ham.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if not metin:
            metin = ham.decode("utf-8", errors="replace")

        veri = ca7_metin_ayristir(metin, kaynak_dosya=dosya.filename or "yuklenen.txt")
        if not veri.get("isler"):
            raise HTTPException(
                status_code=400,
                detail="Dosyada geçerli IBM CA-7 LJOB kaydı bulunamadı.",
            )
        sonuc = ca7_db.veri_yukle(veri, temizle=temizle)
        sonuc["sure_ms"] = round((time.perf_counter() - t0) * 1000.0, 1)
        sonuc["dosya_adi"] = dosya.filename or "yuklenen.txt"
        return sonuc

    @app.post("/api/sabit-dosya")
    def sabit_dosya_kaydet(istek: SabitDosyaIstegi) -> dict[str, str]:
        yol = istek.yol.strip()
        if yol and not Path(yol).exists():
            raise HTTPException(status_code=400, detail=f"Dosya bulunamadı: {yol}")
        ca7_db.ayar_kaydet("sabit_dosya_yolu", yol)
        return {"sabit_dosya_yolu": yol}

    @app.post("/api/senkronize")
    def sabit_dosya_senkronize() -> dict[str, Any]:
        t0 = time.perf_counter()
        yol = ca7_db.ayar_getir("sabit_dosya_yolu", "").strip()
        if not yol:
            raise HTTPException(status_code=400, detail="Önce sabit CA-7 dosya yolunu kaydedin.")
        if not Path(yol).exists():
            raise HTTPException(status_code=404, detail=f"Sabit dosya bulunamadı: {yol}")
        veri = ca7_dosya_ayristir(yol)
        sonuc = ca7_db.senkronize_et(veri)
        sonuc["sure_ms"] = round((time.perf_counter() - t0) * 1000.0, 1)
        sonuc["dosya_adi"] = Path(yol).name
        return sonuc

    @app.post("/api/temizle")
    def veriyi_temizle() -> dict[str, str]:
        ca7_db.tumunu_temizle()
        return {"durum": "temizlendi"}

    @app.post("/api/kapat")
    def uygulamayi_kapat() -> dict[str, str]:
        def _cik() -> None:
            time.sleep(0.3)
            os._exit(0)

        threading.Thread(target=_cik, daemon=True).start()
        return {"durum": "kapatiliyor"}

    return app
