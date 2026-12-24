"""IBM CA-7 LJOB çıktısı (.txt) ayrıştırıcı."""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

# Örnek satırlar (12 sütun):
# JOB      JID MEMBER   SYSTEM   UID MAIN PROSE   SCHED STP DDS RUNS  LAST-RUN
# ORNEKJOB 000 ORNEKJOB ORNEKJOB 000 ALL  *NONE*  YES   008 043 2329  23318/1405
# OMTAUYMS 000                   000 XPJ  *NONE*  YES   000 000 0970  23090/0858
_RE_JOB_BASLIK = re.compile(
    r"^\s*(/?[A-Z0-9$#@_]+)\s+(\d{3})\s+(.*?)\s+(\d{3})\s+(ALL|XPJ|[A-Z0-9]{2,4})\s+(\S+)\s+(YES|NO)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d{5}/\d{4})\s*$"
)
_RE_CALENDAR = re.compile(r"CALENDAR\s+(\S+)")
_RE_SCH_ID = re.compile(r"ID=(\d+)\s+ROLL=(\S+)\s+INDEX=([+-]?\d+)")
_RE_ZAMAN = re.compile(
    r"DOTM=(\d{4})\s+LEADTM=(\d{4})\s+SUBTM=(\d{4})\s+STARTM=(\d{4})"
)
_RE_REPEAT = re.compile(
    r"REPEAT\s+INTOUVAL=(\d{4})\s+TYPE=(\S+)\s+COUNT=(\d+)\s+STOP=(\d{4})"
)
_RE_WEEKLY = re.compile(r"WEEKLY\s+DAY=([A-Z,]+)")
_RE_MONTHLY = re.compile(r"MONTHLY\s+DAY=([A-Z,]+)\s+WEEK=([0-9,]+)")
_RE_MONTH = re.compile(r"MONTH=([0-9,]+)")
_RE_REQ = re.compile(
    r"JOB=(/?[A-Z0-9$#@_]+)\s+SCHID=(\d+)(?:\s+VRSN=(\S+))?(?:\s+LEADTM=(\d+))?"
)
_RE_SUC = re.compile(r"JOB=(/?[A-Z0-9$#@_]+)\s+SCHID=(\d+)")


def saat_bicimle(hhmm: str) -> str:
    """'0215' gibi CA-7 saat metnini '02:15' biçimine çevirir."""
    temiz = str(hhmm or "").strip()
    if len(temiz) == 4 and temiz.isdigit():
        return f"{temiz[:2]}:{temiz[2:]}"
    return temiz


def julyen_tarih_bicimle(deger: str) -> str:
    """'23318/1405' (YYDDD/HHMM) Jülyen tarihini '2023-11-14 14:05' biçimine çevirir."""
    temiz = str(deger or "").strip()
    m = re.match(r"^(\d{2})(\d{3})/(\d{2})(\d{2})$", temiz)
    if not m:
        return temiz
    yy, ddd, hh, mm = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
    yil = 2000 + yy if yy < 80 else 1900 + yy
    try:
        tarih = datetime(yil, 1, 1) + timedelta(days=ddd - 1)
        return f"{tarih.strftime('%Y-%m-%d')} {hh:02d}:{mm:02d}"
    except ValueError:
        return temiz


def _yeni_is(job_adi: str) -> dict[str, Any]:
    return {
        "job_adi": job_adi,
        "jcl_id": "",
        "member": "",
        "system": "",
        "user_id": "",
        "tur": "",
        "prose": "",
        "aktif": True,
        "step_sayisi": 0,
        "dd_sayisi": 0,
        "calisma_sayisi": 0,
        "son_calisma": "",
        "takvim": "",
        "zamanlamalar": [],
        "on_sartlar": [],
        "devamlar": [],
    }


def ca7_dosya_ayristir(dosya_yolu: Path | str) -> dict[str, Any]:
    """IBM CA-7 LJOB çıktısını ayrıştırıp işler, zamanlamalar ve bağlantıları döndürür."""
    yol = Path(dosya_yolu)
    if not yol.exists():
        raise FileNotFoundError(f"CA-7 dosyası bulunamadı: {yol}")
    metin = yol.read_text(encoding="utf-8", errors="replace")
    return ca7_metin_ayristir(metin, kaynak_dosya=yol.name)


def ca7_metin_ayristir(metin: str, kaynak_dosya: str = "") -> dict[str, Any]:
    """IBM CA-7 LJOB metin içeriğini ayrıştırır."""
    isler: dict[str, dict[str, Any]] = {}
    aktif_job: str | None = None
    bolum: str | None = None  # "SCHEDULES" | "REQUIREMENTS" | "SUCCESSOR"
    aktif_sch: dict[str, Any] | None = None
    son_monthly: dict[str, str] | None = None

    def _sch_kapat() -> None:
        nonlocal aktif_sch, son_monthly
        if aktif_job and aktif_sch:
            isler[aktif_job]["zamanlamalar"].append(aktif_sch)
        aktif_sch = None
        son_monthly = None

    for ham_satir in metin.splitlines():
        satir = ham_satir.rstrip()
        if not satir.strip():
            continue

        m_baslik = _RE_JOB_BASLIK.match(satir)
        if m_baslik:
            _sch_kapat()
            job_adi = m_baslik.group(1).strip().upper()
            aktif_job = job_adi
            bolum = None
            kayit = isler.setdefault(job_adi, _yeni_is(job_adi))
            kayit["jcl_id"] = m_baslik.group(2).strip()
            orta_parca = m_baslik.group(3).split()
            kayit["member"] = orta_parca[0].strip() if len(orta_parca) >= 1 else ""
            kayit["system"] = orta_parca[1].strip() if len(orta_parca) >= 2 else ""
            kayit["user_id"] = m_baslik.group(4).strip()
            kayit["tur"] = m_baslik.group(5).strip().upper()
            kayit["prose"] = m_baslik.group(6).strip()
            kayit["aktif"] = m_baslik.group(7).strip().upper() == "YES"
            kayit["step_sayisi"] = int(m_baslik.group(8))
            kayit["dd_sayisi"] = int(m_baslik.group(9))
            kayit["calisma_sayisi"] = int(m_baslik.group(10))
            kayit["son_calisma"] = m_baslik.group(11).strip()
            continue

        if aktif_job is None:
            continue

        ust = satir.upper()
        if "---- SCHEDULES ----" in ust:
            _sch_kapat()
            bolum = "SCHEDULES"
            continue
        if "---- REQUIREMENTS ----" in ust:
            _sch_kapat()
            bolum = "REQUIREMENTS"
            continue
        if "---- SUCCESSOR JOBS ----" in ust:
            _sch_kapat()
            bolum = "SUCCESSOR"
            continue

        if bolum == "SCHEDULES":
            m_cal = _RE_CALENDAR.search(satir)
            if m_cal:
                isler[aktif_job]["takvim"] = m_cal.group(1).strip()
                continue

            m_id = _RE_SCH_ID.search(satir)
            if m_id:
                _sch_kapat()
                aktif_sch = {
                    "schid": m_id.group(1),
                    "roll": m_id.group(2),
                    "index_deger": m_id.group(3),
                    "dotm": "",
                    "leadtm": "",
                    "subtm": "",
                    "startm": "",
                    "repeat_int": "",
                    "repeat_count": "",
                    "repeat_stop": "",
                    "periyot_tipi": "",
                    "gunler": "",
                    "aylar": "",
                    "haftalar": "",
                }
                continue

            if aktif_sch is None:
                continue

            m_z = _RE_ZAMAN.search(satir)
            if m_z:
                aktif_sch["dotm"] = m_z.group(1)
                aktif_sch["leadtm"] = m_z.group(2)
                aktif_sch["subtm"] = m_z.group(3)
                aktif_sch["startm"] = m_z.group(4)
                continue

            m_rep = _RE_REPEAT.search(satir)
            if m_rep:
                aktif_sch["repeat_int"] = m_rep.group(1)
                aktif_sch["repeat_count"] = m_rep.group(3)
                aktif_sch["repeat_stop"] = m_rep.group(4)
                continue

            m_w = _RE_WEEKLY.search(satir)
            if m_w:
                aktif_sch["periyot_tipi"] = "WEEKLY"
                aktif_sch["gunler"] = m_w.group(1)
                son_monthly = None
                continue

            m_mon = _RE_MONTHLY.search(satir)
            if m_mon:
                aktif_sch["periyot_tipi"] = "MONTHLY"
                aktif_sch["gunler"] = m_mon.group(1)
                w_val = m_mon.group(2)
                eski_h = [x for x in aktif_sch["haftalar"].split(",") if x]
                if w_val not in eski_h:
                    eski_h.append(w_val)
                aktif_sch["haftalar"] = ",".join(eski_h)
                son_monthly = aktif_sch
                continue

            m_ay = _RE_MONTH.search(satir)
            if m_ay and son_monthly is not None:
                son_monthly["aylar"] = m_ay.group(1)
                continue

        elif bolum == "REQUIREMENTS":
            m_req = _RE_REQ.search(satir)
            if m_req:
                isler[aktif_job]["on_sartlar"].append(
                    {
                        "job_adi": m_req.group(1).strip().upper(),
                        "schid": m_req.group(2),
                        "leadtm": m_req.group(4) or "",
                    }
                )

        elif bolum == "SUCCESSOR":
            m_suc = _RE_SUC.search(satir)
            if m_suc:
                isler[aktif_job]["devamlar"].append(
                    {
                        "job_adi": m_suc.group(1).strip().upper(),
                        "schid": m_suc.group(2),
                    }
                )

    _sch_kapat()

    # Bağlantıları tekilleştirilmiş yönlü kenarlara (onceki -> sonraki) çevir
    kenar_kumesi: dict[tuple[str, str], dict[str, str]] = {}
    ek_isler: set[str] = set()
    for job_adi, veri in isler.items():
        for req in veri["on_sartlar"]:
            kaynak = req["job_adi"]
            ek_isler.add(kaynak)
            anahtar = (kaynak, job_adi)
            if anahtar not in kenar_kumesi:
                kenar_kumesi[anahtar] = {
                    "kaynak_job": kaynak,
                    "hedef_job": job_adi,
                    "kaynak_tip": "REQ",
                    "schid": req["schid"],
                    "leadtm": req["leadtm"],
                }
        for suc in veri["devamlar"]:
            hedef = suc["job_adi"]
            ek_isler.add(hedef)
            anahtar = (job_adi, hedef)
            if anahtar not in kenar_kumesi:
                kenar_kumesi[anahtar] = {
                    "kaynak_job": job_adi,
                    "hedef_job": hedef,
                    "kaynak_tip": "SUC",
                    "schid": suc["schid"],
                    "leadtm": "",
                }

    # Sadece bağlantı olarak geçen (tanım bloğu olmayan) dış/referans işleri de ekle
    for ref_job in ek_isler:
        if ref_job not in isler:
            bos = _yeni_is(ref_job)
            bos["tur"] = "REF"
            isler[ref_job] = bos

    return {
        "kaynak_dosya": kaynak_dosya,
        "isler": list(isler.values()),
        "bagimliliklar": list(kenar_kumesi.values()),
    }
