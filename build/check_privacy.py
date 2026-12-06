import argparse
import io
import os
from pathlib import Path
import re
import subprocess
import zipfile

# GitHub 托管的 Windows 构建机，用户名固定是 runneradmin。pywinpty 的预编译文件也是在同名用户的机器上
# 编出来的，里面带着它自己的 Rust 依赖路径（C:\Users\runneradmin\.cargo\...，3.1.2 里有 42 处），
# 和「当前用户目录」撞名，但不是这台机器写进去的。
# 例外只在三个条件同时成立时生效：用户名是 runneradmin、文件在 _internal/winpty/ 下、
# 路径紧跟着 .cargo。这些文件里别的用户目录写法照样会被报出来。
CI_USERNAME = "runneradmin"
CI_VENDOR_DIRS = ("_internal/winpty/",)
_CI_VENDOR_BUILD_PATH = re.compile(rb"c:[\\/]+users[\\/]+runneradmin[\\/]+\.cargo(?=[\\/])", re.IGNORECASE)


def strip_vendor_build_paths(where, data, username):
    """返回 (去掉第三方构建路径后的内容, 去掉了几处)。不满足条件时原样返回。"""
    if (username or "").lower() != CI_USERNAME or not where.startswith(CI_VENDOR_DIRS):
        return data, 0
    return _CI_VENDOR_BUILD_PATH.subn(b"<vendor-build-path>", data)


def privacy_patterns():
    username = os.environ["USERNAME"]
    locations = {
        "current Windows user path": {f"C:/Users/{username}", os.environ.get("USERPROFILE", "")},
        "local agents path": {"D:/Agents"},
    }
    literals = {}
    for label, paths in locations.items():
        for path in filter(None, paths):
            forward = path.replace("\\", "/")
            backward = forward.replace("/", "\\")
            for spelling in (forward, backward, backward.replace("\\", "\\\\")):
                literals[spelling] = label

    git = subprocess.run(
        ["git", "config", "--null", "--get", "user.email"], capture_output=True, check=False,
    )
    if git.returncode not in (0, 1):
        raise RuntimeError("could not read Git user.email; run git config --get user.email")
    emails = {git.stdout.rstrip(b"\0").decode("utf-8").strip()} if git.returncode == 0 else set()
    emails.update(os.environ.get(key, "").strip()
                  for key in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"))
    emails.discard("")
    if not emails:
        print("Git email: no user.email or author/committer email is configured.")
    for email in emails:
        literals[email] = "current Git email"

    return {
        value.encode(encoding).lower(): label
        for value, label in literals.items()
        for encoding in ("utf-8", "utf-16-le", "utf-16-be")
    }


def check_bytes(where, data, patterns, hits):
    lowered = data.lower()
    for value, label in patterns.items():
        if value in lowered:
            hits.add((where, label))


def check_pyinstaller(path, where, patterns, hits):
    from PyInstaller.archive.readers import CArchiveReader

    archive = CArchiveReader(str(path))
    for name, (_, _, _, _, typecode) in archive.toc.items():
        member = f"{where}!{name}"
        check_bytes(member, name.encode(), patterns, hits)
        check_bytes(member, archive.extract(name), patterns, hits)
        if typecode == "z":
            modules = archive.open_embedded_archive(name)
            for module in modules.toc:
                payload = modules.extract(module, raw=True)
                if payload is not None:
                    check_bytes(f"{member}!{module}", payload, patterns, hits)


def scan(bundle, patterns, username=""):
    hits = set()
    file_count = 0

    def raise_walk_error(error):
        raise error

    for directory, dirs, files in os.walk(bundle, onerror=raise_walk_error):
        for name in sorted([*dirs, *files]):
            path = Path(directory) / name
            where = path.relative_to(bundle).as_posix()
            if path.is_symlink() or path.is_junction():
                raise RuntimeError(f"unexpected link in bundle: {where}")
            check_bytes(where, where.encode(), patterns, hits)
            if name in dirs:
                continue
            if not path.is_file():
                raise RuntimeError(f"unexpected non-file in bundle: {where}")
            file_count += 1
            data = path.read_bytes()
            data, ignored = strip_vendor_build_paths(where, data, username)
            if ignored:
                print(f"Privacy note: {where} has {ignored} third-party build path(s) under "
                      f"C:\\Users\\{CI_USERNAME}\\.cargo; not from this machine, ignored on CI.")
            check_bytes(where, data, patterns, hits)
            if path.suffix.lower() == ".zip":
                with zipfile.ZipFile(io.BytesIO(data)) as archive:
                    for entry in archive.infolist():
                        member = f"{where}!{entry.filename}"
                        check_bytes(member, entry.filename.encode(), patterns, hits)
                        check_bytes(member, archive.read(entry), patterns, hits)
            if path.suffix.lower() == ".exe" and path.name.startswith("orch"):
                check_pyinstaller(path, where, patterns, hits)
    if not file_count:
        raise RuntimeError("bundle contains no files")
    return file_count, sorted(hits)


def main():
    parser = argparse.ArgumentParser(description="Check the release bundle for local identifiers.")
    parser.add_argument("bundle", type=Path)
    bundle = parser.parse_args().bundle
    try:
        if not bundle.is_dir():
            raise RuntimeError(f"bundle directory does not exist: {bundle}")
        file_count, hits = scan(bundle, privacy_patterns(), os.environ.get("USERNAME", ""))
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile) as error:
        raise SystemExit(f"Privacy scan failed: {error}") from error
    for where, label in hits:
        print(f"Privacy hit: {where} ({label})")
    if hits:
        raise SystemExit("Fix the reported inputs or build dependencies, then rebuild.")
    print(f"Privacy scan passed: {file_count} files (including binary files and archive members).")


if __name__ == "__main__":
    main()
