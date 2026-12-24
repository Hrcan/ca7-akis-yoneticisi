"""CA-7 iş bağımlılık ağacı (ön şart ve devamındaki işler) hesaplama motoru."""

from __future__ import annotations

from typing import Any


def beraber_calismaz_mi(job_adi: str) -> bool:
    """CA-7'de '/' önekiyle tanımlanan beraber çalışmama (mutual exclusion) işini saptar."""
    return str(job_adi or "").strip().startswith("/")


def agac_olustur(
    baslangic_job: str,
    komsu_haritasi: dict[str, list[str]],
    is_bilgileri: dict[str, dict[str, Any]],
    maks_derinlik: int = 300,
    maks_dugum: int = 5000,
) -> dict[str, Any]:
    """
    Verilen job için döngü korumalı, sonuna kadar açılan bağımlılık ağacı döndürür.

    Aynı job birden fazla koldan ulaşıldığında ilk seferde tam açılır; sonraki
    tekrarlarda üstel patlamayı önlemek için `tekrar=True` ile yaprak bırakılır.
    '/' ile başlayan (beraber çalışmaz / mutual exclusion) işlerin alt dalları açılmaz.
    """
    baslangic_u = str(baslangic_job or "").strip().upper()
    kok_beraber_calismaz = beraber_calismaz_mi(baslangic_u)
    sayac = {"dugum": 0, "maks_derinlik": 0, "dongu_var": False, "kesildi": False}
    benzersiz: set[str] = set()
    beraber_calismaz_set: set[str] = set()
    acilanlar: set[str] = set()

    def _gez(job_adi: str, derinlik: int, yol: set[str]) -> dict[str, Any]:
        sayac["dugum"] += 1
        if derinlik > sayac["maks_derinlik"]:
            sayac["maks_derinlik"] = derinlik
        bilgi = is_bilgileri.get(
            job_adi,
            {"job_adi": job_adi, "zaman_ozeti": "", "tur": "REF", "aktif": True},
        )
        beraber_calismaz = beraber_calismaz_mi(job_adi)
        dugum: dict[str, Any] = {
            "job_adi": job_adi,
            "derinlik": derinlik,
            "dongu": False,
            "tekrar": False,
            "beraber_calismaz": beraber_calismaz,
            "zaman_ozeti": str(bilgi.get("zaman_ozeti", "")),
            "tur": str(bilgi.get("tur", "")),
            "aktif": bool(bilgi.get("aktif", True)),
            "cocuklar": [],
        }

        if job_adi in yol:
            dugum["dongu"] = True
            sayac["dongu_var"] = True
            return dugum

        if derinlik > 0:
            benzersiz.add(job_adi)
            if beraber_calismaz:
                beraber_calismaz_set.add(job_adi)
                return dugum
            if kok_beraber_calismaz and derinlik >= 1:
                return dugum

        if job_adi in acilanlar:
            dugum["tekrar"] = True
            return dugum

        if derinlik >= maks_derinlik or sayac["dugum"] >= maks_dugum:
            if komsu_haritasi.get(job_adi):
                sayac["kesildi"] = True
            return dugum

        acilanlar.add(job_adi)
        yeni_yol = yol | {job_adi}
        for komsu in sorted(komsu_haritasi.get(job_adi, [])):
            dugum["cocuklar"].append(_gez(komsu, derinlik + 1, yeni_yol))
        return dugum

    kok = _gez(baslangic_u, 0, set())
    return {
        "kok": kok,
        "toplam_bagli_is": len(benzersiz),
        "beraber_calismaz_sayisi": len(beraber_calismaz_set),
        "maks_derinlik": sayac["maks_derinlik"],
        "dongu_var": sayac["dongu_var"],
        "kesildi": sayac["kesildi"],
    }
