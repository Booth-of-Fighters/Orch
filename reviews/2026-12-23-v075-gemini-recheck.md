结论：通过

### 1. 7 条「必须改」复验

1. **已解决** — [index.html](file:///C:/Users/zhang/Desktop/agent-workflow/ui/index.html#L230) 已移除 `#conversation-new` 的 `btn-primary`，[pages.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/pages.css#L79) 改为浅底描边次级样式，截图 21/22/23 整屏仅「发送」一个实心主按钮。
2. **已解决** — [harness.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/harness.js#L1990-L1995) 在切入四栏前调用 [conversations.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/conversations.js#L51-L56) 的 `makeRoom(1040)` 自动关闭文件预览并在不足宽时临时收起侧栏，截图 23 已正常并排展示四栏。
3. **已解决** — [harness.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/harness.js#L1996-L1998) 在非桌面端隐藏「四栏」并显示 [index.html](file:///C:/Users/zhang/Desktop/agent-workflow/ui/index.html#L254-L258) 的只读引导卡片，截图 25 已居中展示说明及「查看总览」「查看事件」按钮。
4. **已解决** — [harness.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/harness.js#L130-L138) 已精简默认占位符，[harness.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/harness.css#L334-L338) 已将换行阈值放宽至 `width < 640px`，截图 22 三栏同开时输入框完整单行、无截断。
5. **已解决** — [index.html](file:///C:/Users/zhang/Desktop/agent-workflow/ui/index.html#L235-L242) 与 [conversations.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/conversations.js#L172) 已按要求改为「转到应用里继续」「查看应用里的会话」「复制副本继续」「新会话自动带入 orch 进展」及两行说明（注：截图 21–23 侧栏停在「项目」页，此条通过代码确认）。
6. **已解决** — [pages.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/pages.js#L68-L86) 已将减弱动效改为 `--ease-out`，新页入场收紧为 `280ms` + 最大 `80ms` 延迟（总长 ≤ 360ms），斜光改为 `340ms` + `--ease-move`。
7. **已解决** — [events.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/events.css#L8) 已为搜索占位符设置 `var(--muted)`，[board.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/board.css#L23)（`.focus.idle`、[L37](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/board.css#L37) `.empty`、[L114](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/board.css#L114) `.ev-time`）与 [base.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/base.css#L45)（`.sync`）均已改用 `var(--muted)`，截图 20/24/26 对比度清晰。

### 2. 新出现的明显问题

没有。
