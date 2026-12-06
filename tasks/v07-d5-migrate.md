# 派活单：迁移收尾——页面改用 orchHost，删掉 pywebview / 终端 / 旧指挥席

类型：简单
档位：中（机械替换为主，但要删得干净、测试同步）

## 背景
Electron 外壳、Harness 驱动和 Harness 界面都已完成。这张单把旧的桌面桥接和内置终端清掉。规范 `plans/2026-12-06-v07-spec.md` §1（删掉的东西）、§4（`window.orchHost`）。

## 要做什么
1. `ui/js/*`：所有 `window.pywebview` / `pywebviewready` / `commanderApi(...)` 的用法换成 `window.orchHost`（§4）：选文件夹 → `pickFolder`，打开文件 / 文件夹 → `openFile` / `reveal`，置顶 → `setPinned`，复制 → `copyText`，关窗选择 → `call("app.close_choice", ...)`。桌面版判断改成 `typeof window.orchHost === "object"`。
2. 删除指挥席抽屉里的内置终端（xterm）和旧聊天代码（`commander.js` 里 `console_*`、`chat_*` 相关部分，`chat` 对象和 `chatPoll` 等），以及对应 CSS。Harness 已经接管（入口在 `commander.js` 里已改成聚焦 Harness 区，保留那部分）。
3. 删除文件：`desktop.py`、`console.py`、`chat.py`、`dashboard.html`、`assets/vendor/xterm/`；删除只测这些文件的测试（`test_chat.py`、`test_chat_ui.py`、`test_console*.py`、`test_desktop_*.py`、`test_closing.py`、`test_pin.py`、`test_vram.py` 里只针对 desktop.py 的部分——**逐个看**：测的是页面行为或 orch.py 的，改成新接口后保留；只测 desktop.py / console.py / chat.py 内部的，删）。
4. `orch.py`：删掉 `_XTERM_ASSETS`、`/api/console/*`、`/api/commander/*` 等只服务旧外壳的路由和代码；`_SETTING_DEFAULTS` 里只给旧外壳用的项（`console_width`、`console_resume` 等）如果新界面不再用就删掉，读到旧 state.json 里的这些键时忽略不报错。
5. `.github/workflows/build-windows.yml` 的测试列表同步删掉被删的测试模块。
6. 回执里列出删了哪些文件、哪些测试，每个被删测试一句理由。

## 不要做
- 不改 Harness 的逻辑（`harness/`、`ui/js/harness.js`）、`electron/`、`roles.py`、`procs.py`。
- 不改视觉。

## 验收标准
- [ ] `python -m unittest discover -s tests` 除 `test_audio`、`test_demo` 外全部通过
- [ ] `tests/test_v07_ui.py` 的 `TestHostBridge` 通过；`grep -ri pywebview ui/ orch.py` 没有结果

## 相关文件
- `ui/js/commander.js`、`ui/js/app.js`、`ui/js/dialogs.js`、`ui/js/settings.js`
- `plans/2026-12-06-v07-spec.md` §1 §4
