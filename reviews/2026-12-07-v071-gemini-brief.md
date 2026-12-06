# 验收说明：orch 0.7.1 界面（交互和文案）

请按 `plans/2026-12-07-v071-spec.md` 的 §2 和 §3 验收已经做好的界面，并对照 `D:/Agents/skills/design/review-checklist.md`。

材料：
- 截图：
  - `receipts/v071-u1-screenshots/`（10 张：布局四种状态 × 两个主题、窄窗、四栏）
  - `receipts/v071-u2-screenshots/`（5 张：权限开关、模型弹层、回复中换模型、设置页默认模型）
- 代码：`ui/js/harness.js`、`ui/css/harness.css`、`ui/index.html`、`ui/js/app.js`、`ui/js/board.js`、`ui/js/flow.js`、`ui/js/roles.js`
- 截图用的是模拟数据，里面的对话内容不用管。

输出格式：
- 结论：通过 / 暂不通过。
- 「必须改」逐条列出：每条写出文件、位置、现象，以及具体怎么改（文案要给出改成的原话）。
- 「建议改」逐条列出。
- 只提真问题，不要重复规范里已经定下的取舍。
