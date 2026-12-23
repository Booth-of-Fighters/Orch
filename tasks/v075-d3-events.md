# 派活单：0.7.5 事件页列表

类型：简单
档位：标准

## 背景
事件流从任务栏的一个页签变成单独一页：上面筛选，左边按天分组的时间线，右边是任务预览（预览由总指挥做，不在这张单里）。

## 要做什么
- 只新建 `ui/js/events.js` 和 `ui/css/events.css`，照 `plans/2026-12-23-v075-spec.md` 的 §7.3 实现，接口、文案、数值以那一节为准。
- 测试已经写好，先读测试再写代码。
- `renderEvents(previous)`：现在在 `ui/js/board.js` 第 357~419 行，把 renderEvents、paintEventList 连同 eventListMarkup 的做法搬到 events.js 改写（board.js 里的旧版由总指挥删）。每条事件的 HTML 结构、`.ev` 类名、图标和文案保持不变；点一条调用 `openRun(runId)`，被选中的（全局变量 `sel === runId`）加 `sel` 类和 `aria-current="true"`。
- 每天一组：`<section class="ev-day"><h3>今天</h3>…</section>`，标题 sticky。一次最多渲染 200 条，底部给「再显示 200 条」按钮。
- 内容没变就不重建 DOM；重建时保留滚动位置和键盘焦点（现有 paintEventList 已这么做，注意现在多了一层 section）。
- 未读：previous 是上次轮询的 Map(runId → status)，没有时清掉未读。状态变了且已结束，而事件页没打开（`!pageActive("events")`）时，failed/lost 记 "bad"，其他记 "end"（bad 优先）；每次渲染后调用 `setPageBadge("events", 未读)`。事件页打开时清空未读。页面没打开时只算未读，不渲染列表。
- 筛选控件变了就重新渲染并存 `lsSet("orch.events", JSON)`，启动时恢复；`#events-agent` 的选项从 `state.agents` 的 key 生成（加「全部成员」），内容没变不重建。`#events-count` 写「12 条」，有筛选时写「12 / 80 条」。
- 空状态两种：没有任何任务时沿用现有的「还没有任务记录…复制命令」；筛选后为空写「没有符合条件的事件」+「清除筛选」按钮。
- 可用的全局函数（app.js / board.js / pages.js 提供）：`$ esc parseTime hms kindOf agentColor openRun bindActivate copyText lsGet lsSet WF_LABEL STATUS_PLAIN pad2 pageActive setPageBadge`。文件顶层只能定义函数、变量和绑定事件，不能在加载时就用 `pageActive`。
- css 只写 `.events-bar`（筛选条，flex 可换行，控件高 32px）、`.ev-day`、`.ev.sel` 和列表滚动容器 `#events`。颜色、间距只用 `ui/css/tokens.css` 里的变量；选中态用 `--accent-weak` 底色。时间列等宽数字。

## 设计规范
- 视觉遵守 `D:/Agents/skills/design-ui/SKILL.md`；这是高频列表，不加进出场动画

## 不要做
- 不改其他任何文件（测试、index.html、orch.py、别的 js/css 都不动）。别的单正在并行改它们。
- 不加依赖，只用标准库 / 浏览器原生 API。不提交 git。
- 不用 innerHTML 拼没经过 `esc()` 的数据。

## 验收标准
- [ ] `python -m unittest tests.test_v075_events -v` 全部通过（在 tests 目录的上一级，即项目根目录运行，命令写成 `python -m unittest discover -s tests -p test_v075_events.py`）
- [ ] 代码风格和旁边的文件一致：紧凑、少注释、注释只写为什么

## 相关文件
- `ui/js/board.js` 357~419 行（旧实现）
- `ui/css/board.css` 里 `.ev` 开头的几行（样式已有，不用重写）
- `tests/test_v075_events.py`
