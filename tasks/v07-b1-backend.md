# 派活单：后端改造——直接起进程、派活监督器、SSE、去 PowerShell、runtime 子命令

类型：复杂
档位：重（并发、进程生命周期、跨平台、改动面大，返工代价高）

## 背景
0.7 把桌面外壳换成 Electron，`orch.py` 变成常驻的「运行时」。用户要求后端底层不再经过 PowerShell，并效仿 Claude Code 的做法进一步省内存和占用：一个常驻进程、直接用参数数组起子进程、流式读输出、子进程挂作业对象。规范 `plans/2026-12-06-v07-spec.md` §1、§3（runtime 子命令部分）、§5 全部、§10 最后一条（设置迁移）。

## 要做什么
1. **新建 `procs.py`**（§5.2）：`resolve_command`、`UnresolvedShim`、`Job`、`spawn`。npm `.cmd` 垫片的解析看 `tests/test_v07_procs.py` 里的 `NPM_SHIM` 样例（找 `"%dp0%\...js"` 或 `"%~dp0\...js"` 形式的脚本路径；`.ps1` 垫片同理找 `"$basedir/...js"`）。作业对象用 `ctypes` 调 kernel32，非 Windows 用进程组。
2. **`orch.py` 改用 `procs`**：
   - 派活起 agent：`execute()` 里 `subprocess.Popen(cmd, ...)` 改成 `procs.spawn(...)`，放进作业对象；`kill_tree` 优先用作业对象结束，拿不到作业对象时才退回现在的 `taskkill`。
   - `doctor` / 版本探测 / 账号探测 / 安装器里起的子进程都走 `resolve_command`，`shell=False`。
   - 安装器（搜 `INSTALLERS`、`_run_installer`）去掉 PowerShell：`winget` 直接起；`npm install -g` 用 `resolve_command(["npm", ...])`；agy 的 `irm ... | iex` 保留为常量 `AGY_INSTALL_PS`，只在安装 agy 时用 PowerShell 起（§5.4 唯一例外），安装日志开头写一行「这一步由官方 PowerShell 脚本完成」。
   - 「在外部终端打开」（搜 `"cmd.exe", "/k"`）：`wt.exe` 优先，否则直接起可执行文件 + `CREATE_NEW_CONSOLE`。
3. **派活监督器**（§5.1）：新类 `RunSupervisor`，方法 `submit(ctx, run_id)`、`stop(run_id)`、`active_count()`、`shutdown(timeout=3.0)`。一条线程跑一个 asyncio 事件循环，用 `asyncio.create_subprocess_exec` 起 agent（argv 先过 `resolve_command`），`StreamReader` 逐行读 stdout/stderr 写日志和输出文件。**收尾逻辑（回执判定、额度判定、分道接力 `chain`、自动升档 `follow_escalation`）必须复用现有函数**，不要复制一份：把 `execute()` 里「起进程 + 读输出 + 等结束」那段抽成可替换的部分，同步路径（命令行 `--fg` 和老的 `_worker`）和监督器共用收尾。
4. **运行时发现**：`orch runtime` 启动时写 `app_dir()/runtime.json`（`{port, pid, token}`，token 用 `secrets.token_urlsafe(24)`；Windows 上用 `icacls` 去掉继承、只给当前用户读写，或者用 `os.open` + 0o600，失败要记日志）；退出时删掉。`orch dispatch --bg`：能读到 runtime.json 且 pid 活着时 `POST /api/runtime/dispatch {"run_id": ...}`（头 `X-Orch-Runtime-Token`），成功就不再 `spawn_bg`；失败或没有运行时就照旧 `spawn_bg`。HTTP 端验 token，不对回 403。
5. **SSE**（§5.3）：`GET /api/events`，`Content-Type: text/event-stream`，推 `{"type": "runs"|"projects"|"install"|"quota", "rev": n}`；心跳 15 秒一次注释行。变化来源：一条 2 秒扫描一次 `.orch/runs/*.json` mtime 的线程（只 stat），安装队列状态变化、项目切换时主动推。`/api/runs` 加按 mtime 的解析缓存。
6. **`/ui/` 路由**：`/` 在 `ui/index.html` 存在时返回它，否则返回 `dashboard.html`；`/ui/<路径>` 只允许 `ui/` 下 `.html .css .js .woff2 .png .svg`，防目录穿越（`..`、绝对路径、反斜杠一律 404）。用 `resource_path("ui")` 定位。
7. **`orch runtime` 子命令**（§3）：把 `main()` 里建 argparse 的部分抽成 `build_parser()`（`main()` 调它）；新增子命令 `runtime`：起 HTTP 服务（端口照现在 `dashboard` 的选法）+ `RunSupervisor` + `harness.pool.SessionPool`（`harness` 包由另一张单在写；导入失败时 harness.* 方法回 `error.code="unavailable"`，不影响其余功能）；用 `runtime_bridge.Bridge`（另一张单在写，接口见 §3）在 stdin/stdout 上服务；先发 `ready` 事件。方法表里 `app.quit_check` 返回 `{runs: supervisor.active_count(), sessions: <活会话数>}`；`app.close_choice` 写进设置。harness.* 方法按 §3 转给 SessionPool。stdout 只走协议，`print` 一律改到 stderr。
8. **设置迁移**（§10）：`launch_claude` 选项改为 `("harness", "external", "manual")`，默认 `"harness"`；读到旧值 `embedded` / `chat` 时当成 `harness`。
9. 让 `tests/test_v07_procs.py`、`tests/test_v07_backend.py` 全部通过；`tests/test_v07_shell.py` 里的 `TestHttpHasNoChatWrites` 保持通过。

## 接口（必须严格遵守）
规范 §3（方法名、参数名、错误码）、§5.2（`procs` 的签名）、§5.3（SSE 事件格式）原样实现。新增：
```
class RunSupervisor:
    def submit(self, ctx, run_id: str) -> None
    def stop(self, run_id: str) -> bool
    def active_count(self) -> int
    def shutdown(self, timeout: float = 3.0) -> None
POST /api/runtime/dispatch  头 X-Orch-Runtime-Token  体 {"run_id": "..."}  -> {"ok": true} | 403
GET  /api/events            text/event-stream
```

## 设计规范
- 纯后端，不涉及界面。

## 不要做
- 不碰 `electron/`、`runtime_bridge.py`、`harness/`、`roles.py`、`ui/`、`dashboard.html`、`desktop.py`（这些由别的单负责；`desktop.py` 后面整个删）。
- 不改派活单格式、回执格式、分道规则、额度判定和自动升档的行为。现有测试必须保持通过（除了因为设置迁移而必须改的 `launch_claude` 断言，改了要在回执里列出）。
- 不在 HTTP 上加任何能发消息、回答确认、改权限的接口。
- 不引入第三方库。

## 验收标准
- [ ] `python -m unittest discover -s tests -p "test_v07_procs.py"`、`-p "test_v07_backend.py"` 全部通过
- [ ] `python -m unittest discover -s tests` 除 `test_audio`、`test_demo` 和其他 `test_v07_*` 外全部通过
- [ ] 回执 notes 写：派活由监督器跑时，一张单比原来少起几个进程（实测 `orch dispatch` 一张 demo 单前后的进程数）；哪些旧测试断言改了

## 相关文件
- `orch.py`：`def execute`、`def spawn_bg`、`def kill_tree`、`INSTALLERS`、`_run_installer`、`def main`、`class Handler`（HTTP 路由）
- `plans/2026-12-06-v07-spec.md` §3 §5 §10
