"""CA-7 iş akışı için okunaklı metin ve Excel (.xlsx) şablon üreticileri."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from app.ca7.graf import beraber_calismaz_mi
from app.ca7.parser import saat_bicimle
def _hucre_guvenli(deger: Any) -> Any:
    """Excel formül enjeksiyonuna karşı tehlikeli önekleri etkisizleştirir."""
    if isinstance(deger, str) and deger and deger[0] in ("=", "+", "-", "@"):
        return f"'{deger}"
    return deger


def _agac_satirlari(agac_veri: dict[str, Any]) -> list[str]:
    """Ağaç yapısını ├─ / └─ girintili okunaklı metin satırlarına dönüştürür."""
    satirlar: list[str] = []

    def _yaz(dugum: dict[str, Any], onek: str, son_mu: bool, kok_mu: bool) -> None:
        ad = dugum["job_adi"]
        bc = bool(dugum.get("beraber_calismaz", beraber_calismaz_mi(ad)))
        if dugum.get("dongu"):
            etiket = f"{ad} [DÖNGÜ]"
        elif bc:
            etiket = f"{ad} [BERABER ÇALIŞMAZ]"
        else:
            etiket = ad
        saat = dugum.get("zaman_ozeti", "")
        tur = dugum.get("tur", "")
        ek_parca = []
        if saat and saat != "Zamanlama yok":
            ek_parca.append(saat)
        if tur and tur not in ("ALL", "") and not (bc and tur == "REF"):
            ek_parca.append(tur)
        ek = f"  ({', '.join(ek_parca)})" if ek_parca else ""
        if kok_mu:
            satirlar.append(f"[S0] {etiket}{ek}")
            yeni_onek = ""
        else:
            bag = "└─ " if son_mu else "├─ "
            seviye = dugum.get("derinlik", 0)
            satirlar.append(f"{onek}{bag}[S{seviye}] {etiket}{ek}")
            yeni_onek = onek + ("   " if son_mu else "│  ")

        cocuklar = dugum.get("cocuklar", [])
        for idx, cocuk in enumerate(cocuklar):
            _yaz(cocuk, yeni_onek, idx == len(cocuklar) - 1, False)

    _yaz(agac_veri["kok"], "", True, True)
    return satirlar


def _agac_duz_liste(agac_veri: dict[str, Any], yon_etiket: str) -> list[dict[str, Any]]:
    """Ağaç düğümlerini Excel tablosu için düz (sıralı) listeye çevirir."""
    liste: list[dict[str, Any]] = []

    def _gez(dugum: dict[str, Any], ebeveyn: str) -> None:
        seviye = int(dugum.get("derinlik", 0))
        if seviye > 0:
            ad = dugum["job_adi"]
            bc = bool(dugum.get("beraber_calismaz", beraber_calismaz_mi(ad)))
            if dugum.get("dongu"):
                durum = "DÖNGÜ"
            elif bc:
                durum = "Beraber Çalışmaz"
            else:
                durum = "Aktif" if dugum.get("aktif", True) else "Pasif"
            liste.append(
                {
                    "yon": yon_etiket,
                    "seviye": f"S{seviye}",
                    "ebeveyn": ebeveyn,
                    "job_adi": ad,
                    "tur": dugum.get("tur", ""),
                    "durum": durum,
                    "zaman_ozeti": dugum.get("zaman_ozeti", ""),
                }
            )
        for cocuk in dugum.get("cocuklar", []):
            _gez(cocuk, dugum["job_adi"])

    _gez(agac_veri["kok"], "")
    return liste


def ca7_akis_metni_uret(detay: dict[str, Any]) -> str:
    """Seçili CA-7 işi için e-posta/doküman/ticket'a yapıştırılabilir akış şablonu üretir."""
    is_b = detay["is"]
    zamanlamalar = detay.get("zamanlamalar", [])
    on_agac = detay["on_sart_agaci"]
    dev_agac = detay["devam_agaci"]
    tarih = datetime.now().strftime("%Y-%m-%d %H:%M")

    satirlar = [
        "=" * 72,
        f"CA-7 İŞ AKIŞI ŞABLONU : {is_b['job_adi']}",
        f"Oluşturma Tarihi      : {tarih}",
        f"Tür / Durum           : {is_b.get('tur') or '-'} / {'Aktif' if is_b.get('aktif', True) else 'Pasif'}",
        f"Çalışma Saat Özeti    : {is_b.get('zaman_ozeti') or 'Zamanlama yok'}",
        f"Ön Şart Toplam / Der. : {on_agac['toplam_bagli_is']} iş / {on_agac['maks_derinlik']} seviye",
        f"Devam Toplam / Der.   : {dev_agac['toplam_bagli_is']} iş / {dev_agac['maks_derinlik']} seviye",
        "=" * 72,
        "",
        "1) ÖN ŞART AĞACI (SONUNA KADAR)",
        "-" * 72,
    ]
    satirlar.extend(_agac_satirlari(on_agac))
    if int(on_agac.get("beraber_calismaz_sayisi", 0)) > 0:
        satirlar.append(
            f"ℹ Not: '/' ile başlayan {on_agac['beraber_calismaz_sayisi']} kayıt beraber çalışmama "
            "(mutual exclusion) kuralıdır; alt akışları açılmamıştır."
        )
    if on_agac.get("dongu_var"):
        satirlar.append("⚠ Uyarı: Ön şart ağacında döngü (cycle) tespit edildi.")

    satirlar.extend(
        [
            "",
            "2) DEVAMINDAKİ İŞLER AĞACI (SONUNA KADAR)",
            "-" * 72,
        ]
    )
    satirlar.extend(_agac_satirlari(dev_agac))
    if int(dev_agac.get("beraber_calismaz_sayisi", 0)) > 0:
        satirlar.append(
            f"ℹ Not: '/' ile başlayan {dev_agac['beraber_calismaz_sayisi']} kayıt beraber çalışmama "
            "(mutual exclusion) kuralıdır; alt akışları açılmamıştır."
        )
    if dev_agac.get("dongu_var"):
        satirlar.append("⚠ Uyarı: Devam ağacında döngü (cycle) tespit edildi.")

    satirlar.extend(
        [
            "",
            "3) ÇALIŞMA SAATLERİ (ZAMANLAMALAR)",
            "-" * 72,
        ]
    )
    if not zamanlamalar:
        satirlar.append("Tanımlı zamanlama kaydı yok.")
    else:
        for z in zamanlamalar:
            tekrar = ""
            if z.get("repeat_int"):
                tekrar = f" | Tekrar: her {saat_bicimle(z['repeat_int'])} (x{z.get('repeat_count', '')}, bitiş {saat_bicimle(z.get('repeat_stop', ''))})"
            gun_ay = str(z.get("gunler", ""))
            if z.get("aylar"):
                gun_ay += f" | Ay: {z['aylar']}"
            if z.get("haftalar"):
                gun_ay += f" | Hafta: {z['haftalar']}"
            satirlar.append(
                f"ID={z.get('schid', '')} | STARTM={saat_bicimle(z.get('startm', '')) or '-'} | "
                f"SUBTM={saat_bicimle(z.get('subtm', '')) or '-'} | "
                f"DOTM={saat_bicimle(z.get('dotm', '')) or '-'} | "
                f"LEADTM={saat_bicimle(z.get('leadtm', '')) or '-'} | "
                f"{z.get('periyot_tipi', '-')}: {gun_ay or '-'}{tekrar}"
            )
    satirlar.append("")
    return "\n".join(satirlar)


def ca7_akis_excel_olustur(dosya_yolu: Path | str, detay: dict[str, Any]) -> Path:
    """Seçili CA-7 işinin akış şablonunu çok sekmeli .xlsx dosyası olarak üretir."""
    yol = Path(dosya_yolu)
    yol.parent.mkdir(parents=True, exist_ok=True)

    wb = Workbook()
    baslik_dolgu = PatternFill("solid", fgColor="1F2937")
    baslik_font = Font(color="FFFFFF", bold=True)
    ortali = Alignment(horizontal="center", vertical="center")

    def _baslik_yaz(ws: Any, basliklar: list[str]) -> None:
        ws.append(basliklar)
        for col_idx in range(1, len(basliklar) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.fill = baslik_dolgu
            cell.font = baslik_font
            cell.alignment = ortali

    is_b = detay["is"]
    ws_ozet = wb.active
    ws_ozet.title = "Özet"
    _baslik_yaz(ws_ozet, ["Alan", "Değer"])
    for k, v in [
        ("Job Adı", is_b["job_adi"]),
        ("Tür", is_b.get("tur", "")),
        ("Durum", "Aktif" if is_b.get("aktif", True) else "Pasif"),
        ("Çalışma Saat Özeti", is_b.get("zaman_ozeti", "")),
        ("Toplam Ön Şart İşi", detay["on_sart_agaci"]["toplam_bagli_is"]),
        ("Ön Şart Derinliği", detay["on_sart_agaci"]["maks_derinlik"]),
        ("Toplam Devam İşi", detay["devam_agaci"]["toplam_bagli_is"]),
        ("Devam Derinliği", detay["devam_agaci"]["maks_derinlik"]),
        ("Rapor Tarihi", datetime.now().strftime("%Y-%m-%d %H:%M")),
    ]:
        ws_ozet.append([_hucre_guvenli(k), _hucre_guvenli(v)])
    ws_ozet.column_dimensions["A"].width = 24
    ws_ozet.column_dimensions["B"].width = 42

    for sekme_adi, agac_veri, yon in (
        ("Ön Şart Ağacı", detay["on_sart_agaci"], "Ön Şart"),
        ("Devam Ağacı", detay["devam_agaci"], "Devam"),
    ):
        ws = wb.create_sheet(title=sekme_adi)
        _baslik_yaz(ws, ["Yön", "Seviye", "Üst Job", "Job Adı", "Tür", "Durum", "Çalışma Saatleri"])
        for satir in _agac_duz_liste(agac_veri, yon):
            ws.append(
                [
                    _hucre_guvenli(satir["yon"]),
                    _hucre_guvenli(satir["seviye"]),
                    _hucre_guvenli(satir["ebeveyn"]),
                    _hucre_guvenli(satir["job_adi"]),
                    _hucre_guvenli(satir["tur"]),
                    _hucre_guvenli(satir["durum"]),
                    _hucre_guvenli(satir["zaman_ozeti"]),
                ]
            )
        for col, w in (("A", 12), ("B", 9), ("C", 16), ("D", 18), ("E", 10), ("F", 18), ("G", 34)):
            ws.column_dimensions[col].width = w

    ws_zam = wb.create_sheet(title="Çalışma Saatleri")
    _baslik_yaz(ws_zam, ["SCHID", "STARTM", "SUBTM", "DOTM", "LEADTM", "Tekrar", "Periyot", "Gün / Ay / Hafta"])
    for z in detay.get("zamanlamalar", []):
        tekrar = ""
        if z.get("repeat_int"):
            tekrar = f"Her {saat_bicimle(z['repeat_int'])} (x{z.get('repeat_count', '')}, bitiş {saat_bicimle(z.get('repeat_stop', ''))})"
        gun_ay = str(z.get("gunler", ""))
        if z.get("aylar"):
            gun_ay += f" | Ay: {z['aylar']}"
        if z.get("haftalar"):
            gun_ay += f" | Hafta: {z['haftalar']}"
        ws_zam.append(
            [
                _hucre_guvenli(z.get("schid", "")),
                _hucre_guvenli(saat_bicimle(z.get("startm", "")) or "-"),
                _hucre_guvenli(saat_bicimle(z.get("subtm", "")) or "-"),
                _hucre_guvenli(saat_bicimle(z.get("dotm", "")) or "-"),
                _hucre_guvenli(saat_bicimle(z.get("leadtm", "")) or "-"),
                _hucre_guvenli(tekrar or "-"),
                _hucre_guvenli(z.get("periyot_tipi", "") or "-"),
                _hucre_guvenli(gun_ay or "-"),
            ]
        )
    for col, w in (("A", 10), ("B", 11), ("C", 11), ("D", 11), ("E", 11), ("F", 26), ("G", 12), ("H", 38)):
        ws_zam.column_dimensions[col].width = w

    wb.save(yol)
    return yol
