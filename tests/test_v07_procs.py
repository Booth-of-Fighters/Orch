"""0.7 后端：直接起子进程、不经 PowerShell / cmd（规范 §5.2 §5.4）。"""
from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

NPM_SHIM = r"""@ECHO off
GOTO start
:find_dp0
SET dp0=%~dp0
EXIT /b
:start
SETLOCAL
CALL :find_dp0

IF EXIST "%dp0%\node.exe" (
  SET "_prog=%dp0%\node.exe"
) ELSE (
  SET "_prog=node"
  SET PATHEXT=%PATHEXT:;.JS;=;%
)

endLocal & goto #_undefined_# 2>NUL || title %COMSPEC% & "%_prog%"  "%dp0%\node_modules\@demo\tool\bin\tool.js" %*
"""


class TestResolveCommand(unittest.TestCase):
    def setUp(self):
        import procs
        self.procs = procs
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_exe_kept_with_full_path(self):
        exe = self.tmp / "tool.exe"
        exe.write_bytes(b"MZ")
        with mock.patch.object(self.procs.shutil, "which", return_value=str(exe)):
            self.assertEqual(self.procs.resolve_command(["tool", "-v"]), [str(exe), "-v"])

    def test_npm_cmd_shim_becomes_node_plus_script(self):
        shim = self.tmp / "tool.cmd"
        shim.write_text(NPM_SHIM, encoding="utf-8")
        script = self.tmp / "node_modules" / "@demo" / "tool" / "bin" / "tool.js"
        script.parent.mkdir(parents=True)
        script.write_text("// js", encoding="utf-8")
        node = self.tmp / "node.exe"
        node.write_bytes(b"MZ")
        with mock.patch.object(self.procs.shutil, "which", return_value=str(shim)):
            argv = self.procs.resolve_command(["tool", "exec", "--json"])
        self.assertEqual(Path(argv[0]).name.lower(), "node.exe")
        self.assertEqual(Path(argv[1]).resolve(), script.resolve())
        self.assertEqual(argv[2:], ["exec", "--json"])
        joined = " ".join(argv).lower()
        self.assertNotIn("cmd.exe", joined)
        self.assertNotIn("powershell", joined)

    def test_unresolvable_shim_raises(self):
        shim = self.tmp / "weird.cmd"
        shim.write_text("@echo off\r\necho hi\r\n", encoding="utf-8")
        with mock.patch.object(self.procs.shutil, "which", return_value=str(shim)):
            with self.assertRaises(self.procs.UnresolvedShim):
                self.procs.resolve_command(["weird"])

    def test_bundled_npm_cmd_uses_cli_entry(self):
        shim = self.tmp / "npm.cmd"
        shim.write_text(r'''SET "NPM_PREFIX_JS=%~dp0\node_modules\npm\bin\npm-prefix.js"
SET "NPM_CLI_JS=%~dp0\node_modules\npm\bin\npm-cli.js"
"%NODE_EXE%" "%NPM_CLI_JS%" %*
''', encoding="utf-8")
        script = self.tmp / "node_modules" / "npm" / "bin" / "npm-cli.js"
        script.parent.mkdir(parents=True)
        script.touch()
        node = self.tmp / "node.exe"
        node.touch()
        with mock.patch.object(self.procs.shutil, "which", return_value=str(shim)):
            self.assertEqual(self.procs.resolve_command(["npm", "install", "-g"]),
                             [str(node), str(script.resolve()), "install", "-g"])

    def test_npm_ps1_uses_basedir(self):
        shim = self.tmp / "tool.ps1"
        shim.write_text('& "$basedir/node.exe" "$basedir/tool.js" $args', encoding="utf-8")
        script = self.tmp / "tool.js"
        script.touch()
        node = self.tmp / "node.exe"
        node.touch()
        with mock.patch.object(self.procs.shutil, "which", return_value=str(shim)):
            self.assertEqual(self.procs.resolve_command(["tool", "--version"]),
                             [str(node), str(script.resolve()), "--version"])

    def test_job_api_exists(self):
        job = self.procs.Job(kill_on_close=True)
        for name in ("add", "terminate", "close"):
            self.assertTrue(callable(getattr(job, name)))
        job.close()

    @unittest.skipUnless(os.name == "nt", "作业对象只在 Windows 上")
    def test_job_terminate_kills_tree(self):
        import subprocess
        job = self.procs.Job(kill_on_close=True)
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        job.add(child.pid)
        job.terminate()
        self.assertIsNotNone(child.wait(10))
        job.close()


class TestNoPowerShell(unittest.TestCase):
    def test_orch_py_has_no_powershell_except_agy_installer(self):
        src = (ROOT / "orch.py").read_text(encoding="utf-8")
        lines = [ln for ln in src.splitlines()
                 if re.search(r"powershell|pwsh", ln, re.I) and "AGY_INSTALL_PS" not in ln
                 and not ln.lstrip().startswith("#")]
        self.assertEqual(lines, [], "orch.py 里除 AGY_INSTALL_PS 外不应再出现 PowerShell")

    def test_no_shell_true(self):
        for name in ("orch.py", "procs.py"):
            src = (ROOT / name).read_text(encoding="utf-8")
            self.assertNotRegex(src, r"shell\s*=\s*True", name)

    def test_no_cmd_k_terminal(self):
        src = (ROOT / "orch.py").read_text(encoding="utf-8")
        self.assertNotIn('"cmd.exe", "/k"', src)

    def test_agy_installer_constant(self):
        import orch
        self.assertTrue(hasattr(orch, "AGY_INSTALL_PS"))


if __name__ == "__main__":
    unittest.main()
