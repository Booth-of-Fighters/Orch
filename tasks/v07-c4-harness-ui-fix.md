# 派活单：Harness 界面返工——按 Gemini 验收意见改交互、文案和材质

类型：复杂
档位：中（改动面广但都在界面层，接口不变）

## 背景
C3 交付的 Harness 界面在副指挥验收里没通过。意见全文在 `reviews/2026-12-06-v07-harness-gemini.md`，总指挥已核对，结论成立。这张单把它改到能通过。

## 要做什么
1. 「一、必须改」M1–M11 全部照改。几条补充说明：
   - M1：回应中的「停止」改调运行时已有的 `harness.interrupt`（`_HARNESS_METHODS` 里已经有，参数和 `harness.stop` 一样是 `{project, agent}`）。被打断的那轮会收到 `result` 事件，`subtype` 为 `"interrupted"`，界面已经会显示「已打断」，保留这个行为。「结束会话」（调 `harness.stop`）放到栏头工具区，描边小按钮，不用红色。
   - M2：开「对话栏」时收起上方主 Harness 区，四栏用 `@container` 按看板实际宽度决定 4 栏还是 2×2；全屏实心主按钮最多 1 个。
   - M6：全部 `font-weight` 不超过 500（含 JS 里拼的 inline 样式）。
   - M7：工作层材质照 `ui/css/motion.css` 里现成的工作层写法，并响应 `data-vram="saver"`。
2. 「二、建议改」S1–S9 也做；哪条你判断不该做，在回执 notes 里写理由。
3. 「三、可以不改」不做。
4. 改完用 Chrome 重新截那 10 张图（同样的尺寸和文件名，覆盖 `receipts/v07-c3-harness-screenshots/`），再加两张：对话栏模式下有一栏处于「回应中」的 1440×900，两个主题各一张。

## 接口（必须严格遵守）
- 不改运行时方法名和事件格式（规范 `plans/2026-12-06-v07-spec.md` §3 §6.2）。
- 不改 `window.orchHost` 的用法（规范 §4）。

## 设计规范
- 遵守 `D:/Agents/skills/` 里的：design-ui、design-copywriting、design-motion、design-typography；变量取自 `ui/css/tokens.css`。
- 外观和 0.6 保持一致：字重最大 500，圆角、颜色都用现有变量，不新增颜色。

## 不要做
- 只改 `ui/js/harness.js`、`ui/css/harness.css`、`ui/js/roles.js`、`ui/css/roles.css`、`ui/index.html`、`ui/js/app.js`、`ui/js/board.js`、`ui/css/dialogs.css`、`ui/css/motion.css`。
- 不碰 `orch.py`、`harness/`、`electron/`、`roles.py`、`procs.py`。
- 不改 §9 规范文案表里已经定下的词，除非意见里明确要求改。

## 验收标准
- [ ] `python -m unittest discover -s tests`（`PYTHONUTF8=1`）除 `test_audio`、`test_demo` 外全部通过
- [ ] 所有 `ui/**/*.js` 过 `node --check`
- [ ] 回执里对 M1–M11、S1–S9 逐条写「已改 / 未改 + 理由」
- [ ] 新截图齐全

## 相关文件
- `reviews/2026-12-06-v07-harness-gemini.md`（意见全文，按里面的行号定位）
- `plans/2026-12-06-v07-spec.md` §7 §9
