"""CA-7 İş Akışı Yöneticisi FastAPI ve CA-7 motor testleri."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from app.server import uygulama_olustur

ORNEK_LJOB = """
 FINBAT01 001 FINBAT01 FINBAT01 000 ALL  *NONE*  YES   004 018 1420  26354/0010
        ------------------------------ SCHEDULES ------------------------------
                         CALENDAR SCAL26PE
        ID=001   ROLL=N  INDEX=+000
        SCAL=    DOTM=0030  LEADTM=0020  SUBTM=0010  STARTM=0010
                 WEEKLY    DAY=SUN,MON,TUE,WED,THU,FRI,SAT
 FINBAT01 001 FINBAT01 FINBAT01 000 ALL  *NONE*  YES   004 018 1420  26354/0010
        --------------------------- SUCCESSOR JOBS ----------------------------
           JOB=FINBAT02 SCHID=001
 FINBAT02 001 FINBAT02 FINBAT02 000 ALL  *NONE*  YES   006 032 1380  26354/0035
        ------------------------------ SCHEDULES ------------------------------
                         CALENDAR SCAL26PE
        ID=001   ROLL=N  INDEX=+000
        SCAL=    DOTM=0105  LEADTM=0030  SUBTM=0035  STARTM=0035
                 WEEKLY    DAY=MON,TUE,WED,THU,FRI
 FINBAT02 001 FINBAT02 FINBAT02 000 ALL  *NONE*  YES   006 032 1380  26354/0035
        ---------------- REQUIREMENTS -----------------
        JOB=FINBAT01        SCHID=001   VRSN=26300/0900   LEADTM=05
        JOB=/BACKUP01       SCHID=000   VRSN=26290/0800   LEADTM=05
 FINBAT02 001 FINBAT02 FINBAT02 000 ALL  *NONE*  YES   006 032 1380  26354/0035
        --------------------------- SUCCESSOR JOBS ----------------------------
           JOB=FINBAT03 SCHID=001
 FINBAT03 000                   000 XPJ  *NONE*  YES   000 000 1205  26354/0130
        ------------------------------ SCHEDULES ------------------------------
                         CALENDAR SCAL26PE
        ID=001   ROLL=N  INDEX=+000
        SCAL=    DOTM=0200  LEADTM=0030  SUBTM=0130  STARTM=0130
        REPEAT   INTOUVAL=0200  TYPE=CLOCK  COUNT=0004  STOP=0930
                 WEEKLY    DAY=SUN,MON,TUE,WED,THU,FRI,SAT
 BACKUP01 001 BACKUP01 BACKUP01 000 ALL  *NONE*  YES   002 011 730   26354/2300
"""


class CA7ApiTestleri(unittest.TestCase):
    def setUp(self) -> None:
        self.gecici = tempfile.TemporaryDirectory()
        self.db_yolu = Path(self.gecici.name) / "test_ca7.db"
        self.app = uygulama_olustur(self.db_yolu)
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self.gecici.cleanup()

    def test_ana_sayfa_ve_bos_ozet(self) -> None:
        r_html = self.client.get("/")
        self.assertEqual(r_html.status_code, 200)
        self.assertIn("CA-7 İş Akışı Yöneticisi", r_html.text)

        r_ozet = self.client.get("/api/ozet")
        self.assertEqual(r_ozet.status_code, 200)
        self.assertEqual(r_ozet.json()["is_sayisi"], 0)

    def test_yukle_listele_slash_filtre_ve_detay(self) -> None:
        r_up = self.client.post(
            "/api/yukle",
            files={"dosya": ("ornek.txt", ORNEK_LJOB.encode("utf-8"), "text/plain")},
            data={"temizle": "true"},
        )
        self.assertEqual(r_up.status_code, 200)
        self.assertGreaterEqual(r_up.json()["is_sayisi"], 4)

        # Varsayılan listede /BACKUP01 gizli olmalı
        r_list = self.client.get("/api/isler")
        adlar = [s["job_adi"] for s in r_list.json()["satirlar"]]
        self.assertIn("FINBAT02", adlar)
        self.assertNotIn("/BACKUP01", adlar)

        # bc_goster=true ile /BACKUP01 gelmeli
        r_list_bc = self.client.get("/api/isler?bc_goster=true")
        adlar_bc = [s["job_adi"] for s in r_list_bc.json()["satirlar"]]
        self.assertIn("/BACKUP01", adlar_bc)

        # Detay + şema düğümleri
        r_det = self.client.get("/api/is/FINBAT02?derinlik=oto&bc_goster=true")
        self.assertEqual(r_det.status_code, 200)
        det = r_det.json()
        self.assertEqual(det["is"]["job_adi"], "FINBAT02")
        self.assertEqual(det["sema"]["ilk_id"], "FINBAT01")
        self.assertEqual(det["sema"]["son_id"], "FINBAT03")
        dugum_adlari = {d["job_adi"] for d in det["sema"]["dugumler"]}
        self.assertIn("/BACKUP01", dugum_adlari)

        # bc_goster=false iken şemada /BACKUP01 olmamalı
        r_det_no_bc = self.client.get("/api/is/FINBAT02?derinlik=oto&bc_goster=false")
        dugum_adlari_2 = {d["job_adi"] for d in r_det_no_bc.json()["sema"]["dugumler"]}
        self.assertNotIn("/BACKUP01", dugum_adlari_2)

        # /BACKUP01 istenince asıl BACKUP01 işine yönlenmeli
        r_redir = self.client.get("/api/is/%2FBACKUP01")
        self.assertEqual(r_redir.status_code, 200)
        self.assertEqual(r_redir.json()["is"]["job_adi"], "BACKUP01")

    def test_agac_sablon_txt_ve_excel(self) -> None:
        self.client.post(
            "/api/yukle",
            files={"dosya": ("ornek.txt", ORNEK_LJOB.encode("utf-8"), "text/plain")},
            data={"temizle": "true"},
        )
        r_agac = self.client.get("/api/is/FINBAT02/agac")
        self.assertEqual(r_agac.status_code, 200)
        self.assertIn("on_sart_agaci", r_agac.json())

        r_txt = self.client.get("/api/is/FINBAT02/sablon.txt")
        self.assertEqual(r_txt.status_code, 200)
        self.assertIn("CA-7 İŞ AKIŞI ŞABLONU : FINBAT02", r_txt.text)

        r_xlsx = self.client.get("/api/is/FINBAT02/sablon.xlsx")
        self.assertEqual(r_xlsx.status_code, 200)
        self.assertGreater(len(r_xlsx.content), 1000)

    def test_sabit_dosya_ve_delta_senkron(self) -> None:
        dosya = Path(self.gecici.name) / "sabit.txt"
        dosya.write_text(ORNEK_LJOB, encoding="utf-8")

        r_set = self.client.post("/api/sabit-dosya", json={"yol": str(dosya)})
        self.assertEqual(r_set.status_code, 200)

        r_sync1 = self.client.post("/api/senkronize")
        self.assertEqual(r_sync1.status_code, 200)
        self.assertGreater(r_sync1.json()["eklenen_is"], 0)

        # İkinci senkronda değişen olmamalı
        r_sync2 = self.client.post("/api/senkronize")
        self.assertEqual(r_sync2.status_code, 200)
        self.assertEqual(r_sync2.json()["eklenen_is"], 0)
        self.assertEqual(r_sync2.json()["silinen_is"], 0)

        # Temizle
        r_clr = self.client.post("/api/temizle")
        self.assertEqual(r_clr.status_code, 200)
        self.assertEqual(self.client.get("/api/ozet").json()["is_sayisi"], 0)

    def test_konsolsuz_akis_korumasi(self) -> None:
        import sys
        from app.main import _konsolsuz_akislari_koru

        eski_out, eski_err = sys.stdout, sys.stderr
        try:
            sys.stdout = None  # type: ignore[assignment]
            sys.stderr = None  # type: ignore[assignment]
            _konsolsuz_akislari_koru()
            self.assertIsNotNone(sys.stdout)
            self.assertIsNotNone(sys.stderr)
            self.assertIsInstance(sys.stdout.isatty(), bool)
        finally:
            if sys.stdout not in (None, eski_out):
                sys.stdout.close()
            if sys.stderr not in (None, eski_err):
                sys.stderr.close()
            sys.stdout, sys.stderr = eski_out, eski_err


if __name__ == "__main__":
    unittest.main()
