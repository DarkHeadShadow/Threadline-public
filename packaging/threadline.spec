# PyInstaller spec: Threadline as a self-contained desktop app (one folder; on macOS a .app bundle).
#
# Build from the repository root, after the UI is built (cd ui && npm ci && npm run build):
#   pyinstaller packaging/threadline.spec --noconfirm --distpath packaging/dist --workpath packaging/build
# Output: packaging/dist/Threadline/ (Windows, Linux) or packaging/dist/Threadline.app (macOS).
# On macOS put packaging/build/threadline.icns in place first (packaging/macos/make-icns.sh).
# See packaging/README.md. The tests are not packed, nor are the speech models (the user downloads one, see core/speech.py).

import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules

ROOT = Path(SPECPATH).parent  # noqa: F821 - defined by PyInstaller
BRAND = ROOT / "assets" / "brand"

if not (ROOT / "ui" / "dist" / "index.html").exists():
    raise SystemExit("ui/dist is missing: build the UI first (cd ui && npm ci && npm run build).")

datas = [
    (str(ROOT / "ui" / "dist"), "ui/dist"),                                   # the UI and the user manual (Súgó)
    (str(ROOT / "threadline" / "core" / "schema"), "threadline/core/schema"),  # database migrations, read at start
    (str(ROOT / "threadline" / "core" / "ocr_windows.ps1"), "threadline/core"),  # the Windows text recogniser's helper (OCR)
    (str(ROOT / "LICENSE"), "."), (str(ROOT / "NOTICE"), "."),
    (str(ROOT / "THIRD-PARTY-NOTICES.md"), "."), (str(ROOT / "THIRD-PARTY-LICENSES.txt"), "."),
    (str(ROOT / "licenses"), "licenses"),
    (str(BRAND / "threadline.ico"), "assets/brand"),
    (str(BRAND / "png"), "assets/brand/png"),
] + collect_data_files("faster_whisper")      # speech-to-text: its voice-activity model (silero_vad_*.onnx)

# speech-to-text: CTranslate2 and ONNX Runtime ship their native libraries inside the packages
binaries = collect_dynamic_libs("ctranslate2") + collect_dynamic_libs("onnxruntime")

hiddenimports = (
    collect_submodules("uvicorn")          # uvicorn picks its protocol and loop modules by name at run time
    + collect_submodules("threadline.importers")
    + collect_submodules("faster_whisper")
    + ["tzdata", "ctranslate2", "onnxruntime", "av", "tokenizers", "numpy", "huggingface_hub"]
)

if sys.platform == "win32":
    icon = str(BRAND / "threadline.ico")
elif sys.platform == "darwin":
    icns = ROOT / "packaging" / "build" / "threadline.icns"
    icon = str(icns) if icns.exists() else None
else:
    icon = None

a = Analysis(  # noqa: F821
    [str(ROOT / "packaging" / "entry.py")],
    pathex=[str(ROOT)],
    datas=datas,
    binaries=binaries,
    hiddenimports=hiddenimports,
    excludes=["threadline.tests", "pytest", "_pytest", "tkinter"],
    noarchive=False,
)
pyz = PYZ(a.pure)  # noqa: F821

exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Threadline",
    console=False,               # a desktop app: no console window (errors go to the log in the user's data folder)
    icon=icon,
    upx=False,
)

coll = COLLECT(  # noqa: F821
    exe, a.binaries, a.datas,
    strip=False, upx=False,
    name="Threadline",
)

if sys.platform == "darwin":
    app = BUNDLE(  # noqa: F821
        coll,
        name="Threadline.app",
        icon=icon,
        bundle_identifier="com.darkheadshadow.threadline",
        info_plist={
            "CFBundleDisplayName": "Threadline",
            "CFBundleShortVersionString": "0.2.1",
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "11.0",
        },
    )
