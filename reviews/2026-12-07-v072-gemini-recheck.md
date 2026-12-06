已对照 `30758ce`、`897ddc0` 的代码改动、回执 [v072-a2-ui-fix.json](file:///C:/Users/zhang/Desktop/agent-workflow/receipts/v072-a2-ui-fix.json) 及 [receipts/v072-a1-screenshots/](file:///C:/Users/zhang/Desktop/agent-workflow/receipts/v072-a1-screenshots) 中的 7 张截图逐条复验：

### 一、必须改

1. **四栏模式下附件 `×` 删除按钮被 `padding-inline` 挤偏**：**已解决**
   - [harness.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/harness.css#L410-L412) 已在四栏紧凑规则中排除 `.harness-attach` 和 `.harness-attachment-remove`。实查新增截图 [twilight-four-columns-1440x900.png](file:///C:/Users/zhang/Desktop/agent-workflow/receipts/v072-a1-screenshots/twilight-four-columns-1440x900.png)，四栏下图片与文件附件的 `×` 图标均居中无偏移，回形针按钮尺寸正常。
2. **已发送气泡里的图片缩略图写死 `160×112`，产生大片空白且会拉伸小图**：**已解决**
   - [harness.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/harness.css#L369-L370) 已改为 `width:auto; height:auto; max-width:160px; max-height:120px`，并同步更新了 [test_v072_attachments.py](file:///C:/Users/zhang/Desktop/agent-workflow/tests/test_v072_attachments.py#L269-L273)。按原比例缩放且不拉伸小图；固定 `160px` 上限避免了百分比 `max-width` 在 flex 收缩项里把外框撑宽的问题，在 375px 单栏与 ≥1040px 四栏下均不会溢出气泡。
   - 附注：[lumen-sent.png](file:///C:/Users/zhang/Desktop/agent-workflow/receipts/v072-a1-screenshots/lumen-sent.png) 与 [twilight-sent.png](file:///C:/Users/zhang/Desktop/agent-workflow/receipts/v072-a1-screenshots/twilight-sent.png) 拍摄于总指挥补改 `max-width:160px` 之前，图上仍残留当时外框右侧留白的中间状态；当前代码本身已修正到位。
3. **拖入提示层切穿顶部标题和底部输入行，且暗色下底字透出遮挡文案**：**已解决**
   - [harness.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/harness.css#L371-L384) 已改为 `inset:0; border-radius:inherit; background:var(--panel)`。实查 [lumen-drop.png](file:///C:/Users/zhang/Desktop/agent-workflow/receipts/v072-a1-screenshots/lumen-drop.png) 与 [twilight-drop.png](file:///C:/Users/zhang/Desktop/agent-workflow/receipts/v072-a1-screenshots/twilight-drop.png)，虚线框贴合对话栏圆角边缘、不再横切标题和输入区，不透明底色完全盖住底字，「松开即可添加」清晰可读。

### 二、建议改

1. **附件 `×` 按钮缺少 `title` 且卡片内嵌描边过重**：**已解决**
   - [harness.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/harness.js#L440-L441) 已补齐 `remove.title = "移除 " + attachment.name` 并复用给 `aria-label`；[harness.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/harness.css#L314) 常态改为 `border-color:transparent`，保留 hover 底色、按下透明度和焦点环。实查 [lumen-attachments.png](file:///C:/Users/zhang/Desktop/agent-workflow/receipts/v072-a1-screenshots/lumen-attachments.png) 与 [twilight-attachments.png](file:///C:/Users/zhang/Desktop/agent-workflow/receipts/v072-a1-screenshots/twilight-attachments.png)，卡片内已无多余内框。
2. **已发送图片链接缺少 hover 态与「查看原图」提示**：**已解决**
   - [harness.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/harness.js#L418) 已加 `link.title = attachment.name + " · 点击在新窗口查看原图"`；[harness.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/harness.css#L367-L368) 补齐了 hover 边框提亮（`--line-interactive`）和 `:active { opacity:.75 }`，默认 / hover / 按下 / 焦点四态完整。
3. **附件草稿条左侧比下方 `📎` 按钮缩进 4px**：**已解决**
   - [harness.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/harness.css#L333-L338) 通过 `margin:calc(-1 * var(--space-1))` 抵消了 `padding:var(--space-1)`。实查双主题与四栏三张截图，首张附件卡片左边缘已与下方回形针按钮严格对齐，同时保留了焦点环防裁切留白。
4. **窄栏回应中输入框在 460–510px 区间偏挤**：**已解决**
   - [harness.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/harness.css#L298) 容器查询折行阈值已从 `460px` 放宽至 `500px`。
5. **设置页版本不一致提示在窄宽下挤压底部按钮 & 空版本号尾随空格**：**已解决**
   - [cosmos.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/cosmos.css#L34-L38) 给 `.settings-actions` 加了 `flex-wrap:wrap; align-items:center`，按钮加了 `flex:none; white-space:nowrap`，`.settings-version` 加了 `overflow-wrap:anywhere` 与 `:empty { display:none }`；[dialogs.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/dialogs.js#L42-L44) 在 `core` 与 `shell` 同时为空时输出空串，不再渲染 `"Orch "`。
6. **顶栏两行态、`#more-menu` 定位、`cosmos.css` 残留网格样式、模型弹层极矮窗口裁切**：**已解决**
   - 两行态内边距：[bays.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/bays.css#L253-L254) 在 `@container topbar (max-width:552px)` 补了 `padding-block:var(--space-1)`。
   - `#more-menu` 定位：[app.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/app.js#L996-L1017) 经 `placeMoreMenu()` 与 `ResizeObserver` / `resize` 监听按 `#more-toggle` 右边和 `.topbar` 底边动态计算 `--more-right` 与 `--more-anchor-bottom`，[bays.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/bays.css#L155-L157) 同步用 `max-width` 约束左侧留白，菜单对齐 `⋯` 且避开窗口按钮区与两行顶栏。
   - 旧样式清理：[cosmos.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/cosmos.css#L40-L45) 已删除残留的 4 条旧版 `grid-area` 及 `#commander-toggle` 内边距规则。
   - 模型弹层高度：[harness.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/harness.js#L735-L749) 先按 `minTop` 设 `popup.style.maxHeight = Math.max(0, innerHeight - minTop - margin) + "px"` 再量 `offsetHeight` 并以 `minTop` 判断上下展开方向，极矮窗口下顶边不进窗口按钮区、底边不裁出视口且内部可滚动。

### 新问题

- **无阻塞性新问题**。仅两处极轻微备注，不影响通过：
  1. [lumen-sent.png](file:///C:/Users/zhang/Desktop/agent-workflow/receipts/v072-a1-screenshots/lumen-sent.png) / [twilight-sent.png](file:///C:/Users/zhang/Desktop/agent-workflow/receipts/v072-a1-screenshots/twilight-sent.png) 未在 `max-width:160px` 补改后重拍（如留档需要后续顺手覆盖即可）。
  2. 单栏模式下 `.harness-session` 自身无圆角（圆角在外层 `.harness` 上），拖入提示 `.harness-drop-hint` 的底部两个直角虚线角会被 `.harness` 的 `overflow:hidden` 裁齐，不影响辨识或交互。

结论：通过
