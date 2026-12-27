# PyInstaller spec for Tekstitys.
#
# Bundles the PySide6 app together with the Rust core binary and its own
# runtime dependencies (ffmpeg/ffprobe, local Orukeet worker, bundled fonts) so
# the result runs standalone on a machine with none of this repo, `uv`, or
# a Rust toolchain installed. core_client.py and fonts.py know to look for
# these same relative paths (rust/target/release/core, rust/bin/,
# rust/src/fonts) under `sys._MEIPASS` / next to the executable when frozen.
#
# Build (from the pyside/ directory, after `cargo build --release` in
# rust/ has produced rust/target/release/core):
#   uv tool run pyinstaller tekstitys.spec --noconfirm
#
# Output: dist/Tekstitys.app (macOS) — a plain onedir bundle is used
# (not --onefile) so startup doesn't pay a self-extraction cost every launch.

import runpy
import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_all

block_cipher = None

repo_root = Path(SPECPATH).resolve().parent
pyside_dir = repo_root / "pyside"
rust_dir = repo_root / "rust"
versions = runpy.run_path(str(repo_root / "scripts" / "bundle_version.py"))
bundle_version = versions["bundle_version"](repo_root)

import json
import os

sparkle = json.loads((repo_root / "packaging" / "sparkle" / "config.json").read_text())
# The public key is derived from the signing secret by the release workflow
# (scripts/sparkle_public_key.py), never committed, so the key that signs an
# update and the key the app checks can not drift. No secret: no Sparkle keys.
sparkle_info = runpy.run_path(str(repo_root / "scripts" / "sparkle_info.py"))[
    "sparkle_info"
](sparkle["feed_url"], os.environ.get("SPARKLE_PUBLIC_KEY", ""))

needed = runpy.run_path(str(repo_root / "scripts" / "bundle_contents.py"))["needed"]

# (source, destination-relative-to-bundle-root) pairs. Destinations mirror
# the dev checkout's own layout so nothing in core_client.py/fonts.py needs
# a frozen-specific path beyond checking sys._MEIPASS / sys.executable.
datas = [
    (str(rust_dir / "src" / "fonts"), "rust/src/fonts"),
    # CHANGELOG.md at the bundle's pyside/ path, matching the dev-checkout
    # location changelog_path() falls back to, so What's New works bundled.
    (str(repo_root / "CHANGELOG.md"), "pyside"),
    # CapSlap's licence asks that its notice go with every copy.
    (str(repo_root / "LICENSE"), "licenses"),
    (str(rust_dir / "src" / "font-licenses"), "licenses/fonts"),
]
binaries = [
    (str(rust_dir / "target" / "release" / "core"), "rust/target/release"),
]

bin_dir = rust_dir / "bin"
whisper_cli = bin_dir / "whisper-cli-macos-arm64"
whisper_lib_dir = bin_dir / "lib" / "libinternal"
if sys.platform == "darwin":
    whisper_libraries = list(whisper_lib_dir.glob("*.dylib"))
    if not whisper_cli.is_file() or not whisper_libraries or any(
        not library.is_file() for library in whisper_libraries
    ):
        raise SystemExit(
            "Whisper runtime is incomplete: expected rust/bin/whisper-cli-macos-arm64 "
            "and rust/bin/lib/libinternal/*.dylib"
        )
if bin_dir.exists():
    for entry in bin_dir.iterdir():
        if (
            entry.name.endswith((".bak", ".capslap.json"))
            or entry.name == "test_input.mp4"
        ):
            continue  # build leftovers / fixtures, not runtime dependencies
        dest = f"rust/bin/{entry.relative_to(bin_dir)}"
        if entry.is_dir():
            datas.append((str(entry), dest))
        elif entry.suffix.lower() in {".txt", ".md"}:
            datas.append((str(entry), "rust/bin"))
        else:
            # ffmpeg/ffprobe are sometimes a symlink into a local Homebrew
            # install on the machine that builds this — resolve to the real
            # file so the bundle carries actual binary content, not a
            # symlink pointing at a path that won't exist elsewhere.
            binaries.append((str(entry.resolve()), "rust/bin"))

# Voikko ctypes loads are not visible to PyInstaller's import analysis.
voikko_bundle = repo_root / "scripts" / "voikko" / "bundle"
if sys.platform == "darwin":
    voikko_libs = voikko_bundle / "native" / "macos" / "lib"
    if not (voikko_libs / "libvoikko.1.dylib").is_file():
        raise SystemExit("Run scripts/voikko/ci_collect_macos.py before packaging")
    for library in voikko_libs.glob("*.dylib"):
        binaries.append((str(library), "voikko/lib"))
    datas.extend([
        (str(voikko_bundle / "native" / "dict"), "voikko/voikko"),
        (str(voikko_bundle / "licenses"), "voikko/licenses"),
        (str(pyside_dir / "punakyna" / "LICENSE"), "voikko/licenses/punakyna"),
        (str(pyside_dir / "punakyna" / "UPSTREAM_COMMIT"), "voikko/licenses/punakyna"),
    ])

a = Analysis(
    [str(pyside_dir / "app" / "main.py")],
    pathex=[str(pyside_dir)],
    binaries=binaries,
    datas=datas,
    hiddenimports=["objc"],  # Sparkle bridge (app/services/updates.py)
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    cipher=block_cipher,
)

# Ship a console executable beside the GUI app so the CLI is usable from the
# DMG without installing this source package or a separate Python runtime.
cli_analysis = Analysis(
    [str(pyside_dir / "app" / "cli_entry.py")],
    pathex=[str(pyside_dir)],
    binaries=[],
    datas=[],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    cipher=block_cipher,
)

# The Rust core starts the worker as a program of its own, without a system
# Python. Its libraries are in the app like the others, not packed inside it: a
# packed one unpacks itself at every start, holds a second copy of what the app
# has already, and cannot be packed any better in the disk image.
orukeet_datas, orukeet_binaries, orukeet_hidden = collect_all("orukeet")
worker_analysis = Analysis(
    [str(pyside_dir / "app" / "services" / "orukeet_worker.py")],
    pathex=[str(pyside_dir)],
    binaries=orukeet_binaries,
    datas=orukeet_datas,
    hiddenimports=orukeet_hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # Tools for development that its dependencies mention but do not need.
    excludes=["pytest", "_pytest", "pygments", "setuptools", "pkg_resources", "pip"],
    noarchive=False,
    cipher=block_cipher,
)
worker_pyz = PYZ(worker_analysis.pure, worker_analysis.zipped_data, cipher=block_cipher)
worker_exe = EXE(
    worker_pyz,
    worker_analysis.scripts,
    [],
    exclude_binaries=True,
    name="orukeet-worker",
    debug=False,
    strip=False,
    upx=False,
    console=True,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)
cli_pyz = PYZ(cli_analysis.pure, cli_analysis.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Tekstitys",
    debug=False,
    strip=False,
    upx=False,
    console=False,
    icon=str(pyside_dir / "app" / "resources" / "icon.icns")
    if sys.platform == "darwin"
    else str(pyside_dir / "app" / "resources" / "icon.ico"),
)

cli_exe = EXE(
    cli_pyz,
    cli_analysis.scripts,
    [],
    exclude_binaries=True,
    name="TekstitysCLI",
    debug=False,
    strip=False,
    upx=False,
    console=True,
)

# ORDER MATTERS in this argument list, in both directions:
# - The GUI exe must stay FIRST: BUNDLE names the bundle's
#   CFBundleExecutable after the first EXECUTABLE in the TOC, so putting a
#   console exe first would make Finder launch the CLI instead of the editor.
# - COLLECT/BUNDLE inherit `console` from the LAST EXE: cli_exe and
#   worker_exe are console=True, so the inherited value is True and
#   PyInstaller's default would write LSBackgroundOnly=true into Info.plist —
#   a background-only app that never receives keyboard focus, which broke
#   caption editing in v26.10.26.2 through v26.11.05.3.
# The explicit LSBackgroundOnly/LSUIElement keys in info_plist below are
# what overrides the inherited console=True; the release workflow verifies
# the built plist. Do not remove them.
coll = COLLECT(
    exe,
    cli_exe,
    worker_exe,
    needed(a.binaries),
    needed(cli_analysis.binaries),
    needed(worker_analysis.binaries),
    a.zipfiles + cli_analysis.zipfiles + worker_analysis.zipfiles,
    needed(a.datas),
    needed(cli_analysis.datas),
    needed(worker_analysis.datas),
    strip=False,
    upx=False,
    name="Tekstitys",
)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="Tekstitys.app",
        icon=str(pyside_dir / "app" / "resources" / "icon.icns"),
        bundle_identifier="com.tekstitys.app",
        version=bundle_version,
        info_plist={
            "CFBundleName": "Tekstitys",
            "CFBundleDisplayName": "Tekstitys",
            # The languages the app's own text comes in. macOS shows Sparkle's
            # update window and the system panels only in one of these.
            "CFBundleDevelopmentRegion": "en",
            "CFBundleLocalizations": ["en"],
            "CFBundleShortVersionString": versions["display_version"](bundle_version),
            "CFBundleVersion": bundle_version,
            # This is a foreground GUI app. PyInstaller's generated default
            # marks it background-only, which removes it from Cmd-Tab and
            # prevents it receiving app-level shortcuts such as Cmd-Q.
            "LSBackgroundOnly": False,
            "LSUIElement": False,
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "15.0",
            **sparkle_info,
        },
    )
