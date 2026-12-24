"""CA-7 İş Akışı Yöneticisi — FastAPI arka uç sunucusu."""

from __future__ import annotations

import os
import tempfile
import threading
import time
from collections import defaultdict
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


def agac_katmanla(
    agac_veri: dict[str, Any],
    isaret: int,
    maks_seviye: int | None = None,
    beraber_calismaz_goster: bool = True,
) -> tuple[dict[str, dict[str, Any]], list[tuple[str, str, bool, bool]]]:
    """Ağacı benzersiz düğümlere ve ileri akan (kaynak, hedef, dongu, bc) kenarlarına çevirir."""
    dugumler: dict[str, dict[str, Any]] = {}
    kenarlar: set[tuple[str, str, bool, bool]] = set()
    yan_onek = "on:" if isaret < 0 else "dev:"

    def _gez(
        d: dict[str, Any],
        seviye: int,
        ebeveyn_key: str | None,
        ebeveyn_bc: bool = False,
    ) -> None:
        if maks_seviye is not None and seviye > maks_seviye:
            return
        ad = str(d["job_adi"])
        dongu = bool(d.get("dongu", False))
        bc = bool(d.get("beraber_calismaz", beraber_calismaz_mi(ad)))
        if not beraber_calismaz_goster and seviye > 0 and bc:
            return
        anahtar = f"{yan_onek}{ad}" if (seviye > 0 and bc) else ad
        onceki = dugumler.get(anahtar)
        if onceki is None or seviye > onceki["seviye"]:
            dugumler[anahtar] = {
                "id": anahtar,
                "job_adi": ad,
                "seviye": seviye,
                "katman": seviye * isaret,
                "zaman_ozeti": str(d.get("zaman_ozeti", "") or "-"),
                "tur": str(d.get("tur", "") or "-"),
                "aktif": bool(d.get("aktif", True)),
                "dongu": dongu or (bool(onceki["dongu"]) if onceki else False),
                "beraber_calismaz": bc or (bool(onceki.get("beraber_calismaz", False)) if onceki else False),
            }
        else:
            onceki["dongu"] = bool(onceki["dongu"]) or dongu
            onceki["beraber_calismaz"] = bool(onceki.get("beraber_calismaz", False)) or bc
        if ebeveyn_key is not None:
            kenar_bc = bc or ebeveyn_bc
            if isaret < 0:
                kenarlar.add((anahtar, ebeveyn_key, dongu, kenar_bc))
            else:
                kenarlar.add((ebeveyn_key, anahtar, dongu, kenar_bc))
        if not dongu and (maks_seviye is None or seviye < maks_seviye):
            for c in d.get("cocuklar", []):
                _gez(c, seviye + 1, anahtar, bc)

    _gez(agac_veri["kok"], 0, None, False)
    return dugumler, sorted(kenarlar)


def sema_verisi_uret(
    detay: dict[str, Any],
    derinlik: str = "oto",
    bc_goster: bool = True,
) -> dict[str, Any]:
    """60 FPS HTML5 Canvas grafı için katmanlı düğüm ve kenar listesini üretir."""
    is_b = detay["is"]
    secili_job = str(is_b["job_adi"])
    on_n = int(detay["on_sart_agaci"]["toplam_bagli_is"])
    dev_n = int(detay["devam_agaci"]["toplam_bagli_is"])
    on_bc = int(detay["on_sart_agaci"].get("beraber_calismaz_sayisi", 0))
    dev_bc = int(detay["devam_agaci"].get("beraber_calismaz_sayisi", 0))
    toplam_bagli = on_n + dev_n + on_bc + dev_bc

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

    on_dugum, on_kenar = agac_katmanla(
        detay["on_sart_agaci"], -1, maks_seviye=maks_seviye, beraber_calismaz_goster=bc_goster
    )
    dev_dugum, dev_kenar = agac_katmanla(
        detay["devam_agaci"], 1, maks_seviye=maks_seviye, beraber_calismaz_goster=bc_goster
    )

    tum_dugum: dict[str, dict[str, Any]] = {}
    for k, v in on_dugum.items():
        tum_dugum[k] = {**v, "rol": "on"}
    for k, v in dev_dugum.items():
        if k not in tum_dugum or k == secili_job:
            tum_dugum[k] = {**v, "rol": "devam"}

    tum_dugum[secili_job] = {
        "id": secili_job,
        "job_adi": secili_job,
        "seviye": 0,
        "katman": 0,
        "zaman_ozeti": str(is_b.get("zaman_ozeti", "-") or "-"),
        "tur": str(is_b.get("tur", "-") or "-"),
        "aktif": bool(is_b.get("aktif", True)),
        "dongu": False,
        "beraber_calismaz": beraber_calismaz_mi(secili_job),
        "rol": "secili",
    }

    # Katman içi sıralama (normal işler üstte, '/' işler altta)
    katman_gruplari: dict[int, list[str]] = defaultdict(list)
    for k, v in tum_dugum.items():
        katman_gruplari[int(v["katman"])].append(k)

    kart_g, kart_y, yatay_aralik, dikey_aralik = 216, 82, 76, 22
    dugum_listesi: list[dict[str, Any]] = []
    normal_adaylar: list[tuple[int, int, str]] = []

    for katman, anahtarlar in sorted(katman_gruplari.items()):
        anahtarlar.sort(
            key=lambda k: (
                1 if tum_dugum[k].get("beraber_calismaz") else 0,
                str(tum_dugum[k].get("job_adi", k)),
            )
        )
        toplam_y = len(anahtarlar) * kart_y + (len(anahtarlar) - 1) * dikey_aralik
        bas_y = -toplam_y / 2.0
        x = katman * (kart_g + yatay_aralik)
        for idx, anahtar in enumerate(anahtarlar):
            v = tum_dugum[anahtar]
            y = bas_y + idx * (kart_y + dikey_aralik)
            dugum_listesi.append({**v, "x": x, "y": y})
            if not v.get("beraber_calismaz"):
                normal_adaylar.append((katman, idx, anahtar))

    if normal_adaylar:
        ilk_id = min(normal_adaylar, key=lambda t: (t[0], t[1]))[2]
        son_id = min(normal_adaylar, key=lambda t: (-t[0], t[1]))[2]
    else:
        ilk_id = secili_job
        son_id = secili_job

    tum_kenar = sorted({*on_kenar, *dev_kenar})
    kenar_listesi = [
        {"kaynak": k, "hedef": h, "dongu": d, "beraber_calismaz": bc}
        for k, h, d, bc in tum_kenar
        if k in tum_dugum and h in tum_dugum
    ]

    return {
        "secili_id": secili_job,
        "ilk_id": ilk_id,
        "son_id": son_id,
        "on_sart_toplam": on_n,
        "devam_toplam": dev_n,
        "beraber_calismaz_toplam": on_bc + dev_bc,
        "maks_seviye": maks_seviye,
        "oto_kisitlandi": oto_kisitlandi,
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
        try:
            detay = ca7_db.is_detay(hedef, schid=schid or None)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=f"İş bulunamadı: {hedef}") from exc

        zaman_satirlar = []
        for z in detay["zamanlamalar"]:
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

        sema = sema_verisi_uret(detay, derinlik=derinlik, bc_goster=bc_goster)
        return {
            "is": detay["is"],
            "schidler": detay["schidler"],
            "aktif_schid": detay["aktif_schid"],
            "dogrudan_on_sart_sayisi": len(detay["dogrudan_on_sartlar"]),
            "dogrudan_devam_sayisi": len(detay["dogrudan_devamlar"]),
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
