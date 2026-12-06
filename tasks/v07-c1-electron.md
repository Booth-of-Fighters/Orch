# 派活单：Electron 外壳 + 运行时控制协议

类型：复杂
档位：重（新建桌面外壳，进程生命周期、安全边界、桌面功能对齐，返工代价高）

## 背景
0.7 用 Electron 替换 pywebview / WebView2，照 DeepSeek Harness 的结构：外壳加载本地运行时（`orch runtime`）起的页面，两者经 stdio 通信。规范 `plans/2026-12-06-v07-spec.md` §1、§3、§4、§5.5。

## 要做什么
1. **`runtime_bridge.py`**（§3「运行时侧实现」）：`Bridge(write_line, methods)`、`handle_line`、`emit`、`serve`。线程安全写行。参数用 `fn(**params)` 调用，`TypeError` 参数不匹配 → `bad_params`；未知方法 → `unknown_method`；其他异常 → `failed`（message 用异常的 `str`）；坏 JSON 忽略并记 stderr。让 `tests/test_v07_shell.py` 的 `TestBridge` 通过。
2. **`electron/`**：
   - `package.json`：`"main": "main.js"`，devDependencies 里有 `electron`（用当前稳定大版本）和 `electron-builder`；scripts：`start`（开发：`electron .`，用 `ORCH_RUNTIME` 环境变量指定运行时命令，默认 `python ../orch.py runtime`）。
   - `runtime.js`：起运行时子进程（打包后是 `resources/runtime/orch-runtime.exe runtime`，开发时见上），**用参数数组直接起，不经 shell / PowerShell**；按行解析 stdout 的协议，`call(method, params) -> Promise`（id 自增、30 秒超时）、事件分发；等 `ready` 事件拿到端口；运行时意外退出时自动重启一次，再失败就在窗口里显示错误页；退出时关 stdin，3 秒后还没退就 kill。
   - `main.js`：
     - 单实例（`requestSingleInstanceLock`，第二个实例把第一个窗口拉到前台）。
     - 窗口：`frame` 无边框、`titleBarStyle: "hidden"`、`titleBarOverlay`（高 40，颜色跟主题，页面可经 preload 通知主题切换）、Windows 11 上 `backgroundMaterial: "acrylic"`（设置里「省显存」开着时不用）、记住位置和大小（存运行时 state 或 `app.getPath("userData")`）。
     - `webPreferences`：`contextIsolation: true`、`sandbox: true`、`nodeIntegration: false`、`spellcheck: false`、`backgroundThrottling: true`、`preload: preload.cjs`。
     - §5.5 的 `app.commandLine.appendSwitch("disable-features", ...)`。
     - 只允许导航到 `http://127.0.0.1:<端口>/`；新窗口请求一律拒绝，http(s) 链接交给 `shell.openExternal`。
     - 关窗：照现在桌面版的逻辑（设置 `close_behavior`：ask / tray / quit）。ask 时调用页面 `window.orchDesk.askClose()`；页面经 `orchHost.call("app.close_choice", ...)` 回答。退出前 `app.quit_check`，有进行中的派活或会话时调页面 `orchDesk.askQuit(runs, sessions)`；页面 4 秒没回应就用原生对话框。
     - 最小化 / 隐藏到托盘时 `executeJavaScript("window.orchDesk && orchDesk.windowHidden(true)")`，回来时 `false`。
     - 置顶、复制、打开文件夹、选文件夹、打开文件、系统通知（任务完成 / 失败 / 等你确认）。
     - `--smoke`：起运行时、加载页面、`did-finish-load` 后退出码 0；10 秒超时退出码 1。
   - `preload.cjs`：`contextBridge.exposeInMainWorld("orchHost", {...})`，成员见 §4。`call` 只放行 `harness.` 和 `app.` 开头的方法（白名单在 preload 和 main 两边都校验）。用 `ipcRenderer.invoke` / `on`，不用 `sendSync`。
   - `tray.js`：托盘图标（复用 `assets/` 里现有的托盘图标，四态：待命 / 工作中 / 等你确认 / 出错），菜单：打开 orch、置顶、退出；悬停提示显示进行中的任务数。
   - `openTerminal(project, agent)`：Windows 上 `wt.exe -d <项目目录> <agent 可执行文件>`，没有 wt 就直接起可执行文件并开新控制台；不经 cmd / PowerShell。
3. 让 `tests/test_v07_shell.py` 的 `TestElectronFiles`、`TestBridge` 全部通过。
4. 本机能跑起来：`cd electron && npm install && npm start`（`orch runtime` 子命令由另一张单在写；它还没好时，你可以写一个 `electron/dev-runtime-stub.py` 冒充运行时：发 `ready`、起一个返回现有 `dashboard.html` 的 HTTP 服务、回答 `app.quit_check`，用来自测外壳。这个文件在回执里说明，打包时不带）。

## 接口（必须严格遵守）
规范 §3（协议格式、方法名、ready 事件）、§4（`window.orchHost` 成员和行为）。页面已有的 `window.orchDesk.askClose / askQuit / windowHidden` 不改。

## 设计规范
- `design-ui`（窗口外壳：标题栏融合后，顶栏右侧给系统三键留出 `titleBarOverlay` 的宽度）。
- 外观不变：页面本身不改。

## 不要做
- 不碰 `orch.py`、`procs.py`、`harness/`、`roles.py`、`ui/`、`dashboard.html`（别的单在改）。
- 不做自动更新。
- 不在任何地方用 PowerShell 或 `shell: true`。
- `node_modules/` 不提交（确认 `.gitignore` 里有 `electron/node_modules/`、`electron/dist/`）。

## 验收标准
- [ ] `python -m unittest discover -s tests -p "test_v07_shell.py"` 中 `TestElectronFiles`、`TestBridge` 全部通过
- [ ] `cd electron && npm install && npx electron . --smoke` 用 stub 运行时退出码 0（回执里贴命令和结果）
- [ ] 回执 notes 写空闲时外壳进程数和内存（任务管理器或 `tasklist`），以及和 desktop.py 功能逐条对照（托盘、单实例、关窗确认、置顶、通知、窗口位置、开机自启：做了 / 没做 + 理由）

## 相关文件
- `desktop.py`（现有桌面功能的参考，只读）
- `plans/2026-12-06-v07-spec.md` §1 §3 §4 §5.5
