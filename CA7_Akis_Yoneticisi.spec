# -*- mode: python ; coding: utf-8 -*-
# PyInstaller tanımı (onedir, konsolsuz). Derleme: build_exe.bat

a = Analysis(
    ["app/main.py"],
    pathex=["."],
    datas=[("web", "web"), ("assets", "assets")],
    hiddenimports=[
        "uvicorn.logging",
        "uvicorn.loops",
        "uvicorn.loops.auto",
        "uvicorn.protocols",
        "uvicorn.protocols.http",
        "uvicorn.protocols.http.auto",
        "uvicorn.protocols.websockets",
        "uvicorn.protocols.websockets.auto",
        "uvicorn.lifespan",
        "uvicorn.lifespan.on",
    ],
    excludes=["tkinter", "PySide6", "PyQt6"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="CA7_Akis_Yoneticisi",
    console=False,
    icon="assets/logo.ico",
)
coll = COLLECT(exe, a.binaries, a.datas, name="CA7_Akis_Yoneticisi")
