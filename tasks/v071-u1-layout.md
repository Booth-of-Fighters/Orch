# 派活单：中下区域改成「左对话栏 | 右任务栏」，可开关，都关时全景协作流转

类型：复杂
档位：重（大规模界面改版，牵涉布局、流转图放大、事件流挪位和窄窗口，返工代价高）

## 背景
0.7 的中间区域从上到下依次是：协作流转 → 主 Harness 对话区 → 看板（任务泳道，可切四栏对话）加右侧事件流。用户要改成左右布局，两栏都能开关，都关时显示放大的协作流转。规范见 `plans/2026-12-07-v071-spec.md` §2 和 §4（只读这两节）。

## 要做什么
1. 按 §2.1–§2.8 实现布局、开关、分隔条、四栏模式挪进对话栏、事件流变成任务栏第三个标签、全景协作流转、窄窗口。
2. 按 §2.9 实现点立绘直达对话。
3. 四栏对话原来在 `harness.js` 里叫 board 模式（`showBoard`、`boardOpen`、`#harness-board-grid`），这次挪进 `#harness`。只调整它的挂载位置和开关，不改每一格内部的输入行和栏头（另一张单 u2 之后会改）。
4. 更新 `tests/test_v07_ui.py` 里过时的断言，并新增 `tests/test_v071_layout.py`，静态检查：
   - §2.1 的 id 都存在，`#harness-resize` 和 `#harness-flow-compact` 已删除；
   - Alt+1、Alt+2、Alt+H 都已绑定；
   - `data-view="events"` 存在；
   - `#split-resizer` 有 `role="separator"`，`aria-orientation="vertical"`。
5. 用 Chrome 或 Electron 截图，存到 `receipts/v071-u1-screenshots/`，共 10 张：
   - 1440×900 下 both / chat / tasks / none 四种状态 × 暮色、晨曦两个主题，共 8 张；
   - 820×800 窄窗 1 张；
   - 两栏并排时四栏对话 1 张。

## 接口（必须严格遵守）
- 不改运行时方法名和事件格式。
- 不改 `window.orchHost` 的用法。
- 新的 DOM id、类名、localStorage 键、文案以 §2 为准。

## 设计规范
- 遵守 `D:/Agents/skills/` 里的 design-ui、design-motion、design-copywriting、design-typography。变量取自 `ui/css/tokens.css`。
- 字重最大 500，不新增颜色值，玻璃材质沿用 `ui/css/motion.css` 里工作层的写法（响应 `data-vram="saver"`）。

## 不要做
- 只改：`ui/index.html`、`ui/js/app.js`、`ui/js/board.js`、`ui/js/flow.js`、`ui/js/bays.js`、`ui/js/harness.js`（只限四栏挂载、开关和指挥席联动）、`ui/css/board.css`、`ui/css/flow.css`、`ui/css/bays.css`、`ui/css/harness.css`（只限布局相关的规则）、`ui/css/motion.css`、测试文件。
- 不碰 `orch.py`、`harness/`、`electron/`、`roles.py`（另一张单在改后端）。
- 不做输入行里的权限开关和模型铭牌（那是 u2）。

## 验收标准
- [ ] `PYTHONUTF8=1 python -m unittest discover -s tests` 除 `test_audio`、`test_demo` 外全部通过
- [ ] 所有 `ui/**/*.js` 通过 `node --check`
- [ ] 10 张截图齐全；任何宽度都没有横向滚动条
- [ ] 回执列出改了哪些旧测试断言；和 §2 有出入的地方写明理由

## 相关文件
- `plans/2026-12-07-v071-spec.md` §2、§4
- `ui/index.html` 第 163–240 行（现在的 console 结构）
