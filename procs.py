"""Launch agent executables directly and manage their process trees."""
from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
from pathlib import Path


class UnresolvedShim(OSError):
    """A shell shim could not be translated to a direct command."""


_CMD_ENTRY = re.compile(r'"(?:%dp0%|%~dp0)[\\/]*([^"\r\n]+?\.[cm]?js)"', re.I)
_PS_ENTRY = re.compile(r'"\$(?:basedir|\{basedir\}|PSScriptRoot)[\\/]+([^"\r\n]+?\.[cm]?js)"', re.I)
_NPM_ENTRY = re.compile(r'"NPM_CLI_JS=%~dp0[\\/]+([^"\r\n]+?npm-cli\.js)"', re.I)
_CREATE_SUSPENDED = 0x00000004


_DP0 = re.compile(r"%~?dp0%?[\\/]*", re.I)
_SET_ENV = re.compile(r'^\s*set\s+"([A-Za-z_][A-Za-z0-9_]*)=([^"%]*)"\s*$', re.I)
_SHIM_VARS = {"dp0", "_prog", "pathext", "npm_prefix_js", "npm_cli_js", "node_exe", "npm_prefix_npm_cli_js"}
_EXE_LINE = re.compile(r'"((?:%dp0%|%~dp0)[^"]*?\.exe)"((?:\s+(?:"[^"]*"|[^\s"%&|]+))*)\s+%\*', re.I)
_TOKEN = re.compile(r'"([^"]*)"|(\S+)')
_SHIM_STEP = re.compile(r'^\s*(?:if\s+(not\s+)?exist\s+"([^"]+)"\s*)?(?:(\()|set\s+"([A-Za-z_]\w*)=([^"]*)")\s*$', re.I)
_VARIABLE = re.compile(r"%([A-Za-z_]\w*)%")


def _expand_dp0(text: str, folder: Path) -> str:
    return _DP0.sub(lambda _m: str(folder) + os.sep, text)


def _shim_variables(source: str, folder: Path) -> dict[str, str]:
    """按顺序执行垫片里的 set 和 if [not] exist，得到变量的最终值（dsh 的入口路径就是这样选出来的）。"""
    values: dict[str, str] = {}
    blocks: list[bool] = []

    def expand(text):
        return _VARIABLE.sub(lambda m: values.get(m[1].lower(), m[0]), _expand_dp0(text, folder))

    for line in source.splitlines():
        if line.lstrip().startswith(")"):
            held = blocks.pop() if blocks else True
            if re.match(r"\s*\)\s*else\s*\($", line.rstrip(), re.I):
                blocks.append(not held)
            continue
        step = _SHIM_STEP.match(line)
        if not step:
            continue
        negated, tested, opens, name, value = step.groups()
        holds = all(blocks) and (not tested or os.path.exists(os.path.normpath(expand(tested))) != bool(negated))
        if opens:
            blocks.append(holds)
        elif holds:
            values[name.lower()] = expand(value)
    return values


def _direct_exe_launch(source: str, path: Path) -> tuple[list[str], dict[str, str]] | None:
    """垫片最后直接起一个 .exe（例如 npm 装的 claude.exe、DeepSeek Harness.exe 当 node 用）。

    返回 (参数数组, 垫片里 set 的环境变量)；不是这种垫片返回 None。
    """
    match = _EXE_LINE.search(source)
    if not match:
        return None
    exe = Path(os.path.normpath(_expand_dp0(match[1], path.parent)))
    if not exe.is_file():
        raise UnresolvedShim(path)
    values = _shim_variables(source, path.parent)
    extra = [_VARIABLE.sub(lambda m: values.get(m[1].lower(), m[0]),
                           _expand_dp0(t[1] if t[1] is not None else t[2], path.parent))
             for t in _TOKEN.finditer(match[2] or "")]
    if any(_VARIABLE.search(arg) for arg in extra):
        raise UnresolvedShim(path)
    env = {}
    for line in source.splitlines():
        hit = _SET_ENV.match(line)
        if hit and hit[1].lower() not in _SHIM_VARS:
            env[hit[1]] = hit[2]
    return [str(exe), *[os.path.normpath(a) if ("\\" in a or "/" in a) else a for a in extra]], env


def resolve_launch(argv: list[str]) -> tuple[list[str], dict[str, str]]:
    """resolve_command 的完整版：同时返回垫片要求的额外环境变量（通常为空）。"""
    name, *args = argv
    found = shutil.which(name)
    if not found and os.name == "nt":
        for directory in os.get_exec_path():
            candidate = Path(directory) / (name if name.lower().endswith(".ps1") else name + ".ps1")
            if os.path.isfile(candidate):
                found = str(candidate)
                break
    if not found:
        raise FileNotFoundError(f"找不到命令 {name}")
    path = Path(found).absolute()
    if path.suffix.lower() in (".cmd", ".bat"):
        try:
            source = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError) as exc:
            raise UnresolvedShim(path) from exc
        direct = _direct_exe_launch(source, path)
        if direct is not None:
            return [*direct[0], *args], direct[1]
    return _resolve_node_shim(argv), {}


def resolve_command(argv: list[str]) -> list[str]:
    """Resolve a command to an executable and translate recognized shims.

    垫片还要求额外环境变量时（例如 dsh 要 ELECTRON_RUN_AS_NODE=1）抛 UnresolvedShim：
    只拿参数数组去起会启动错的程序，这种情况调用方要改用 resolve_launch。
    """
    command, env = resolve_launch(argv)
    if env:
        raise UnresolvedShim(command[0])
    return command


def launch_env(extra: dict[str, str], env: dict | None = None) -> dict | None:
    """把垫片要求的环境变量合进 env；没有额外变量时原样返回 env。"""
    if not extra:
        return env
    return {**(os.environ if env is None else env), **extra}


def _resolve_node_shim(argv: list[str]) -> list[str]:
    name, *args = argv
    found = shutil.which(name)
    if not found and os.name == "nt":
        # PATHEXT normally excludes .ps1.
        for directory in os.get_exec_path():
            candidate = Path(directory) / (name if name.lower().endswith(".ps1") else name + ".ps1")
            if os.path.isfile(candidate):
                found = str(candidate)
                break
    if not found:
        raise FileNotFoundError(f"找不到命令 {name}")
    path = Path(found).absolute()
    suffix = path.suffix.lower()
    if suffix not in (".cmd", ".bat", ".ps1"):
        return [str(path), *args]
    try:
        source = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        raise UnresolvedShim(path) from exc
    if suffix == ".ps1":
        entries = _PS_ENTRY.findall(source)
    else:
        npm_entry = _NPM_ENTRY.search(source) if path.stem.lower() == "npm" else None
        entries = [npm_entry[1]] if npm_entry else _CMD_ENTRY.findall(source)
    if not entries:
        raise UnresolvedShim(path)
    # The Node.js npm launcher can mention npm-prefix.js before its actual CLI.
    scripts = [path.parent / entry.replace("\\", "/") for entry in entries]
    script = scripts[0]
    if path.stem.lower() == "npm":
        script = next((entry for entry in scripts if entry.name.lower() == "npm-cli.js"), script)
    if not os.path.isfile(script):
        raise UnresolvedShim(path)
    local_node = path.parent / "node.exe"
    node = str(local_node) if os.path.isfile(local_node) else shutil.which("node.exe" if os.name == "nt" else "node")
    if not node:
        raise FileNotFoundError(f"{path} 需要 Node.js")
    return [str(Path(node).absolute()), str(script.resolve()), *args]


if os.name == "nt":
    import ctypes
    from ctypes import wintypes as w

    class _BasicLimits(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong),
                    ("PerJobUserTimeLimit", ctypes.c_longlong), ("LimitFlags", w.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t), ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", w.DWORD), ("Affinity", ctypes.c_size_t),
                    ("PriorityClass", w.DWORD), ("SchedulingClass", w.DWORD)]

    class _ExtendedLimits(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", _BasicLimits), ("IoInfo", ctypes.c_ulonglong * 6),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    class _ThreadEntry(ctypes.Structure):
        _fields_ = [("size", w.DWORD), ("usage", w.DWORD), ("thread_id", w.DWORD),
                    ("pid", w.DWORD), ("base_priority", w.LONG), ("delta_priority", w.LONG),
                    ("flags", w.DWORD)]

    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    for _name, _result, _args in (
        ("CreateJobObjectW", w.HANDLE, [w.LPVOID, w.LPCWSTR]),
        ("OpenJobObjectW", w.HANDLE, [w.DWORD, w.BOOL, w.LPCWSTR]),
        ("SetInformationJobObject", w.BOOL, [w.HANDLE, w.INT, w.LPVOID, w.DWORD]),
        ("AssignProcessToJobObject", w.BOOL, [w.HANDLE, w.HANDLE]),
        ("TerminateJobObject", w.BOOL, [w.HANDLE, w.UINT]),
        ("OpenProcess", w.HANDLE, [w.DWORD, w.BOOL, w.DWORD]),
        ("GetExitCodeProcess", w.BOOL, [w.HANDLE, ctypes.POINTER(w.DWORD)]),
        ("CloseHandle", w.BOOL, [w.HANDLE]),
        ("CreateToolhelp32Snapshot", w.HANDLE, [w.DWORD, w.DWORD]),
        ("Thread32First", w.BOOL, [w.HANDLE, ctypes.POINTER(_ThreadEntry)]),
        ("Thread32Next", w.BOOL, [w.HANDLE, ctypes.POINTER(_ThreadEntry)]),
        ("OpenThread", w.HANDLE, [w.DWORD, w.BOOL, w.DWORD]),
        ("ResumeThread", w.DWORD, [w.HANDLE]),
    ):
        _fn = getattr(_kernel, _name)
        _fn.restype, _fn.argtypes = _result, _args

    def _resume_initial_thread(pid: int) -> None:
        snapshot = _kernel.CreateToolhelp32Snapshot(4, 0)  # TH32CS_SNAPTHREAD
        if snapshot == w.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            entry = _ThreadEntry(size=ctypes.sizeof(_ThreadEntry))
            more = _kernel.Thread32First(snapshot, ctypes.byref(entry))
            while more:
                if entry.pid == pid:
                    thread = _kernel.OpenThread(2, False, entry.thread_id)  # THREAD_SUSPEND_RESUME
                    if not thread:
                        raise ctypes.WinError(ctypes.get_last_error())
                    try:
                        if _kernel.ResumeThread(thread) == 0xFFFFFFFF:
                            raise ctypes.WinError(ctypes.get_last_error())
                    finally:
                        _kernel.CloseHandle(thread)
                    return
                more = _kernel.Thread32Next(snapshot, ctypes.byref(entry))
            raise ProcessLookupError(pid)
        finally:
            _kernel.CloseHandle(snapshot)


def _job_name(pid: int) -> str:
    return f"Local\\orch-agent-{pid}"


class Job:
    """Own a Windows job or the process groups created for a launch."""

    def __init__(self, kill_on_close: bool = True):
        self._kill_on_close = kill_on_close
        self._handle = None
        self._groups: set[int] = set()
        self._closed = False

    def add(self, pid: int) -> None:
        if self._closed:
            raise OSError("作业对象已关闭")
        if os.name != "nt":
            # spawn starts a new session. Avoid ever signalling our own process group.
            try:
                pgid = os.getpgid(pid)
            except ProcessLookupError:
                pgid = pid  # A short-lived group leader may already have exited.
            if pid <= 0 or pgid != pid:
                raise OSError(f"进程 {pid} 没有独立的进程组")
            self._groups.add(pid)
            return
        if self._handle is None:
            handle = _kernel.CreateJobObjectW(None, _job_name(pid))
            if not handle:
                raise ctypes.WinError(ctypes.get_last_error())
            self._handle = handle
            if self._kill_on_close:
                limits = _ExtendedLimits()
                limits.BasicLimitInformation.LimitFlags = 0x2000  # KILL_ON_JOB_CLOSE
                if not _kernel.SetInformationJobObject(handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
                    raise ctypes.WinError(ctypes.get_last_error())
        process = _kernel.OpenProcess(0x101, False, pid)  # SET_QUOTA | TERMINATE
        if not process:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            if not _kernel.AssignProcessToJobObject(self._handle, process):
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            _kernel.CloseHandle(process)

    def terminate(self, code: int = 1) -> None:
        if os.name == "nt":
            if self._handle and not _kernel.TerminateJobObject(self._handle, code):
                raise ctypes.WinError(ctypes.get_last_error())
        else:
            for pgid in self._groups:
                try:
                    os.killpg(pgid, signal.SIGKILL)
                except ProcessLookupError:
                    pass

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if os.name == "nt":
            if self._handle:
                _kernel.CloseHandle(self._handle)
                self._handle = None
        elif self._kill_on_close:
            self.terminate()
        self._groups.clear()


def terminate_job(pid: int) -> bool:
    """Stop a Windows agent job owned by another orch process."""
    if os.name != "nt":
        return False
    handle = _kernel.OpenJobObjectW(8, False, _job_name(pid))  # JOB_OBJECT_TERMINATE
    if not handle:
        return False
    try:
        return bool(_kernel.TerminateJobObject(handle, 1))
    finally:
        _kernel.CloseHandle(handle)


def windows_pid_alive(pid: int) -> bool:
    handle = _kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return ctypes.get_last_error() == 5  # ERROR_ACCESS_DENIED
    try:
        code = w.DWORD()
        return bool(_kernel.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259
    finally:
        _kernel.CloseHandle(handle)


def spawn_options(job: Job | None) -> dict:
    if os.name == "nt":
        # Keep the initial thread suspended until descendants will inherit the job.
        flags = subprocess.CREATE_NO_WINDOW | (_CREATE_SUSPENDED if job is not None else 0)
        return {"creationflags": flags}
    return {"start_new_session": True}


def project_argv(argv: list[str], cwd) -> list[str]:
    name = argv[0]
    path = Path(name)
    if not path.is_absolute() and ("/" in name or os.name == "nt" and "\\" in name):
        return [str(Path(cwd) / path), *argv[1:]]
    return argv


def attach_job(job: Job, pid: int) -> None:
    job.add(pid)
    if os.name == "nt":
        _resume_initial_thread(pid)


def spawn(argv, *, cwd, env=None, stdin=None, stdout=None, stderr=None,
          job: Job | None = None) -> subprocess.Popen:
    command, extra = resolve_launch(project_argv(argv, cwd))
    proc = subprocess.Popen(command, cwd=cwd, env=launch_env(extra, env), stdin=stdin,
                            stdout=stdout, stderr=stderr, shell=False, **spawn_options(job))
    if job is not None:
        try:
            attach_job(job, proc.pid)
        except BaseException:
            try:
                proc.kill()
                proc.wait()
            finally:
                for stream in (proc.stdin, proc.stdout, proc.stderr):
                    if stream is not None:
                        stream.close()
            raise
    return proc
