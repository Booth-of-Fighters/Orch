# 派活单：Harness 界面——中间对话区、对话栏切换、确认卡三档、完全权限开关

类型：复杂
档位：重（大块新界面、状态机、动效、要和现有视觉完全融合）

## 背景
0.7 的核心界面。规范 `plans/2026-12-06-v07-spec.md` §4（`window.orchHost`）、§6.2（事件）、§6.3（权限）、§7.2~§7.4（布局和交互）、§9（文案，原样用）。页面已经拆成 `ui/`（`ui/index.html` + `ui/css/*` + `ui/js/*`）。

## 要做什么
1. 新建 `ui/js/harness.js`、`ui/css/harness.css`，在 `ui/index.html` 里按顺序引入（放在 `commander.js` 之后）。
2. 中间 Harness 区（§7.2）：布局、对话对象胶囊、`@` 点名、消息渲染（流式、只读工具折叠、diff、命令输出折叠）、确认卡（三按钮「拒绝 / 允许一次 / 允许这次对话」，从左到右；焦点落在卡片本身，不默认聚焦任何「允许」按钮；拒绝可填理由）、提问卡、排队 / 打断 / 停止、「生成派活单」、栏头（状态点、回合模式标签、权限开关）。
3. 权限开关：「逐条确认 / 完全权限」，默认逐条确认；切到完全权限先弹确认框（§9 文案，用现有的 `dialog.shatter-dialog` 弹窗样式），确认后 `orchHost.call("harness.set_permission", ...)`；完全权限时开关琥珀色、常显「完全权限」。
4. 对话栏切换（§7.3）：按钮放在「按成员 / 按任务」右边；`Alt+H`；四栏 / 2×2 / 单栏断点；双击栏头或 `⤢` 放大；过渡 180ms，减弱动效时 ≤150ms 纯淡变。切换前后四个 `.char-bay` 位置尺寸不变。
5. 立绘联动（§7.4）：用现有驾驶舱状态类；有待确认时对应驾驶舱琥珀边。
6. 数据：全部经 `window.orchHost.call / onEvent`（§4）；页面重连或切项目时用 `harness.events` 补齐。浏览器打开（没有 `orchHost`）时只显示只读状态和「对话只能在桌面版里进行，这里只显示状态」。
7. 把现在右侧的「指挥席」抽屉入口改成聚焦到 Harness 区的总指挥（`commander.js` 里打开抽屉的地方改调 Harness；抽屉本身的终端 / 聊天代码由迁移单删除，你不用删）。
8. 模型输出一律用 `textContent` / DOM 节点拼，不用 `innerHTML` 解析（照 0.6 `chatMarkdown` 的做法，可以复用它）。
9. 让 `tests/test_v07_ui.py` 的 `TestHarnessUi` 全部通过。

## 设计规范
- 先读 `D:/Agents/skills/design/SKILL.md`，再按它路由读 `design-ui`、`design-motion`、`design-copywriting`。
- 外观和现有界面一致：颜色、圆角、玻璃层级、字体全部用现有 CSS 变量（`ui/css/tokens.css`），双主题都要好看；不加新立绘。

## 不要做
- 只新增 `ui/js/harness.js`、`ui/css/harness.css`，并在 `ui/index.html`、`ui/js/board.js`（加按钮和切换钩子）、`ui/js/commander.js`（入口改道）、`ui/js/bays.js`（联动）里做必要的最小改动。
- 不碰 `orch.py`、`harness/`、`electron/`、`roles.py`。
- 不改 §9 的文案。

## 验收标准
- [ ] `python -m unittest discover -s tests -p "test_v07_ui.py"` 中 `TestHarnessUi` 全部通过；其余界面测试不退步
- [ ] 回执附两套主题 × 1440×900 的截图路径（Harness 区、对话栏四栏、确认卡、完全权限确认框），可以用 `python orch.py dashboard --port 8799 --no-open` + 浏览器、在控制台里用假的 `window.orchHost` 喂事件来截
- [ ] 回执写对话栏切换前后四个 `.char-bay` 的 `getBoundingClientRect` 实测差值

## 相关文件
- `ui/`（已拆分）
- `plans/2026-12-06-v07-spec.md` §4 §6.2 §6.3 §7 §9
