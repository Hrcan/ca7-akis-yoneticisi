"""CA-7 iş akışı analizi için ayrı SQLite veritabanı katmanı (data/sao_ca7.db)."""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

from app.ca7.graf import agac_olustur, beraber_calismaz_mi
from app.ca7.parser import julyen_tarih_bicimle, saat_bicimle
from app.sabitler import PROJE_KOKU

VARSAYILAN_CA7_DB_YOLU = PROJE_KOKU / "data" / "sao_ca7.db"


def _simdi_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _zaman_ozeti_uret(zamanlamalar: list[dict[str, Any]]) -> str:
    """Bir işin çalışma saatlerini tek satırlık okunabilir özete çevirir."""
    if not zamanlamalar:
        return "Zamanlama yok"
    parcalar: list[str] = []
    for z in zamanlamalar[:3]:
        startm = saat_bicimle(z.get("startm", ""))
        subtm = saat_bicimle(z.get("subtm", ""))
        dotm = saat_bicimle(z.get("dotm", ""))
        saat = startm or subtm
        metin = f"{saat}→{dotm}" if saat and dotm else (saat or dotm)
        if z.get("repeat_int"):
            metin += f" (her {saat_bicimle(z['repeat_int'])})"
        if metin:
            parcalar.append(metin)
    ek = f" +{len(zamanlamalar) - 3}" if len(zamanlamalar) > 3 else ""
    return ", ".join(parcalar) + ek


class CA7Veritabani:
    """IBM CA-7 işleri, zamanlamaları ve bağımlılıkları için izole SQLite DB."""

    def __init__(self, db_yolu: Path | str | None = None) -> None:
        self.db_yolu = Path(db_yolu) if db_yolu else VARSAYILAN_CA7_DB_YOLU
        self.db_yolu.parent.mkdir(parents=True, exist_ok=True)
        self._kilit = threading.RLock()
        self._onbellek: dict[str, Any] | None = None
        self.sema_olustur()

    @contextmanager
    def _baglanti(self) -> Iterator[sqlite3.Connection]:
        with self._kilit:
            conn = sqlite3.connect(self.db_yolu, timeout=10.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA trusted_schema = OFF")
            conn.execute("PRAGMA synchronous = NORMAL")
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def sema_olustur(self) -> None:
        with self._baglanti() as conn:
            conn.executescript(
                """
                PRAGMA journal_mode = WAL;

                CREATE TABLE IF NOT EXISTS ca7_yuklemeler (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kaynak_dosya TEXT NOT NULL,
                    is_sayisi INTEGER NOT NULL DEFAULT 0,
                    baglanti_sayisi INTEGER NOT NULL DEFAULT 0,
                    yuklenme_tarihi TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS ca7_isler (
                    job_adi TEXT PRIMARY KEY,
                    jcl_id TEXT NOT NULL DEFAULT '',
                    member TEXT NOT NULL DEFAULT '',
                    system TEXT NOT NULL DEFAULT '',
                    user_id TEXT NOT NULL DEFAULT '',
                    tur TEXT NOT NULL DEFAULT '',
                    prose TEXT NOT NULL DEFAULT '',
                    aktif INTEGER NOT NULL DEFAULT 1,
                    step_sayisi INTEGER NOT NULL DEFAULT 0,
                    dd_sayisi INTEGER NOT NULL DEFAULT 0,
                    calisma_sayisi INTEGER NOT NULL DEFAULT 0,
                    son_calisma TEXT NOT NULL DEFAULT '',
                    takvim TEXT NOT NULL DEFAULT '',
                    guncelleme_tarihi TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS ca7_zamanlamalar (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_adi TEXT NOT NULL,
                    schid TEXT NOT NULL DEFAULT '',
                    roll TEXT NOT NULL DEFAULT '',
                    dotm TEXT NOT NULL DEFAULT '',
                    leadtm TEXT NOT NULL DEFAULT '',
                    subtm TEXT NOT NULL DEFAULT '',
                    startm TEXT NOT NULL DEFAULT '',
                    repeat_int TEXT NOT NULL DEFAULT '',
                    repeat_count TEXT NOT NULL DEFAULT '',
                    repeat_stop TEXT NOT NULL DEFAULT '',
                    periyot_tipi TEXT NOT NULL DEFAULT '',
                    gunler TEXT NOT NULL DEFAULT '',
                    aylar TEXT NOT NULL DEFAULT '',
                    haftalar TEXT NOT NULL DEFAULT '',
                    FOREIGN KEY (job_adi) REFERENCES ca7_isler(job_adi) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS ca7_bagimliliklar (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kaynak_job TEXT NOT NULL,
                    hedef_job TEXT NOT NULL,
                    kaynak_tip TEXT NOT NULL DEFAULT '',
                    schid TEXT NOT NULL DEFAULT '',
                    leadtm TEXT NOT NULL DEFAULT '',
                    UNIQUE(kaynak_job, hedef_job)
                );

                CREATE TABLE IF NOT EXISTS ca7_ayarlar (
                    anahtar TEXT PRIMARY KEY,
                    deger TEXT NOT NULL DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS ca7_silinen_akislar (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kayit_tipi TEXT NOT NULL,
                    job_adi TEXT NOT NULL,
                    hedef_job TEXT NOT NULL DEFAULT '',
                    detay TEXT NOT NULL DEFAULT '',
                    kaynak_dosya TEXT NOT NULL DEFAULT '',
                    silinme_tarihi TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_ca7_zam_job ON ca7_zamanlamalar(job_adi);
                CREATE INDEX IF NOT EXISTS idx_ca7_bag_kaynak ON ca7_bagimliliklar(kaynak_job);
                CREATE INDEX IF NOT EXISTS idx_ca7_bag_hedef ON ca7_bagimliliklar(hedef_job);
                """
            )
            # Eski şemadan gelen DB'ler için eksik sütunları güvenle ekle
            mevcut_sutunlar = {
                str(r[1]) for r in conn.execute("PRAGMA table_info(ca7_isler)").fetchall()
            }
            for col_adi, col_tip in (
                ("jcl_id", "TEXT NOT NULL DEFAULT ''"),
                ("member", "TEXT NOT NULL DEFAULT ''"),
                ("system", "TEXT NOT NULL DEFAULT ''"),
                ("user_id", "TEXT NOT NULL DEFAULT ''"),
                ("prose", "TEXT NOT NULL DEFAULT ''"),
                ("step_sayisi", "INTEGER NOT NULL DEFAULT 0"),
                ("dd_sayisi", "INTEGER NOT NULL DEFAULT 0"),
                ("calisma_sayisi", "INTEGER NOT NULL DEFAULT 0"),
            ):
                if col_adi not in mevcut_sutunlar:
                    conn.execute(f'ALTER TABLE ca7_isler ADD COLUMN "{col_adi}" {col_tip}')

    def veri_yukle(self, veri: dict[str, Any], temizle: bool = True) -> dict[str, int]:
        """Ayrıştırılmış CA-7 verisini ayrı veritabanına kaydeder."""
        zaman = _simdi_str()
        isler = veri.get("isler", [])
        bagimliliklar = veri.get("bagimliliklar", [])
        kaynak_dosya = str(veri.get("kaynak_dosya", ""))

        with self._baglanti() as conn:
            if temizle:
                conn.execute("DELETE FROM ca7_bagimliliklar")
                conn.execute("DELETE FROM ca7_zamanlamalar")
                conn.execute("DELETE FROM ca7_isler")

            is_satirlar: list[tuple[Any, ...]] = []
            silinecek_zaman_joblar: list[tuple[str]] = []
            zaman_satirlar: list[tuple[Any, ...]] = []

            for is_kayit in isler:
                job_adi = str(is_kayit["job_adi"]).upper()
                is_satirlar.append(
                    (
                        job_adi,
                        str(is_kayit.get("jcl_id", "")),
                        str(is_kayit.get("member", "")),
                        str(is_kayit.get("system", "")),
                        str(is_kayit.get("user_id", "")),
                        str(is_kayit.get("tur", "")),
                        str(is_kayit.get("prose", "")),
                        1 if is_kayit.get("aktif", True) else 0,
                        int(is_kayit.get("step_sayisi", 0)),
                        int(is_kayit.get("dd_sayisi", 0)),
                        int(is_kayit.get("calisma_sayisi", 0)),
                        str(is_kayit.get("son_calisma", "")),
                        str(is_kayit.get("takvim", "")),
                        zaman,
                    )
                )
                zamanlamalar = is_kayit.get("zamanlamalar", [])
                if zamanlamalar:
                    if not temizle:
                        silinecek_zaman_joblar.append((job_adi,))
                    for z in zamanlamalar:
                        zaman_satirlar.append(
                            (
                                job_adi,
                                str(z.get("schid", "")),
                                str(z.get("roll", "")),
                                str(z.get("dotm", "")),
                                str(z.get("leadtm", "")),
                                str(z.get("subtm", "")),
                                str(z.get("startm", "")),
                                str(z.get("repeat_int", "")),
                                str(z.get("repeat_count", "")),
                                str(z.get("repeat_stop", "")),
                                str(z.get("periyot_tipi", "")),
                                str(z.get("gunler", "")),
                                str(z.get("aylar", "")),
                                str(z.get("haftalar", "")),
                            )
                        )

            if is_satirlar:
                conn.executemany(
                    """
                    INSERT INTO ca7_isler (
                        job_adi, jcl_id, member, system, user_id, tur, prose, aktif,
                        step_sayisi, dd_sayisi, calisma_sayisi, son_calisma, takvim, guncelleme_tarihi
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(job_adi) DO UPDATE SET
                        jcl_id = CASE WHEN excluded.jcl_id != '' THEN excluded.jcl_id ELSE ca7_isler.jcl_id END,
                        member = CASE WHEN excluded.member != '' THEN excluded.member ELSE ca7_isler.member END,
                        system = CASE WHEN excluded.system != '' THEN excluded.system ELSE ca7_isler.system END,
                        user_id = CASE WHEN excluded.user_id != '' THEN excluded.user_id ELSE ca7_isler.user_id END,
                        tur = CASE WHEN excluded.tur != 'REF' THEN excluded.tur ELSE ca7_isler.tur END,
                        prose = CASE WHEN excluded.prose != '' THEN excluded.prose ELSE ca7_isler.prose END,
                        aktif = excluded.aktif,
                        step_sayisi = CASE WHEN excluded.step_sayisi > 0 THEN excluded.step_sayisi ELSE ca7_isler.step_sayisi END,
                        dd_sayisi = CASE WHEN excluded.dd_sayisi > 0 THEN excluded.dd_sayisi ELSE ca7_isler.dd_sayisi END,
                        calisma_sayisi = CASE WHEN excluded.calisma_sayisi > 0 THEN excluded.calisma_sayisi ELSE ca7_isler.calisma_sayisi END,
                        son_calisma = CASE WHEN excluded.son_calisma != '' THEN excluded.son_calisma ELSE ca7_isler.son_calisma END,
                        takvim = CASE WHEN excluded.takvim != '' THEN excluded.takvim ELSE ca7_isler.takvim END,
                        guncelleme_tarihi = excluded.guncelleme_tarihi
                    """,
                    is_satirlar,
                )

            if silinecek_zaman_joblar:
                conn.executemany(
                    "DELETE FROM ca7_zamanlamalar WHERE job_adi = ?",
                    silinecek_zaman_joblar,
                )

            if zaman_satirlar:
                conn.executemany(
                    """
                    INSERT INTO ca7_zamanlamalar (
                        job_adi, schid, roll, dotm, leadtm, subtm, startm,
                        repeat_int, repeat_count, repeat_stop,
                        periyot_tipi, gunler, aylar, haftalar
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    zaman_satirlar,
                )

            if bagimliliklar:
                conn.executemany(
                    """
                    INSERT OR IGNORE INTO ca7_bagimliliklar (
                        kaynak_job, hedef_job, kaynak_tip, schid, leadtm
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            str(b["kaynak_job"]).upper(),
                            str(b["hedef_job"]).upper(),
                            str(b.get("kaynak_tip", "")),
                            str(b.get("schid", "")),
                            str(b.get("leadtm", "")),
                        )
                        for b in bagimliliklar
                    ],
                )

            conn.execute(
                """
                INSERT INTO ca7_yuklemeler (kaynak_dosya, is_sayisi, baglanti_sayisi, yuklenme_tarihi)
                VALUES (?, ?, ?, ?)
                """,
                (kaynak_dosya, len(isler), len(bagimliliklar), zaman),
            )

        self._onbellek_temizle()
        return {"is_sayisi": len(isler), "baglanti_sayisi": len(bagimliliklar)}

    def ayar_getir(self, anahtar: str, varsayilan: str = "") -> str:
        with self._baglanti() as conn:
            r = conn.execute(
                "SELECT deger FROM ca7_ayarlar WHERE anahtar = ?", (anahtar,)
            ).fetchone()
            return str(r["deger"]) if r else varsayilan

    def ayar_kaydet(self, anahtar: str, deger: str) -> None:
        with self._baglanti() as conn:
            conn.execute(
                """
                INSERT INTO ca7_ayarlar (anahtar, deger) VALUES (?, ?)
                ON CONFLICT(anahtar) DO UPDATE SET deger = excluded.deger
                """,
                (anahtar, str(deger)),
            )

    def tumunu_temizle(self) -> None:
        """Tüm CA-7 iş, zamanlama, bağlantı ve silinen akış kayıtlarını sıfırlar."""
        with self._baglanti() as conn:
            conn.executescript(
                """
                DELETE FROM ca7_bagimliliklar;
                DELETE FROM ca7_zamanlamalar;
                DELETE FROM ca7_isler;
                DELETE FROM ca7_silinen_akislar;
                DELETE FROM ca7_yuklemeler;
                """
            )
        self._onbellek_temizle()

    def silinen_listele(self, limit: int = 500) -> list[dict[str, Any]]:
        with self._baglanti() as conn:
            return [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM ca7_silinen_akislar ORDER BY id DESC LIMIT ?",
                    (int(limit),),
                ).fetchall()
            ]

    @staticmethod
    def _is_imzasi(kayit: dict[str, Any], zamanlamalar: list[dict[str, Any]]) -> tuple:
        z_norm = tuple(
            sorted(
                (
                    str(z.get("schid", "")),
                    str(z.get("roll", "")),
                    str(z.get("dotm", "")),
                    str(z.get("leadtm", "")),
                    str(z.get("subtm", "")),
                    str(z.get("startm", "")),
                    str(z.get("repeat_int", "")),
                    str(z.get("repeat_count", "")),
                    str(z.get("repeat_stop", "")),
                    str(z.get("periyot_tipi", "")),
                    str(z.get("gunler", "")),
                    str(z.get("aylar", "")),
                    str(z.get("haftalar", "")),
                )
                for z in zamanlamalar
            )
        )
        return (
            str(kayit.get("jcl_id", "")),
            str(kayit.get("member", "")),
            str(kayit.get("system", "")),
            str(kayit.get("user_id", "")),
            str(kayit.get("tur", "")),
            str(kayit.get("prose", "")),
            1 if kayit.get("aktif", True) else 0,
            int(kayit.get("step_sayisi", 0)),
            int(kayit.get("dd_sayisi", 0)),
            int(kayit.get("calisma_sayisi", 0)),
            str(kayit.get("son_calisma", "")),
            str(kayit.get("takvim", "")),
            z_norm,
        )

    def senkronize_et(self, veri: dict[str, Any]) -> dict[str, int]:
        """
        Yeni CA-7 çıktısını mevcut DB ile karşılaştırıp yalnızca farkları işler.
        - Aynı iş / saat / bağlantı: dokunulmaz.
        - Yeni / değişen kayıtlar: eklenir / güncellenir.
        - Eski dosyada olup yeni dosyada olmayanlar: ca7_silinen_akislar tablosuna taşınır.
        """
        zaman = _simdi_str()
        kaynak_dosya = str(veri.get("kaynak_dosya", ""))
        yeni_isler_map = {
            str(k["job_adi"]).upper(): k for k in veri.get("isler", [])
        }
        yeni_bag_map = {
            (str(b["kaynak_job"]).upper(), str(b["hedef_job"]).upper()): b
            for b in veri.get("bagimliliklar", [])
        }

        sayac = {
            "eklenen_is": 0,
            "guncellenen_is": 0,
            "degismeyen_is": 0,
            "silinen_is": 0,
            "eklenen_bag": 0,
            "degismeyen_bag": 0,
            "silinen_bag": 0,
        }

        with self._baglanti() as conn:
            mevcut_zamanlar = self._zaman_haritasi(conn)
            mevcut_isler = {
                str(r["job_adi"]): dict(r)
                for r in conn.execute("SELECT * FROM ca7_isler").fetchall()
            }
            mevcut_baglar = {
                (str(r["kaynak_job"]), str(r["hedef_job"])): dict(r)
                for r in conn.execute("SELECT * FROM ca7_bagimliliklar").fetchall()
            }

            # 1) Yeni / değişen / aynı işler
            for job_adi, yeni_k in yeni_isler_map.items():
                yeni_z = yeni_k.get("zamanlamalar", [])
                if job_adi not in mevcut_isler:
                    sayac["eklenen_is"] += 1
                    degisti = True
                else:
                    eski_imza = self._is_imzasi(mevcut_isler[job_adi], mevcut_zamanlar.get(job_adi, []))
                    yeni_imza = self._is_imzasi(yeni_k, yeni_z)
                    if eski_imza == yeni_imza:
                        sayac["degismeyen_is"] += 1
                        degisti = False
                    else:
                        sayac["guncellenen_is"] += 1
                        degisti = True

                if degisti:
                    conn.execute(
                        """
                        INSERT INTO ca7_isler (
                            job_adi, jcl_id, member, system, user_id, tur, prose, aktif,
                            step_sayisi, dd_sayisi, calisma_sayisi, son_calisma, takvim, guncelleme_tarihi
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(job_adi) DO UPDATE SET
                            jcl_id = excluded.jcl_id,
                            member = excluded.member,
                            system = excluded.system,
                            user_id = excluded.user_id,
                            tur = excluded.tur,
                            prose = excluded.prose,
                            aktif = excluded.aktif,
                            step_sayisi = excluded.step_sayisi,
                            dd_sayisi = excluded.dd_sayisi,
                            calisma_sayisi = excluded.calisma_sayisi,
                            son_calisma = excluded.son_calisma,
                            takvim = excluded.takvim,
                            guncelleme_tarihi = excluded.guncelleme_tarihi
                        """,
                        (
                            job_adi,
                            str(yeni_k.get("jcl_id", "")),
                            str(yeni_k.get("member", "")),
                            str(yeni_k.get("system", "")),
                            str(yeni_k.get("user_id", "")),
                            str(yeni_k.get("tur", "")),
                            str(yeni_k.get("prose", "")),
                            1 if yeni_k.get("aktif", True) else 0,
                            int(yeni_k.get("step_sayisi", 0)),
                            int(yeni_k.get("dd_sayisi", 0)),
                            int(yeni_k.get("calisma_sayisi", 0)),
                            str(yeni_k.get("son_calisma", "")),
                            str(yeni_k.get("takvim", "")),
                            zaman,
                        ),
                    )
                    conn.execute("DELETE FROM ca7_zamanlamalar WHERE job_adi = ?", (job_adi,))
                    if yeni_z:
                        conn.executemany(
                            """
                            INSERT INTO ca7_zamanlamalar (
                                job_adi, schid, roll, dotm, leadtm, subtm, startm,
                                repeat_int, repeat_count, repeat_stop,
                                periyot_tipi, gunler, aylar, haftalar
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            [
                                (
                                    job_adi,
                                    str(z.get("schid", "")),
                                    str(z.get("roll", "")),
                                    str(z.get("dotm", "")),
                                    str(z.get("leadtm", "")),
                                    str(z.get("subtm", "")),
                                    str(z.get("startm", "")),
                                    str(z.get("repeat_int", "")),
                                    str(z.get("repeat_count", "")),
                                    str(z.get("repeat_stop", "")),
                                    str(z.get("periyot_tipi", "")),
                                    str(z.get("gunler", "")),
                                    str(z.get("aylar", "")),
                                    str(z.get("haftalar", "")),
                                )
                                for z in yeni_z
                            ],
                        )

            # 2) Silinen işler -> ca7_silinen_akislar tablosuna taşı
            for eski_job, eski_k in mevcut_isler.items():
                if eski_job not in yeni_isler_map:
                    saat_oz = _zaman_ozeti_uret(mevcut_zamanlar.get(eski_job, []))
                    conn.execute(
                        """
                        INSERT INTO ca7_silinen_akislar (
                            kayit_tipi, job_adi, hedef_job, detay, kaynak_dosya, silinme_tarihi
                        ) VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        ("IS", eski_job, "", f"Tür: {eski_k.get('tur', '')} | Saat: {saat_oz}", kaynak_dosya, zaman),
                    )
                    conn.execute("DELETE FROM ca7_isler WHERE job_adi = ?", (eski_job,))
                    sayac["silinen_is"] += 1

            # 3) Yeni / değişen / aynı bağlantılar
            for anahtar, b in yeni_bag_map.items():
                if anahtar in mevcut_baglar:
                    eb = mevcut_baglar[anahtar]
                    if str(eb.get("schid", "")) == str(b.get("schid", "")) and str(eb.get("leadtm", "")) == str(b.get("leadtm", "")):
                        sayac["degismeyen_bag"] += 1
                        continue
                    conn.execute(
                        "UPDATE ca7_bagimliliklar SET kaynak_tip = ?, schid = ?, leadtm = ? WHERE kaynak_job = ? AND hedef_job = ?",
                        (str(b.get("kaynak_tip", "")), str(b.get("schid", "")), str(b.get("leadtm", "")), anahtar[0], anahtar[1]),
                    )
                    sayac["eklenen_bag"] += 1
                else:
                    conn.execute(
                        "INSERT OR IGNORE INTO ca7_bagimliliklar (kaynak_job, hedef_job, kaynak_tip, schid, leadtm) VALUES (?, ?, ?, ?, ?)",
                        (anahtar[0], anahtar[1], str(b.get("kaynak_tip", "")), str(b.get("schid", "")), str(b.get("leadtm", ""))),
                    )
                    sayac["eklenen_bag"] += 1

            # 4) Silinen bağlantılar -> ca7_silinen_akislar tablosuna taşı
            for anahtar, eb in mevcut_baglar.items():
                if anahtar not in yeni_bag_map:
                    conn.execute(
                        """
                        INSERT INTO ca7_silinen_akislar (
                            kayit_tipi, job_adi, hedef_job, detay, kaynak_dosya, silinme_tarihi
                        ) VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        ("BAGLANTI", anahtar[0], anahtar[1], f"{anahtar[0]} → {anahtar[1]} (SCHID={eb.get('schid', '')})", kaynak_dosya, zaman),
                    )
                    conn.execute("DELETE FROM ca7_bagimliliklar WHERE kaynak_job = ? AND hedef_job = ?", anahtar)
                    sayac["silinen_bag"] += 1

            conn.execute(
                "INSERT INTO ca7_yuklemeler (kaynak_dosya, is_sayisi, baglanti_sayisi, yuklenme_tarihi) VALUES (?, ?, ?, ?)",
                (kaynak_dosya, len(yeni_isler_map), len(yeni_bag_map), zaman),
            )

        self._onbellek_temizle()
        return sayac

    def _onbellek_temizle(self) -> None:
        with self._kilit:
            self._onbellek = None

    def _onbellek_getir(self) -> dict[str, Any]:
        """CA-7 iş, zamanlama ve bağlantı grafını bellek içi önbellekte tutar."""
        with self._kilit:
            if self._onbellek is not None:
                return self._onbellek
            with self._baglanti() as conn:
                zaman_map = self._zaman_haritasi(conn)
                is_bilgileri: dict[str, dict[str, Any]] = {}
                for r in conn.execute("SELECT * FROM ca7_isler ORDER BY job_adi"):
                    ad = str(r["job_adi"])
                    keys = r.keys()
                    zamanlar = zaman_map.get(ad, [])
                    is_bilgileri[ad] = {
                        "job_adi": ad,
                        "jcl_id": str(r["jcl_id"]) if "jcl_id" in keys else "",
                        "member": str(r["member"]) if "member" in keys else "",
                        "system": str(r["system"]) if "system" in keys else "",
                        "user_id": str(r["user_id"]) if "user_id" in keys else "",
                        "tur": str(r["tur"]),
                        "prose": str(r["prose"]) if "prose" in keys else "",
                        "aktif": bool(r["aktif"]),
                        "step_sayisi": int(r["step_sayisi"]) if "step_sayisi" in keys else 0,
                        "dd_sayisi": int(r["dd_sayisi"]) if "dd_sayisi" in keys else 0,
                        "calisma_sayisi": int(r["calisma_sayisi"]) if "calisma_sayisi" in keys else 0,
                        "son_calisma": str(r["son_calisma"]),
                        "son_calisma_tarih": julyen_tarih_bicimle(str(r["son_calisma"])),
                        "takvim": str(r["takvim"]),
                        "zaman_ozeti": _zaman_ozeti_uret(zamanlar),
                    }

                bagimliliklar: list[tuple[str, str, str]] = []
                on_komsu_tumu: dict[str, list[str]] = {}
                dev_komsu_tumu: dict[str, list[str]] = {}
                on_say: dict[str, int] = {}
                dev_say: dict[str, int] = {}
                for r in conn.execute("SELECT kaynak_job, hedef_job, schid FROM ca7_bagimliliklar"):
                    k, h = str(r["kaynak_job"]), str(r["hedef_job"])
                    r_schid = str(r["schid"] or "")
                    bagimliliklar.append((k, h, r_schid))
                    dev_komsu_tumu.setdefault(k, []).append(h)
                    on_komsu_tumu.setdefault(h, []).append(k)
                    dev_say[k] = dev_say.get(k, 0) + 1
                    on_say[h] = on_say.get(h, 0) + 1

                liste_satirlari: list[dict[str, Any]] = []
                for ad, bilgi in is_bilgileri.items():
                    zamanlar = zaman_map.get(ad, [])
                    ilk = zamanlar[0] if zamanlar else {}
                    on_n = on_say.get(ad, 0)
                    dev_n = dev_say.get(ad, 0)
                    liste_satirlari.append(
                        {
                            "job_adi": ad,
                            "tur": bilgi["tur"],
                            "aktif": bilgi["aktif"],
                            "son_calisma": bilgi["son_calisma"],
                            "takvim": bilgi["takvim"],
                            "baslangic": saat_bicimle(ilk.get("startm", "") or ilk.get("subtm", "")),
                            "bitis_hedef": saat_bicimle(ilk.get("dotm", "")),
                            "zaman_ozeti": bilgi["zaman_ozeti"],
                            "on_sart_sayisi": on_n,
                            "devam_sayisi": dev_n,
                            "beraber_calismaz": beraber_calismaz_mi(ad),
                        }
                    )

            self._onbellek = {
                "zaman_map": zaman_map,
                "is_bilgileri": is_bilgileri,
                "bagimliliklar": bagimliliklar,
                "on_komsu_tumu": on_komsu_tumu,
                "dev_komsu_tumu": dev_komsu_tumu,
                "liste_satirlari": liste_satirlari,
            }
            return self._onbellek

    def ozet_istatistikler(self) -> dict[str, Any]:
        with self._baglanti() as conn:
            son = conn.execute(
                "SELECT kaynak_dosya, yuklenme_tarihi FROM ca7_yuklemeler ORDER BY id DESC LIMIT 1"
            ).fetchone()
            return {
                "is_sayisi": int(conn.execute("SELECT COUNT(*) FROM ca7_isler").fetchone()[0]),
                "zamanlama_sayisi": int(
                    conn.execute("SELECT COUNT(*) FROM ca7_zamanlamalar").fetchone()[0]
                ),
                "baglanti_sayisi": int(
                    conn.execute("SELECT COUNT(*) FROM ca7_bagimliliklar").fetchone()[0]
                ),
                "silinen_sayisi": int(
                    conn.execute("SELECT COUNT(*) FROM ca7_silinen_akislar").fetchone()[0]
                ),
                "son_dosya": str(son["kaynak_dosya"]) if son else "",
                "son_yukleme": str(son["yuklenme_tarihi"]) if son else "",
                "db_yolu": str(self.db_yolu),
            }

    def _zaman_haritasi(self, conn: sqlite3.Connection) -> dict[str, list[dict[str, Any]]]:
        harita: dict[str, list[dict[str, Any]]] = {}
        for r in conn.execute("SELECT * FROM ca7_zamanlamalar ORDER BY job_adi, schid"):
            harita.setdefault(str(r["job_adi"]), []).append(dict(r))
        return harita

    def is_listele(
        self,
        arama: str = "",
        sadece_aktif: bool = False,
        sadece_bagli: bool = False,
        beraber_calismaz_goster: bool = False,
    ) -> list[dict[str, Any]]:
        arama_u = arama.strip().upper()
        onb = self._onbellek_getir()
        sonuc: list[dict[str, Any]] = []
        for s in onb["liste_satirlari"]:
            if not beraber_calismaz_goster and s["beraber_calismaz"]:
                continue
            if arama_u and arama_u not in s["job_adi"]:
                continue
            if sadece_aktif and not s["aktif"]:
                continue
            if sadece_bagli and (s["on_sart_sayisi"] == 0 and s["devam_sayisi"] == 0):
                continue
            sonuc.append(s)
        return sonuc

    def is_var_mi(self, job_adi: str) -> bool:
        """Verilen job adının ca7_isler tablosunda kayıtlı olup olmadığını döndürür."""
        hedef = str(job_adi or "").strip().upper()
        if not hedef:
            return False
        onb = self._onbellek_getir()
        return hedef in onb["is_bilgileri"]

    def komsu_haritalari(
        self, schid: str | None = None
    ) -> tuple[dict[str, dict[str, Any]], dict[str, list[str]], dict[str, list[str]], dict[str, list[dict[str, Any]]]]:
        """Önbellekten (is_bilgileri, on_komsu, dev_komsu, zaman_map) döndürür."""
        schid_filtre = str(schid).strip() if schid else ""
        onb = self._onbellek_getir()
        if not schid_filtre:
            return onb["is_bilgileri"], onb["on_komsu_tumu"], onb["dev_komsu_tumu"], onb["zaman_map"]
        on_komsu: dict[str, list[str]] = {}
        dev_komsu: dict[str, list[str]] = {}
        for k, h, r_schid in onb["bagimliliklar"]:
            if r_schid not in (schid_filtre, "000", ""):
                continue
            dev_komsu.setdefault(k, []).append(h)
            on_komsu.setdefault(h, []).append(k)
        return onb["is_bilgileri"], on_komsu, dev_komsu, onb["zaman_map"]

    def is_detay(
        self,
        job_adi: str,
        maks_derinlik: int = 300,
        schid: str | None = None,
    ) -> dict[str, Any]:
        """Seçili işin zamanlamalarını, doğrudan ve tam derinlikli ağaçlarını döndürür."""
        hedef = job_adi.strip().upper()
        schid_filtre = str(schid).strip() if schid else ""
        is_bilgileri, on_komsu, dev_komsu, zaman_map = self.komsu_haritalari(schid_filtre)

        if hedef not in is_bilgileri:
            raise KeyError(f"CA-7 işi bulunamadı: {hedef}")

        on_agac = agac_olustur(
            hedef,
            on_komsu,
            is_bilgileri,
            maks_derinlik=maks_derinlik,
        )
        dev_agac = agac_olustur(
            hedef,
            dev_komsu,
            is_bilgileri,
            maks_derinlik=maks_derinlik,
        )

        tum_schidler = sorted(
            {str(z.get("schid", "")) for z in zaman_map.get(hedef, []) if z.get("schid")}
        )
        return {
            "is": is_bilgileri[hedef],
            "zamanlamalar": zaman_map.get(hedef, []),
            "schidler": tum_schidler,
            "aktif_schid": schid_filtre,
            "dogrudan_on_sartlar": sorted(on_komsu.get(hedef, [])),
            "dogrudan_devamlar": sorted(dev_komsu.get(hedef, [])),
            "on_sart_agaci": on_agac,
            "devam_agaci": dev_agac,
        }
