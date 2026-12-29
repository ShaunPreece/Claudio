# -*- mode: python ; coding: utf-8 -*-
#
# PyInstaller spec for Claudio.
#
# onedir build (NOT onefile): onefile re-extracts the whole bundle (Python, wx,
# the voice packages and their runtimes) to a temp folder on every launch,
# making startup slow. onedir keeps it on disk next to the app exe.
#
# Build with ProjectBuilds/build.bat on Windows or ProjectBuilds/build-mac.sh on
# macOS. Both pass the --workpath and --distpath that keep PyInstaller's output
# under ProjectBuilds. On macOS the onedir app is wrapped in Claudio.app.

import os
import sys

_MAC = sys.platform == "darwin"

# Paths are derived from SPECPATH (the folder holding this spec), never from the
# current directory: PyInstaller can be invoked from anywhere, and a relative
# "Project/main.py" would then resolve against the caller's cwd.
_ROOT = os.path.dirname(SPECPATH)  # noqa: F821  (PyInstaller injects SPECPATH)
_PROJECT = os.path.join(_ROOT, "Project")

from PyInstaller.utils.hooks import (collect_all, collect_data_files,
                                     collect_submodules)

# The stamp step's own readings of the version, so the program, the installer
# and the Mac bundle cannot disagree. Each stops the build on a version it
# cannot read.
sys.path[:0] = [SPECPATH, _PROJECT]  # noqa: F821
from stamp_build import exe_version_resource, version_numbers  # noqa: E402
from version import __version__ as _version  # noqa: E402

datas = []
binaries = []
hiddenimports = []

# NVDA's controller client, loaded by win.selfdrive.speech through LoadLibrary.
# Nothing imports it, so PyInstaller's dependency graph cannot see it and it is
# bundled here by hand. It must keep the FLAT layout `_bundled` expects when
# frozen (sys._MEIPASS, no subfolder), which is not where it sits in the source
# tree.
#
# ITS ABSENCE IS SILENT AND LOOKS LIKE A LOGIC BUG. Without it NvdaChannel never
# loads, so it is skipped as a narration channel (SAPI is preferred anyway, so
# every announcement still works) and `silencer()` finds nothing to silence the
# user's reader with. `reader_running()` cannot cover for it: NVDA is not
# Narrator and SPI_GETSCREENREADER answers False with NVDA plainly running. The
# result is a run that talks perfectly over a screen reader nothing ever stops,
# which reads as the interrupt being broken rather than as a missing file.
#
# NVDA is Windows-only, so a Mac build leaves the client out.
if not _MAC:
    _nvda_client = os.path.join(_PROJECT, "win", "selfdrive", "bin",
                                "nvdaControllerClient.dll")
    if not os.path.exists(_nvda_client):
        raise SystemExit(
            "nvdaControllerClient.dll not found (%s); Self Drive would be "
            "unable to silence NVDA and would talk over it. Aborting build."
            % _nvda_client
        )
    binaries += [(_nvda_client, ".")]
    # The licence text travels with the binary, as its terms require.
    datas += [(os.path.join(_PROJECT, "win", "selfdrive", "bin",
                            "nvdaControllerClient-LICENSE.txt"), ".")]

# The menu bar item's picture, found beside mac/tray_image.py
# (ProjectBuilds/make_icons.py draws it).
if _MAC:
    datas += [(os.path.join(_PROJECT, "mac", "icons", name),
               os.path.join("mac", "icons"))
              for name in ("menu_bar.png", "menu_bar@2x.png")]

# Collect the Agent SDK. collect_all would also sweep in the ~230MB bundled
# CLI that ships inside the package (claude_agent_sdk/_bundled/claude.exe on
# Windows, _bundled/claude on macOS).
# Claudio is a front-end over the user's system-installed Claude Code, not a
# carrier of its own copy, so that binary is dropped from the build: it bloats
# the installer, and the SDK's resolver prefers it over the user's PATH install,
# so the app would run a version the in-app updater cannot update. engine.py pins
# cli_path to the PATH `claude` instead. Removing the file makes the SDK's
# bundled-CLI lookup miss and fall back to PATH as a further safeguard.
#
# There is a LICENSING reason as well, and it outranks the others: the SDK is
# MIT but that binary is Anthropic's proprietary Claude Code. Claudio is GPL v3,
# so shipping it would put non-free code inside a GPL package. Bundling it to
# make the installer self-contained looks like a convenience win and is not one.
def _is_bundled_cli(entry):
    return any(
        isinstance(part, str)
        and "_bundled" in part.replace("\\", "/")
        and os.path.basename(part.replace("\\", "/")) in ("claude.exe", "claude")
        for part in entry
    )


d, b, h = collect_all("claude_agent_sdk")
datas += [e for e in d if not _is_bundled_cli(e)]
binaries += [e for e in b if not _is_bundled_cli(e)]
hiddenimports += h

# Do NOT collect_all("mcp"): its optional mcp.cli submodule imports typer (not
# installed) and crashes collection. The SDK only uses mcp as a library, so let
# PyInstaller follow the real import graph. Pull mcp's library submodules
# explicitly but skip the cli package that needs typer.
hiddenimports += collect_submodules(
    "mcp", filter=lambda name: not name.startswith("mcp.cli")
)

# pydantic imports its submodules lazily by name, which PyInstaller's import
# graph does not follow, so they are named explicitly.
hiddenimports += collect_submodules("pydantic")

# The natural voice (voice/kokoro.py). These packages read files from beside
# themselves at run time: Kokoro's config, espeak-ng's DLL and pronunciation
# data, and the language tables the phonemiser loads.
for _package in ("kokoro_onnx", "espeakng_loader", "language_tags",
                 "phonemizer"):
    d, b, h = collect_all(_package)
    datas += d
    binaries += b
    hiddenimports += h

# Silero VAD (voice/vad.py), which the listen lock screens every sound with.
# faster-whisper loads it by path from its assets folder, and as plain Python
# the package is otherwise bundled without that folder. Missing, the lock would
# fail on the first sound it heard, so the build stops instead.
_silero = collect_data_files("faster_whisper", includes=["assets/*.onnx"])
if not any(src.endswith("silero_vad_v6.onnx") for src, _dest in _silero):
    raise SystemExit("faster_whisper/assets/silero_vad_v6.onnx not found; the "
                     "listen lock could not screen sound. Aborting build.")
datas += _silero

# The build stamp (Project/_build_info.py) is written by ProjectBuilds/
# stamp_build.py just before this spec runs, and is read at runtime via a
# try/except import in app_version.py. Name it explicitly so it is always
# bundled. If it is somehow missing (spec run without stamping first), skip it
# rather than failing: app_version.py then falls back to its "dev" path.
if os.path.exists(os.path.join(_PROJECT, "_build_info.py")):
    hiddenimports += ["_build_info"]
else:
    print("WARNING: Project/_build_info.py missing; run ProjectBuilds/"
          "stamp_build.py before building so the app reports its build stamp.")

a = Analysis(
    [os.path.join(_PROJECT, "main.py")],
    pathex=[_PROJECT],  # top-level modules (engine, ui.*, child_processes, ...)
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # Each system leaves out the other's half of the platform layer, which is
    # reached only under its own `sys.platform`. On Windows, also pywin32's MFC
    # modules: only win32com's makepy reaches them, for a progress window
    # Claudio never opens, and win32ui needs mfc140u.dll, which is not bundled
    # (tests/test_no_mfc.py).
    excludes=["win"] if _MAC else ["win32ui", "pywin", "mac"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Claudio",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,  # windowed GUI app, no console window
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    # The Mac app's icon is the bundle's, below.
    icon=None if _MAC else os.path.join(_ROOT, "ProjectAssets", "icons",
                                        "Claudio.ico"),
    version=None if _MAC else exe_version_resource(_version),
    # build-mac.sh sets these. PyInstaller signs every collected binary with
    # them, inside out, which a signature applied to the finished bundle with
    # `codesign --deep` does not do reliably. With no identity it signs ad hoc,
    # which an Apple silicon Mac needs before it runs anything.
    codesign_identity=os.environ.get("CLAUDIO_SIGN_IDENTITY") or None,
    entitlements_file=os.environ.get("CLAUDIO_ENTITLEMENTS") or None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Claudio",
)

if _MAC:
    app = BUNDLE(  # noqa: F821  (PyInstaller injects BUNDLE)
        coll,
        name="Claudio.app",
        icon=os.path.join(_ROOT, "ProjectAssets", "icons", "Claudio.icns"),
        bundle_identifier="com.claudio.app",
        codesign_identity=os.environ.get("CLAUDIO_SIGN_IDENTITY") or None,
        entitlements_file=os.environ.get("CLAUDIO_ENTITLEMENTS") or None,
        info_plist={
            "CFBundleName": "Claudio",
            "CFBundleDisplayName": "Claudio",
            # The full version, label included, is what Claudio shows; macOS
            # compares CFBundleVersion, which must be numbers only.
            "CFBundleShortVersionString": _version,
            "CFBundleVersion": version_numbers(_version),
            "NSHighResolutionCapable": True,
            "NSMicrophoneUsageDescription":
                "Claudio listens for voice input when you ask it to.",
            # mac/voiceover_tap.py taps system audio to hear whether
            # VoiceOver is sounding; without this key the tap may carry only
            # silence and macOS never asks.
            "NSAudioCaptureUsageDescription":
                "Claudio checks whether VoiceOver is speaking, so that it "
                "does not talk over it. Nothing is recorded or kept.",
            # mac/updater.open_claude_terminal drives Terminal with AppleScript.
            "NSAppleEventsUsageDescription":
                "Claudio opens Claude Code in Terminal when you ask it to.",
        },
    )
