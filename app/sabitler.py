"""Uygulama dosya yolları ve sabitleri (kaynak, kurulu .exe ve portable uyumlu)."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def _veri_koku() -> Path:
    """Veri kök klasörünü belirler (kaynak: proje, .exe: portable veya LOCALAPPDATA)."""
    if not getattr(sys, "frozen", False):
        return Path(__file__).resolve().parent.parent
    exe_klasor = Path(sys.executable).resolve().parent
    if (exe_klasor / "portable.txt").exists():
        return exe_klasor
    taban = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(taban) / "CA7_Akis_Yoneticisi"


def _kaynak_koku() -> Path:
    """Statik varlıkların (web/, assets/) bulunduğu kök klasör."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent.parent


PROJE_KOKU = _veri_koku()
KAYNAK_KOKU = _kaynak_koku()
WEB_DIZINI = KAYNAK_KOKU / "web"
ASSETS_DIZINI = KAYNAK_KOKU / "assets"
