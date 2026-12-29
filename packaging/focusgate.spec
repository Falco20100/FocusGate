# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec: one-dir bundle dist/FocusGate/FocusGate.exe."""

from pathlib import Path
import importlib.util

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

ROOT = Path(SPECPATH).parent


def _try(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except Exception:
        return []


hiddenimports = []
for pkg in ("tinyllm", "smartpy", "litellm", "langfuse", "openai"):
    hiddenimports += _try(collect_submodules, pkg)

# Drop test modules, tinyllm's heavy RAG stack and the LiteLLM proxy server.
hiddenimports = [
    m for m in hiddenimports
    if ".tests" not in m
    and not m.endswith("_test")
    and ".rag." not in m
    and not m.startswith("litellm.proxy")
]
# winrt / OCR modules loaded at runtime
hiddenimports += [
    "tiktoken_ext",
    "tiktoken_ext.openai_public",
    "winsdk.windows.media.ocr",
    "winsdk.windows.graphics.imaging",
    "winsdk.windows.storage.streams",
    "winsdk.windows.foundation",
    "winsdk.windows.foundation.collections",
    "winsdk.windows.globalization",
    "winrt.windows.ui.notifications",
    "winrt.windows.data.xml.dom",
    "winrt.windows.foundation",
    "winrt.windows.foundation.collections",
    "winrt.system",
]

datas = []
# tiktoken finds its plugins by scanning tiktoken_ext.__path__ and needs the
# BPE files offline, so ship both as plain files.
_spec = importlib.util.find_spec("tiktoken_ext")
for _dir in (_spec.submodule_search_locations or []) if _spec else []:
    datas.append((str(Path(_dir) / "openai_public.py"), "tiktoken_ext"))
_cache = ROOT / "packaging" / "tiktoken_cache"
if _cache.is_dir():
    datas += [(str(p), "tiktoken_cache") for p in _cache.iterdir() if p.is_file()]
for pkg in ("litellm", "langfuse", "openai", "tiktoken", "certifi"):
    datas += _try(collect_data_files, pkg)
for dist in (
    "litellm", "openai", "langfuse", "pydantic", "httpx", "tiktoken", "tenacity",
    "tokenizers", "jsonschema", "packaging", "anyio", "distro", "jiter", "sniffio",
    "certifi", "aiohttp", "requests", "PyYAML", "winsdk", "windows-toasts", "PySide6",
    "pydantic-core", "pydantic_core", "annotated-types", "typing_extensions",
):
    datas += _try(copy_metadata, dist)

a = Analysis(
    [str(ROOT / "packaging" / "entry.py")],
    pathex=[str(ROOT / "src")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter", "unittest", "pytest", "IPython", "matplotlib", "pandas", "scipy",
        "notebook", "torch", "transformers",
        # only needed by tinyllm's unused RAG stack / Sphinx docs
        "psycopg2", "asyncpg", "pgvector", "sqlalchemy", "sphinx", "numpydoc", "babel",
        "docutils", "snowballstemmer", "alabaster", "imagesize",
        # optional LiteLLM extras that FocusGate never uses
        "botocore", "boto3", "s3transfer", "huggingface_hub", "hf_xet", "tokenizers",
        "litellm.proxy",
        # Qt modules FocusGate does not use
        "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
        "PySide6.QtWebChannel", "PySide6.QtQuick", "PySide6.QtQuickWidgets", "PySide6.QtQml",
        "PySide6.QtQmlModels", "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.QtCharts",
        "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets", "PySide6.QtDataVisualization",
        "PySide6.QtGraphs", "PySide6.QtBluetooth", "PySide6.QtPositioning", "PySide6.QtLocation",
        "PySide6.QtSensors", "PySide6.QtSerialPort", "PySide6.QtSql", "PySide6.QtTest",
        "PySide6.QtDesigner", "PySide6.QtHelp", "PySide6.QtOpenGL", "PySide6.QtPdf",
        "PySide6.QtPdfWidgets", "PySide6.QtSpatialAudio", "PySide6.QtTextToSpeech",
        "PySide6.QtWebSockets", "PySide6.QtHttpServer", "PySide6.QtRemoteObjects",
        "PySide6.QtScxml", "PySide6.QtStateMachine", "PySide6.QtSvgWidgets",
        "PySide6.QtNetworkAuth", "PySide6.QtNfc", "PySide6.QtVirtualKeyboard",
        "PySide6.QtQuick3D", "PySide6.QtQuickControls2", "PySide6.QtQuickTest",
    ],
    noarchive=False,
    optimize=0,
)

# Trim files that hooks copied in but the app never loads.
_DROP_BIN = (
    "opengl32sw", "qt6quick", "qt6qml", "qt6pdf", "qt6opengl", "qt6designer", "qt6sql",
    "qt6test", "qt6xml", "qt6multimedia", "qt63d", "qt6charts", "qt6webengine",
    "qt6svgwidgets", "qt6shadertools", "qt6spatial", "qt6nfc", "qt6bluetooth",
    "qt6positioning", "qt6location", "qt6sensors", "qt6serialport", "qt6remoteobjects",
    "qt6scxml", "qt6statemachine", "qt6texttospeech", "qt6websockets", "qt6httpserver",
    "qt6networkauth", "qt6virtualkeyboard", "qt6quick3d", "qt6quickcontrols",
    "qt6quicktest", "qt6quicklayouts", "qt6quicktemplates", "qt6quickdialogs",
    "qt6quickshapes", "qt6quickwidgets", "qt6openglwidgets", "qt6pdfwidgets",
)
_DROP_DATA = (
    "/litellm/proxy/", "/pyside6/translations/", "/plugins/sqldrivers/", "/plugins/qmltooling/",
    "/plugins/designer/", "/plugins/multimedia/", "/plugins/quick/", "/plugins/scenegraph/",
    "/plugins/position/", "/plugins/sensors/", "/plugins/canbus/", "/plugins/generic/",
    "/translations/qtwebengine_locales/",
)


def _keep(entry):
    name = entry[0].replace("\\", "/").lower()
    return not any(needle in name for needle in _DROP_BIN + _DROP_DATA)


a.binaries = [e for e in a.binaries if _keep(e)]
a.datas = [e for e in a.datas if _keep(e)]

pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="FocusGate",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(ROOT / "packaging" / "assets" / "icon.ico"),
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="FocusGate",
)
