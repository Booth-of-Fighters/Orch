# 派活单：窗口按钮不再挡住顶栏

类型：复杂
档位：中（问题集中在顶栏布局和外壳的窗口按钮区，要在多个宽度和缩放下实测）

## 背景
用户反馈：Windows 右上角的最小化 / 最大化 / 关闭三个按钮有时会盖住顶栏右侧的功能按钮。规范见 `plans/2026-12-07-v072-spec.md` §2。

现状：`electron/main.js` 的 `layoutCSS` 用 `env(titlebar-area-x / -width)` 给 `.topbar` 留右边距（窗口是 `titleBarStyle: "hidden"` + `titleBarOverlay`）。顶栏内容在 `ui/css/base.css` 和 `ui/css/bays.css` 里，窄屏时不收缩，会溢出到右边距里。

## 要做什么
1. 先复现并找准原因：用开发版外壳（`cd electron; npm start`，或带 `--remote-debugging-port` 用 CDP 量）在这些情况下量 `.topbar` 里每个按钮的 `getBoundingClientRect()` 和窗口按钮区：窗口宽度 900 / 1100 / 1280 / 1440 / 1920，缩放 100% / 125% / 150%，最大化和还原来回切，切主题，切「省显存」。回执里列出哪些情况下会挡住、为什么。
2. 按 §2 修：
   - 主进程注入 `--wco-right` 兜底；
   - 顶栏按优先级收缩；
   - 不出现横向滚动；
   - 顶部 32px 内其他元素也不被盖住。
3. 测试：新增 `tests/test_v072_titlebar.py`，静态检查 `layoutCSS` 里有 `--wco-right` 兜底、顶栏收缩规则存在。
4. 截图存 `receipts/v072-t1-screenshots/`：900、1280、1920 三个宽度下的顶栏右半边（含窗口按钮），两个主题各一套。

## 接口（必须严格遵守）
- 不改运行时方法和 `window.orchHost` 的用法。
- 顶栏按钮的 id、文案、快捷键不改；收成图标时保留 aria-label 和 title。

## 设计规范
- 遵守 `D:/Agents/skills/` 里的 design-ui、design-typography；变量取自 `ui/css/tokens.css`。字重最大 500，不新增颜色值。

## 不要做
- 只改：`electron/main.js`、`electron/preload.js`（如确有必要）、`ui/css/base.css`、`ui/css/bays.css`、`ui/index.html`（只限顶栏 `<header class="topbar">` 内部）、测试文件。
- 不碰 `ui/js/harness.js`、`ui/css/harness.css`、`orch.py`、`harness/`（另一张单在改）。如果发现问题出在这些文件里，写进回执，不要改。

## 验收标准
- [ ] `PYTHONUTF8=1 python -m unittest discover -s tests` 除 `test_audio`、`test_demo` 外全部通过
- [ ] 所有 `ui/**/*.js`、`electron/*.js` 通过 `node --check`
- [ ] 回执里有第 1 步的测量表，修完后同样的情况全部不挡
- [ ] 截图齐全

## 相关文件
- `plans/2026-12-07-v072-spec.md` §2
- `electron/main.js`（`layoutCSS`、`overlay()`、`createWindow`）
