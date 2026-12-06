from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules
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


hiddenimports = [
    "harness",
    *collect_submodules("harness"),
    "procs",
    "roles",
    "runtime_bridge",
]

datas = [
    (str(root / "ui"), "ui"),
    (str(version_file), "."),
    (str(root / "dsh-headless.patch.yml"), "."),
    (str(root / "skills"), "skills"),
    (str(root / "templates"), "templates"),
]

# Ship the artwork the dashboard actually uses. Raw sources, prompt notes and the
# xterm bundle stay out of the runtime: the shell no longer renders a terminal.
asset_excludes = {
    ("vendor", "xterm"),
    ("brand", "raw"),
    ("brand", "prompts"),
    ("characters", "raw"),
    ("characters", "ref"),
    ("characters", "prompts"),
}
assets = root / "assets"
for path in sorted(assets.rglob("*")):
    if not path.is_file():
        continue
    relative = path.relative_to(assets)
    if any(relative.parts[:len(prefix)] == prefix for prefix in asset_excludes):
        continue
    datas.append((str(path), f"assets/{relative.parent.as_posix()}"))

analysis = Analysis(
    [str(root / "orch.py")],
    pathex=[str(root)],
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["webview", "clr", "clr_loader", "pythonnet", "pystray", "winpty"],
)

runtime_exe = EXE(
    PYZ(analysis.pure),
    analysis.scripts,
    exclude_binaries=True,
    name="orch-runtime",
    console=True,
    contents_directory="_internal",
    icon=icon,
    version=windows_version("orch-runtime.exe", "Orch Runtime"),
    upx=False,
)

COLLECT(
    runtime_exe,
    analysis.binaries,
    analysis.datas,
    name="OrchRuntime",
    upx=False,
)
