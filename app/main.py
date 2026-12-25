"""CA-7 İş Akışı Yöneticisi — Masaüstü / Yerel Web Başlatıcısı."""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser

import uvicorn

from app.server import uygulama_olustur


def _bos_port_bul(tercih: int = 8765) -> int:
    for port in (tercih, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return int(s.getsockname()[1])
            except OSError:
                continue
    return 8765


def _uygulama_penceresi_ac(url: str) -> None:
    """Windows'ta Edge/Chrome --app modunda (pencere gibi) açar; yoksa varsayılan tarayıcıyı kullanır."""
    time.sleep(0.7)
    if sys.platform == "win32":
        adaylar = [
            shutil.which("msedge"),
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            shutil.which("chrome"),
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        ]
        for tarayici in adaylar:
            if tarayici and os.path.exists(tarayici):
                try:
                    subprocess.Popen([tarayici, f"--app={url}"])
                    return
                except OSError:
                    continue
    webbrowser.open(url)


def _konsolsuz_akislari_koru() -> None:
    """PyInstaller console=False modunda sys.stdout/stderr None olduğunda çökmeyi önler."""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


def main() -> None:
    _konsolsuz_akislari_koru()
    port = _bos_port_bul(8765)
    url = f"http://127.0.0.1:{port}"
    app = uygulama_olustur()

    if os.environ.get("CA7_NO_BROWSER") != "1":
        threading.Thread(target=_uygulama_penceresi_ac, args=(url,), daemon=True).start()

    uvicorn.run(
        app,
        host="127.0.0.1",
        port=port,
        log_config=None,
        access_log=False,
    )


if __name__ == "__main__":
    main()
