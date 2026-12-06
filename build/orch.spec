from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable,
    VarFileInfo, VarStruct, VSVersionInfo,
)


build_dir = Path(SPECPATH).resolve()
root = build_dir.parent
icon = str(build_dir / "orch.ico")

version_file = root / "VERSION"
demo = root / "templates" / "demo-project"
for required in (version_file, demo / "agents.toml", demo / "README.md",
                 demo / "tasks" / "hello-orch.md"):
    if not required.is_file():
        raise SystemExit(f"Missing release-core input: {required.relative_to(root)}")
version = version_file.read_text(encoding="utf-8").strip()
parts = version.split(".")
if len(parts) != 3 or not all(part.isascii() and part.isdecimal() and int(part) <= 65535
                              for part in parts):
    raise SystemExit("VERSION must contain three integers from 0 to 65535 (major.minor.patch).")
file_version = tuple(map(int, parts)) + (0,)


def windows_version(filename, description):
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=file_version, prodvers=file_version, fileType=1),
        kids=[
            StringFileInfo([StringTable("040904B0", [
                StringStruct("FileDescription", description),
                StringStruct("FileVersion", version),
                StringStruct("OriginalFilename", filename),
                StringStruct("ProductName", "Orch"),
                StringStruct("ProductVersion", version),
            ])]),
            VarFileInfo([VarStruct("Translation", [1033, 1200])]),
        ],
    )


winpty_datas, winpty_binaries, winpty_hiddenimports = collect_all("winpty", include_py_files=False)

hiddenimports = [
    "chat",
    "console",
    "webview.platforms.edgechromium",
    "webview.platforms.winforms",
    "clr",
    "clr_loader",
    "pythonnet",
    "pystray._win32",
    *collect_submodules("clr_loader"),
    *collect_submodules("pythonnet"),
    *winpty_hiddenimports,
]

# The webview hook collects the Windows assemblies and native loaders in lib/.
# Keep the JS and managed Python.NET assemblies at their package-relative paths.
datas = [
    (str(root / "dashboard.html"), "."),
    (str(root / "ui"), "ui"),
    (str(version_file), "."),
    (str(root / "dsh-headless.patch.yml"), "."),
    (str(root / "skills"), "skills"),
    (str(demo), "templates/demo-project"),
    (str(root / "docs" / "QUICKSTART.md"), "docs"),
    *collect_data_files("webview", subdir="js"),
    *collect_data_files("pythonnet", subdir="runtime"),
    *collect_data_files("clr_loader"),
    *winpty_datas,
]
xterm_dir = root / "assets" / "vendor" / "xterm"
for name in ("xterm.js", "xterm.css", "addon-fit.js", "LICENSE-xterm.txt", "LICENSE-addon-fit.txt"):
    datas.append((str(xterm_dir / name), "assets/vendor/xterm"))

fonts = root / "assets" / "fonts"
for path in sorted(fonts.iterdir()):
    if path.is_file() and path.suffix in (".woff2", ".txt"):
        datas.append((str(path), "assets/fonts"))

brand = root / "assets" / "brand"
# Pack top-level artwork and icons, excluding the raw/ and prompts/ directories.
datas.extend((str(path), "assets/brand") for path in sorted(brand.iterdir()) if path.is_file())
for character in ("claude", "chatgpt", "gemini", "deepseek"):
    directory = root / "assets" / "characters" / character
    datas.extend((str(path), directory.relative_to(root).as_posix())
                 for path in sorted(directory.glob("*.webp")) if path.is_file())

cli = Analysis(
    [str(root / "orch.py")],
    pathex=[str(root)],
    binaries=winpty_binaries,
    datas=datas,
    hiddenimports=[*hiddenimports, "desktop"],
)
desktop = Analysis(
    [str(root / "desktop.py")],
    pathex=[str(root)],
    binaries=winpty_binaries,
    datas=datas,
    hiddenimports=hiddenimports,
)

cli_exe = EXE(
    PYZ(cli.pure),
    cli.scripts,
    exclude_binaries=True,
    name="orch",
    console=True,
    contents_directory="_internal",
    icon=icon,
    version=windows_version("orch.exe", "Orch Command Line"),
    upx=False,
)
desktop_exe = EXE(
    PYZ(desktop.pure),
    desktop.scripts,
    exclude_binaries=True,
    name="orch-desk",
    console=False,
    contents_directory="_internal",
    icon=icon,
    version=windows_version("orch-desk.exe", "Orch Desktop"),
    upx=False,
)

collect = COLLECT(
    cli_exe,
    desktop_exe,
    cli.binaries,
    desktop.binaries,
    cli.datas,
    desktop.datas,
    name="Orch",
    upx=False,
)
