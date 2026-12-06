# orch 0.7 Harness 界面交互与文案验收意见

**总体结论：暂不通过，存在多处影响可用性与误操作安全的必改项。**

整体骨架完整、规范 §9 文案覆盖度高，双主题（twilight / lumen）下基本布局和 0.6 风格衔接得不错；但在**权限风险区分、停止按钮行为、对话栏拥挤与主按钮泛滥、字重/玻璃材质一致性、分工页错误恢复与改派反馈**上存在明显问题，需要按下面清单修完再复验。

---

## 一、必须改

### M1. 空闲态显示红字「停止」，且「停止」调用了杀进程而非打断回复
- **位置**：[harness.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/harness.js#L119)、[harness.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/harness.js#L198)、[harness.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/harness.js#L339-L352)（见 `twilight-harness-1440x900.png`、`twilight-dialog-grid-four-columns-1600x900.png`）
- **现在是什么**：
  1. `view.stop.hidden = !busy(s) && phase !== "ready"`，导致 `就绪` 状态（并未在回复）下，输入框旁依然常驻红字「停止」按钮。
  2. 点击「停止」调用的是 `rpc(s, "harness.stop")`（直接结束整个会话进程），`harness.js` 全文从未调用规范 §3 的 `harness.interrupt`。
- **建议改成什么**：
  1. 输入框旁的「停止」仅在 `busy(s)`（启动中 / 回应中 / 等你确认）时显示，空闲（`ready`）时隐藏。
  2. 回应中的「停止」改为调用 `harness.interrupt`（中止本轮回复、保留常驻会话）；若要提供“手动结束进程省内存”，放到栏头工具区并明确叫「结束会话」，避免和“停止生成”混为一谈。
- **为什么**：
  - 规范 §7.2 / §9 规定「停止」是**回应中按钮**；空闲时摆一个红色「停止」让用户疑惑在停什么，还会白白挤占四栏模式下本就紧张的输入框宽度。
  - 用户在 AI 输出一半时点「停止」，心智模型是“停掉当前回答”，直接杀进程会让上下文/规则丢失且退回 `会话已结束`。

---

### M2. 对话栏模式（2×2 与四栏）严重挤压，且同屏出现 5 个实心主按钮和重复的 Claude 会话
- **位置**：[harness.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/harness.css#L240-L263)、[harness.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/harness.css#L285-L297)、[harness.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/harness.js#L195)、[board.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/board.js#L255-L264)（见 `twilight-dialog-grid-2x2-1440x900.png`、`twilight-dialog-grid-four-columns-1600x900.png` 及对应 `lumen` 图）
- **现在是什么**：
  1. 切到「对话栏」模式时，上方 Harness 主对话区仍占 45% 高度，下面 2×2 每栏总高仅 ~166px、对话可视区只剩 ~88px（截图里 Claude 栏只能看见最后三个字「网格。」和一个「生成派活单」按钮），且上下同时展示两个一模一样的 Claude 对话框。
  2. 1600px 四栏并排时，扣除左右立绘（408px）与事件流（260px），每栏净宽仅 ~209px，输入占位被硬截断成 `给 Gemini (Antigr`、`给 ChatGPT (Code`，一旦进入回应态多出按钮会直接撑爆输入区。
  3. 5 个输入框同时挂 `class="btn-primary"`，同屏出现 5 个实心强调色主按钮。
- **建议改成什么**：
  1. 开启「对话栏」模式时，自动折叠/隐藏上方主 Harness 区（点某栏 `⤢` 放大聚焦时再展开主区），把整个中间舞台高度留给四栏 / 2×2 对话栏；同时也消灭了同屏双 Claude 对话框的冗余。
  2. 去掉「对话栏」内各栏发送按钮的 `.btn-primary`（改用描边按钮，仅在当前 `:focus-within` 栏微高亮），保证全屏主按钮 ≤ 1 个。
  3. 四栏并排不要只看视口 `1560px`，改用 `@container` 按 `.harness-board` 自身实际宽度分栏（例如容器宽 ≥ 1040px 才 4 栏，否则 2×2）；紧凑栏内的输入占位缩短为 `给 {Agent} 发消息…`（完整快捷键提示放在 `title`）。
- **为什么**：
  - 违反 `design-ui` §3 / §11 判定句 #1（一屏超过一个主按钮 → 层级失败）。
  - 目前 2×2 和四栏在 1440 / 1600 两种主流分辨率下都几乎无法正常阅读和输入。

---

### M3. 确认卡「允许一次」与「允许这次对话」外观完全一致，极易误点扩大权限
- **位置**：[harness.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/harness.js#L562-L566)、[harness.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/harness.css#L186-L201)（见 `twilight-approval-1440x900.png`、`lumen-approval-1440x900.png`）
- **现在是什么**：三个按钮从左到右为 `拒绝`（红字描边）、`允许一次`（普通描边）、`允许这次对话`（完全相同的普通描边）。
- **建议改成什么**：
  - 保持 §9 规定的顺序和文案不变，但把三个按钮的风险梯度拉开：
    - `拒绝`：保持 `danger` 描边，并与右侧两个允许按钮稍微拉大间距（如 `margin-inline-end: auto` 或增加分组间隔）。
    - `允许一次`：作为最安全、最高频的放行操作，给轻微的强调底色（如 `background: var(--accent-weak); border-color: var(--accent)`），成为视觉默认首选。
    - `允许这次对话`：用琥珀描边/微底色（`border-color: color-mix(in srgb, var(--warn) 65%, var(--line-interactive))`）+ `title="本次对话里同类操作将自动放行，重启或休眠后清空"`，明确提示它会扩大授权范围。
- **为什么**：习惯上用户容易下意识点最右侧按钮；最右侧恰恰是风险更高的「允许这次对话」，外观和「允许一次」长得一模一样会导致高频误授权。

---

### M4. 「完全权限」二次确认框：确认按钮误用普通主按钮、两按钮高度不齐、未并入 0.6 弹窗体系
- **位置**：[index.html](file:///C:/Users/zhang/Desktop/agent-workflow/ui/index.html#L531-L538)、[harness.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/harness.css#L264-L274)、[dialogs.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/dialogs.css#L183-L190)、[motion.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/motion.css#L2-L4)（见 `twilight-full-access-confirm-1440x900.png`、`lumen-full-access-confirm-1440x900.png`）
- **现在是什么**：
  1. 「给完全权限」用了普通的 `.btn-primary`（青色 / 紫色），没有高危操作的警示感。
  2. 「取消」按钮没有设 `min-height: 36px`，实测约 29px，而「给完全权限」是 36px，截图里两颗按钮明显一矮一高不对齐。
  3. `dialogs.css:183, 188` 与 `motion.css:2, 259` 均漏写了 `#harness-permission-dialog`，导致它打开时背景玻璃模糊不暂停、边框用 0.16 透明度的 `--glass-float-line` 而非 `--line-interactive`。
- **建议改成什么**：
  1. 「给完全权限」按钮改用高危/强警示实心样式（参考 `bays.css:155` `#history-clear` 的 `background: var(--bad); border-color: var(--bad); color: var(--on-status)`，或使用 `var(--warn)` 实心配深字以与全站完全权限琥珀语义一致，优先用 `--bad` 匹配 `design-ui` §9「实心红色按钮只在确认弹窗里当主操作」）。
  2. 给 `#harness-permission-dialog .settings-actions button` 统一设 `min-height: 36px; border-color: var(--line-interactive)`。
  3. 把 `#harness-permission-dialog` 加入 `dialogs.css:183, 188` 和 `motion.css:2, 259` 的弹窗选择器列表。
- **为什么**：违反 `design-ui` §9（危险确认主按钮规则）和 0.6 弹窗视觉一致性，按钮高度不齐属于明显视觉缺陷。

---

### M5. 「等你确认」状态下输入框仍提示「正在处理」，误导用户
- **位置**：[harness.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/harness.js#L91)、[harness.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/harness.js#L111-L114)（见 `twilight-approval-1440x900.png`、`lumen-approval-1440x900.png`）
- **现在是什么**：`busy(s)` 把 `awaiting_approval` 和 `starting`、`responding` 混为一谈，导致确认卡弹出卡住流程时，下方输入框占位写着 `Claude 正在处理，可以接着写，发送时会排进下一条`。
- **建议改成什么**：
  - `phase === "awaiting_approval"` 时，占位文案改为：`{Agent} 正在等你确认上面的操作；现在发送会排进下一条`。
  - `phase === "starting"` 时，占位文案改为：`正在启动 {Agent}，可以先写指令，发送后会排队执行`。
- **为什么**：`awaiting_approval` 时 AI 并未在继续处理，说“正在处理”会误导用户干等，或误以为在输入框回复“允许”即可放行。

---

### M6. 字重突破 0.6「最大 500」硬约束
- **位置**：[harness.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/harness.css#L157)、[harness.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/harness.css#L199)、[harness.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/harness.js#L456)
- **现在是什么**：
  - `.harness-reply .chat-heading` 与 `.harness-confirm h4` 写了 `font-weight: 650`。
  - `.harness-tool` 里的 `el("strong", "", name)` 未重置字重，继承浏览器默认 `700`。
- **建议改成什么**：三处统一改为 `font-weight: 500`（与 0.6 [cosmos.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/cosmos.css#L67)、[cosmos.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/cosmos.css#L89) 保持一致）。
- **为什么**：明确违背“和 0.6 外观一致（字重最大 500）”与 `design-typography` §1（字重 ≤ 3 档），截图里确认卡标题明显偏粗突兀。

---

### M7. Harness 对话区未采用 0.6 工作层玻璃材质，星图文字透底且质感割裂
- **位置**：[harness.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/harness.css#L2-L11)、[harness.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/harness.css#L250-L254)、[motion.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/motion.css#L243)（见 `twilight-harness-1440x900.png`、`lumen-harness-1440x900.png`）
- **现在是什么**：`.harness`、`.harness-board-grid > .harness-session`、`.harness-flow-compact` 挂了 `.glass`（氛围层 0.44~0.56 半透底），但未设置 `backdrop-filter: var(--work-blur)` 与 `var(--panel-work)`，导致背景星图的字符（`0xA4` 等）清晰透到对话区底下，与下方带模糊的工作层泳道、事件流质感不一致，也未响应 `data-vram="saver"` 省显存档。
- **建议改成什么**：参照 `motion.css:243` 的工作层写法，为 `.harness` 和 `.harness-board-grid > .harness-session` 加上 `background-color: var(--panel-work); background-image: none; backdrop-filter: var(--work-blur)`；为 `.harness-flow-compact` 加上 `background: var(--panel-atmos); backdrop-filter: var(--glass-blur)`。
- **为什么**：违反 `review-checklist.md` A.2（氛围层不能侵入正文区）及 0.6 返工定下的工作层可读性与省显存约定。

---

### M8. 协作流转折叠后出现上下两个完全重复的「展开」按钮
- **位置**：[index.html](file:///C:/Users/zhang/Desktop/agent-workflow/ui/index.html#L55)、[index.html](file:///C:/Users/zhang/Desktop/agent-workflow/ui/index.html#L237-L239)、[app.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/app.js#L380)（见 `twilight-harness-1440x900.png` 右上角）
- **现在是什么**：收起协作流转后，播报条最右端弹出 `[展开]`（`#flow-toggle`），正下方 36px 的协作流转进度胶囊最右端又出现一个 `[展开]`（`#harness-flow-compact`），两颗按钮垂直叠在一起，功能完全一致。
- **建议改成什么**：既然协作流转已收成常驻 36px 胶囊自带「展开」，`applyCollapsed` 中不再显示 `#flow-toggle`（或移除 `#flow-toggle`）。
- **为什么**：违反 `design-foundations` §1（每个元素都要说得出用途，冗余控件删掉），视觉上明显像漏删的旧残留。

---

### M9. 「成员与分工」页缺少关闭入口，且加载失败后陷入死胡同 / 按钮失灵
- **位置**：[index.html](file:///C:/Users/zhang/Desktop/agent-workflow/ui/index.html#L516-L518)、[roles.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/roles.js#L168-L177)、[roles.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/roles.js#L245-L246)
- **现在是什么**：
  1. `#settings-page-roles` 底部只有「应用新分工」，没有「取消」按钮；鼠标用户打开后切到此页无法直接关掉弹窗。
  2. `loadRolesPage()` 失败时只显示文字 `读取分工失败，请重试`，**没有重试按钮**；且 `.finally()` 里反而执行了 `apply.disabled = false`，导致用户点亮着的「应用新分工」毫无反应（被 `if (!rolesData) return` 吞掉）。
  3. 点立绘名牌职位标签打开就地浮层时，若 `loadRolesPage()` 失败直接 `return`，错误只写进隐藏的设置弹窗里，前台**完全没有任何反馈**。
- **建议改成什么**：
  1. 在 `#settings-page-roles .settings-actions` 左侧补上 `<button id="roles-cancel" type="button">取消</button>`（点击关闭 `#settings-dialog`）。
  2. 读取失败时保持 `apply.disabled = !rolesData`，并在 `#roles-rows` 渲染「重试」按钮（`onclick={() => loadRolesPage(true)}`）。
  3. `openRolePopover` 里 `if (!loaded)` 时调用 `showToast("读取分工失败，请确认指挥台仍在运行后重试")`。
- **为什么**：违反 `design-ui` §11 判定句 #9（错误状态没有下一步 → 死胡同）与 `design-copywriting` §4（报错必须有下一步）。

---

### M10. 成员改派的 Toast 反馈和浮层说明不准确、代词违和
- **位置**：[roles.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/roles.js#L200)、[roles.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/roles.js#L258)、[roles.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/roles.js#L305)
- **现在是什么**：
  1. 无论改了哪个职位，保存后 Toast 一律写 `分工已更新：{Commander} 担任总指挥`。只改了副指挥或执行者时，用户看不到自己改动的确认。
  2. 就地改派浮层副文固定写 `选一个位置。原来占这个位置的人和他互换。`：
     - 当被点击成员原本没有职位（`current === ""`）时，代码实际是**顶替**而非互换（原任退回普通成员），说明与事实不符。
     - 用「他」指代立绘角色（含女性立绘）明显违和。
- **建议改成什么**：
  1. 若总指挥发生变更，保持 §9 文案 `分工已更新：{Commander} 担任总指挥`；若总指挥未变，提示本次实际变动的职位（例如就地改派时：`分工已更新：{Agent} 担任{职位}`；设置页改多个时：`分工已更新（当前总指挥：{Commander}）`）。
  2. 浮层副文改为：`current ? "选一个新位置，将与原任成员互换。" : "选一个位置，原任成员将退回普通成员。"`
- **为什么**：违反 `design-copywriting` §1（诚实）与「改派后让用户清楚发生了什么」的验收要求。

---

### M11. 「生成派活单」Toast 里的「派出」按钮 2.4 秒即消失，来不及点击
- **位置**：[harness.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/harness.js#L603-L604)、[app.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/app.js#L201-L207)、[dialogs.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/dialogs.css#L155)
- **现在是什么**：生成派活单后调用 `showToast("已写入 " + entry.task + " · ")` 再往 `#toast` 追加「派出」按钮，但 `showToast` 的隐藏定时器写死为 `2400ms`，且 `#toast` 不是 flex 容器，按钮与文字对齐松散、末尾还有悬空分隔符 `· `。
- **建议改成什么**：给 `showToast(text, options)` 支持自定义时长（带操作按钮时至少 `6000ms`，鼠标悬停时暂停倒计时），将 `#toast` 改为 `display: inline-flex; align-items: center; gap: var(--space-2)`，文案去掉尾部悬空 `· `（按钮本身即为独立控件）。
- **为什么**：2.4 秒不足以完成“阅读路径 → 移动鼠标到底部 → 点击派出”，参照 `design-ui` §9 带动作提示应留足 5~10 秒。

---

## 二、建议改

### S1. 顶部「对话对象」同时出现「总指挥 · Claude」与「Claude」，待确认时双份告警
- **位置**：[harness.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/harness.js#L227-L259)（见 `twilight-approval-1440x900.png`）
- **现在是什么**：`总指挥 · Claude` 和 `Claude` 作为两个独立胶囊并排，都指向同一会话；Claude 等待确认时两颗胶囊同时亮琥珀边框，容易误以为有两处待确认。
- **建议改成什么**：
  - 优先方案：合并为 4 颗成员胶囊，将当前总指挥排在首位并带职位标注（如 `[头像] Claude · 总指挥`），既保留总指挥默认选中，又彻底消除重复入口。
  - 保守方案（若严格保留 §7.2 的 1+4 胶囊）：让与总指挥重合的那颗成员胶囊不重复亮 `data-waiting`，或两颗同步高亮选中态并用 tooltip 注明指向同一会话。
- **为什么**：同一会话在同排导航里出现两个独立状态点，破坏心智模型。

---

### S2. 回应中操作区按钮顺序交错，无草稿时「打断并改口」无谓占位
- **位置**：[harness.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/harness.js#L115-L120)、[harness.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/harness.js#L197-L200)（见 `twilight-approval-1440x900.png`）
- **现在是什么**：按钮顺序为 `[打断并改口] [停止] [排进下一条]`，「停止」夹在两个发送动作之间；且输入框为空时，灰掉的「打断并改口」和「排进下一条」依然占位且无 tooltip 解释差异。
- **建议改成什么**：
  1. 调整顺序为 `[停止]`（左侧略留间隔） + `[打断并改口]` + `[排进下一条]`，让两个“发送草稿”动作紧挨在一起。
  2. 输入框为空时隐藏「打断并改口」（还没写改口内容，出现按钮只会干扰视线），有输入文字时再显示。
  3. 为三者补 `title`：`停止` →「中止本轮回应」、`打断并改口` →「中止当前回应，立刻改发这段指令」、`排进下一条` →「等本轮回应完再发（Enter）」。
- **为什么**：按功能分组并配合渐进披露，能彻底消除三者的混淆感，也能大幅缓解窄栏拥挤。

---

### S3. 「对话栏」切换按钮按下高亮后文字翻成「任务栏」，造成状态与文字冲突
- **位置**：[board.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/board.js#L273-L275)（见 `twilight-dialog-grid-2x2-1440x900.png`）
- **现在是什么**：切换到对话栏模式后，按钮处于高亮按下态（`aria-pressed="true"`），但文字却变成了 `任务栏`，紧挨着灰掉的 `[按成员 | 按任务]`，一眼看过去像“当前选中了任务栏”。
- **建议改成什么**：二选一（如采纳方案 A 需同步微调 §9 文案表）：
  - 方案 A（推荐）：文字始终保持 `对话栏`，用 `aria-pressed="true"` 高亮表示当前处于对话栏模式，tooltip 写「切回任务泳道（Alt+H）」。
  - 方案 B：若保留文字翻转，改成动词 `返回任务栏` 并去掉 `aria-pressed="true"` 的选中态高亮边框，避免像当前页签。
- **为什么**：Toggle 按钮同时翻转文字和按下态是经典的“双重否定”交互陷阱。

---

### S4. 字号假层级（15px / 12px）与非 4 倍数控件高度（输入框比发送按钮矮 6px）
- **位置**：[harness.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/harness.css#L80)、[harness.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/harness.css#L105)、[harness.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/harness.css#L113)、[harness.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/harness.css#L126)、[harness.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/harness.css#L159)、[harness.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/harness.css#L181)、[harness.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/harness.css#L223)、[roles.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/roles.css#L18-L33)
- **现在是什么**：
  1. `harness.css` 引入了 `15px`（`.harness-name`、`.harness-empty strong`）和 `12px`（`.harness-note`、`.harness-code`），`roles.css` 引入了 `12px`，导致同屏同时存在 `11 / 12 / 13 / 15 / 18` 五档，相邻只差 1~2px。
  2. `.harness-compose textarea` 为 `min-height: 30px`（非 4 的倍数），旁边 `.btn-primary` 高 `36px`，截图里底部明显错位不齐；`.harness-actions button` 为 `min-height: 26px`（非 4 的倍数）。
- **建议改成什么**：
  1. 字号收敛回 0.6 阶梯：`15px` → `16px`（或窄栏 `13px`），`12px` 视角色并入 `11px`（次要/注记）或 `13px`（说明/代码块正文，与 0.6 `#d-body` 一致）。
  2. `textarea` 改为 `min-height: 36px`（与 `.btn-primary` 对齐），其余按钮统一用 `28px` / `32px` / `36px` 阶梯。
- **为什么**：符合 `design-typography` §2（不扩散 15px 历史值、无差 2px 假层级）和 `design-ui` §1（间距/高度 4 的倍数）。

---

### S5. 权限开关缺少说明与非颜色标识；完全权限弹窗可补充中断与不可撤销提示
- **位置**：[harness.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/harness.js#L103-L106)、[harness.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/harness.js#L162-L165)、[index.html](file:///C:/Users/zhang/Desktop/agent-workflow/ui/index.html#L533)
- **现在是什么**：
  1. 栏头右上角「逐条确认 / 完全权限」按钮没有 `title`，用户不清楚点它会弹切换确认；切到「完全权限」后仅靠文字变化和琥珀色区分，没有状态图标。
  2. 完全权限二次确认正文已按 §9 写明「不再问你」「会重启」，但未提示“删改无法自动撤销”以及“若当前正在等待确认/回复，重启会中断这一轮”。
- **建议改成什么**：
  1. 给权限开关补 `title`（如 `当前逐条确认，点击可切换为完全权限` / `当前完全权限（执行不再询问），点击切回逐条确认`），完全权限态文字前加警示符（如 `⚠ 完全权限`），满足不单靠颜色传达状态。
  2. 建议同步 §9 在弹窗正文补一句：`删改文件或命令的后果无法自动撤销；若当前正在回复或等确认，重启会先中止这一轮。`
- **为什么**：符合 `design-ui` §4（状态不只靠颜色）、§9（高危后果清晰无歧义）。

---

### S6. 响应反馈与退出恢复细节补齐
- **位置**：[harness.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/harness.js#L14-L17)、[harness.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/harness.js#L697-L708)、[harness.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/harness.js#L859)、[harness.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/harness.js#L866-L871)、[harness.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/harness.css#L108-L112)
- **现在是什么**：
  1. `responding` 状态只显示静态 `● 回应中`，没有已用时计时（0.6 指挥席有 `回应中 · 00:12`），圆点也不呼吸。
  2. 点「重启会话」时 `resume(s)` 没禁用触发按钮也没改文案为「正在重启…」。
  3. 进程以 `code === 0` 退出时，栏头变红点「会话已结束」，日志区既无说明也无「重启会话」按钮。
  4. 打断时日志只显示孤零零三个字 `已打断`。
  5. `#harness-feedback` 报错条最多显示 48px 且无「重试」按钮。
- **建议改成什么**：
  1. `responding` 态增加秒级计时 `回应中 · 00:12`（开 `tabular-nums`）与慢呼吸圆点（`2.4s`，`prefers-reduced-motion` 下停动画）。
  2. 「重启会话」点击后立即禁用并显示「正在重启…」。
  3. `code === 0` 正常结束时用中性灰点，或提示 `会话已结束 · 直接发消息会自动继续上次对话`；非 0 异常退出时栏头改写 `会话中断` 与正文对齐。
  4. 打断提示改为 `已打断本轮回应`。
  5. `#harness-feedback` 尾部加一个轻量「重试」按钮触发 `refresh()`。
- **为什么**：符合 `design-ui` §9（超过 1 秒有加载态、超过 10 秒有进度/已用时）和 `design-copywriting` §4（术语统一、错误有下一步）。

---

### S7. 立绘职位标签缺少可点提示，且改派浮层允许原地“改派”为当前职位
- **位置**：[roles.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/roles.css#L38-L47)、[roles.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/roles.js#L276-L283)（见 `twilight-harness-1440x900.png` 左右立绘名牌）
- **现在是什么**：
  1. 立绘名牌上的「总指挥」「副指挥」平时看起来和纯文字毫无区别，只能靠鼠标 hover 才发现能点。
  2. 打开改派浮层后，默认选中当前职位且「确认改派」按钮直接可点，不换选项直接点会白发一次 POST 并弹“分工已更新”。
- **建议改成什么**：
  1. 给 `.char-role::after` 加一个极轻的 `▾`（如 `opacity: .55; margin-left: 4px`，hover 时提亮），平时不抢戏，一眼又能看出可改派。
  2. 当 `selected === current` 时禁用「确认改派」（`confirm.disabled = selected === current`）。
- **为什么**：符合 `design-ui` §9（只能靠 hover 才发现的功能要补可见提示），避免无效提交。

---

### S8. 术语统一、排版行长/数字等宽与表单微细节
- **位置**：[roles.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/roles.js#L6-L7)、[roles.py](file:///C:/Users/zhang/Desktop/agent-workflow/roles.py#L17-L18)、[harness.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/harness.css#L151-L169)、[harness.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/harness.js#L484-L545)、[index.html](file:///C:/Users/zhang/Desktop/agent-workflow/ui/index.html#L514)
- **现在是什么**：
  1. 前端写 `执行·优先` / `执行·后备`，后端 `roles.py` 校验报错写 `执行优先` / `执行后备`。
  2. `.harness-reply` 未限制最大行长（宽屏聚焦时会拉到整行 1000px+），行高沿用 body 的 `1.55` 而非中文长文 `1.6+`；折叠摘要 `查阅了 2 个文件 · 1.8s` 和 `输出 · 42 行` 未开 `tabular-nums`。
  3. 提问卡单选 `radio` 选中后再在「其他（自己写）」输入文字，会静默忽略单选项但不取消单选高亮，视觉上像两项都生效。
  4. 「成员与分工」页的 `分道随分工自动更新` 复选框没有辅助说明，新手不了解“分道”的含义。
- **建议改成什么**：
  1. 统一 `roles.py` 与 `roles.js` 职位称呼（统一带中点或都不带）。
  2. 给 `.harness-reply` 正文加 `max-width: 68ch; line-height: 1.6`；给 `.harness-read-group summary, .harness-output summary` 加 `font-variant-numeric: tabular-nums`。
  3. 提问卡非多选模式下，输入「其他」时取消单选选中，点单选时清空「其他」。
  4. 在 `#roles-sync-lanes` 下加一行小字：`开启后，复杂 / 简单 / 调研任务的默认接力顺序会随上面的分工自动更新。`
- **为什么**：符合 `design-copywriting` §4（全站一个词）和 `design-typography` §3/§4/§6。

---

### S9. 对话栏切换离场未快于进场；「回合模式」键盘聚焦无提示
- **位置**：[board.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/board.js#L258-L263)、[harness.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/harness.js#L159-L161)
- **现在是什么**：
  1. `tabOut` 离场 `180ms`，`animateUI` 进场也是 `180ms`（等长）。
  2. `.harness-protocol`（`<span>`）设了 `tabIndex = 0` 但只靠原生 `title`，键盘 Tab 聚焦时浏览器不会弹 `title` 提示。
- **建议改成什么**：
  1. 离场压缩到 `130ms`（进场 `180ms`），保持离场比进场快 20%~30%。
  2. 给 `.harness-protocol` 配轻量 CSS `:hover, :focus-visible` 浮层提示（或去掉 `tabIndex` 改由 `aria-label` 读出完整说明）。
- **为什么**：符合 `design-motion` §2 和 `design-ui` §9。

---

## 三、可以不改

### O1. 顶栏旧「指挥席」按钮与 0.6 遗留提示语
- **位置**：[index.html](file:///C:/Users/zhang/Desktop/agent-workflow/ui/index.html#L47)、[board.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/board.js#L64)
- **现在是什么**：顶栏仍保留 `● 指挥席`（点下去跳转聚焦总指挥对话，小圆点固定用 `--char-claude`）；Claude 泳道空状态仍写 `主控在终端里指挥 · 派出的活见其他席位`。
- **说明**：属于 D5 清理旧指挥席时的收尾范围，不影响本轮核心交互，后续一并清理即可（顺手把 `.commander-dot` 颜色跟当前总指挥同步更好）。

### O2. 设置弹窗 Tab 名与面板 `<h2>` 标题重复
- **位置**：[index.html](file:///C:/Users/zhang/Desktop/agent-workflow/ui/index.html#L441-L445)、[index.html](file:///C:/Users/zhang/Desktop/agent-workflow/ui/index.html#L510-L511)
- **现在是什么**：Tab 栏写「指挥台设置 / 成员与分工」，正文开头 `<h2>` 再重复一次。
- **说明**：视觉上略重复，但对屏幕阅读器结构和弹窗层次清晰度有帮助，可不改。

### O3. 确认卡使用 `:focus` 而非 `:focus-visible`
- **位置**：[harness.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/harness.css#L198)
- **现在是什么**：`.harness-confirm:focus { outline: 2px solid var(--warn); outline-offset: -2px }`。
- **说明**：确认卡弹出时由 JS 主动把焦点移到卡片本身（不落到允许按钮），用 `:focus` 能保证在非键盘触发下也有清晰琥珀聚焦框，属于合理偏离，可不改。

### O4. 状态点 7px 与折叠负边距 -18px
- **位置**：[harness.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/harness.css#L17)、[harness.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/harness.css#L107)
- **现在是什么**：沿用 0.6 `base.css:28` 的 7px 状态点，以及 `motion.css:240` `.console { gap: 18px }` 的抵消值。
- **说明**：为了与 0.6 现有像素对齐，可不改。

### O5. 就地改派浮层支持方向键切换选项
- **位置**：[roles.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/roles.js#L326-L338)
- **现在是什么**：已支持 `Tab` 焦点循环与 `Esc` 关闭，未支持上下方向键切选项。
- **说明**：5 个选项用 `Tab` 已能完整走完键盘流程，方向键是锦上添花，可不改。

---

## 四、对照检查清单

### `D:/Agents/skills/design/review-checklist.md`

#### A. 总体（`design-foundations`）
- `✓` 核心主张清晰：中间舞台围绕 Harness 多 AI 对话与看板协作展开。
- `✗` 工作层与氛围层界限破损：Harness 对话区未用 `--panel-work` + `--work-blur`，背景星图字符透入正文（见 **M7**）。
- `✗` 存在冗余元素：协作流转收起后出现两个重复的「展开」按钮（见 **M8**）；顶部「总指挥 · Claude」与「Claude」双胶囊冗余（见 **S1**）；对话栏模式重复显示主对话区（见 **M2**）。
- `✗` 存在不在阶梯里的裸值与超标字重：`font-weight: 650`、`15px`/`12px` 字号、`26px`/`30px` 高度（见 **M6**、**S4**）。
- `✓` 大部分交互遵循 `plans/2026-12-06-v07-spec.md` §7/§8/§9。

#### B. 排版（`design-typography`）
- `✗` 字体 2 款达标（Exo 2 + 等宽），但字重出现 `650` / 默认 `700`，超过 0.6 上限 500（见 **M6**）。
- `✗` 同屏混用 `11 / 12 / 13 / 15 / 18`，存在 1~2px 假层级与历史值 `15px` 扩散（见 **S4**）。
- `✗` `.harness-reply` 宽屏无行长上限，回复正文行高为 `1.55`（建议长文 ≥ 1.6，见 **S8**）。
- `✗` 折叠摘要里的时长与行数（`1.8s`、`42 行`）未开 `tabular-nums`（见 **S8**）。
- `✓` 中西文空格、全角标点与 `line-break: strict` 基本规范。

#### C. 界面（`design-ui`）
- `✗` 出现 `26px`、`30px` 等非 4 倍数控件高度，导致输入框与发送按钮底边不齐（见 **S4**）；完全权限弹窗两颗按钮高度不齐（见 **M4**）。
- `✗` 对话栏模式下同屏出现 5 个 `.btn-primary` 主按钮，直接超出“一屏一个主按钮”红线（见 **M2**）。
- `✗` `#harness-permission-dialog` 未走 `--line-interactive` 边框（见 **M4**）；其余正文与控件对比度基本达标。
- `✗` 「完全权限」开关与部分状态点仅靠颜色和文案变化，缺少明确警示图标/符号（见 **S5**）。
- `✓` 暗色模式沿用 0.6 表面亮度 + 1px 边框体系，非反色。
- `✓` 单层级手段克制（确认卡高亮边框+微底色合理）。
- `✗` 成员与分工页加载失败无重试按钮（死胡同），且立绘改派加载失败静默；`重启会话` 无 loading 态（见 **M9**、**S6**）。
- `✗` `responding` 态无已用时计时，长回应缺少进度感知（见 **S6**）。
- `✗` 「成员与分工」页无取消按钮（鼠标不便关闭，见 **M9**）；「回合模式」键盘聚焦无提示（见 **S9**）。其余确认卡焦点、焦点环、Esc 关闭、焦点陷阱均达标。
- `✗` 「完全权限」二次确认弹窗主按钮误用普通 `.btn-primary`（见 **M4**）；空闲态「停止」无确认直接杀进程（见 **M1**）。
- `✓` 窄屏断点有重排（`< 1100px` 单栏切胶囊、`≤ 640px` 输入框换行、`≤ 560px` 分工表单变单列）。

#### D. 动效（`design-motion`）
- `✓` 无 `transition: all`、无 `scale(0)`、只动 transform / opacity（`.settings-tab` 120ms 过渡很轻，可接受）。
- `✗` 对话栏切换离场与进场同为 `180ms`，未做到离场比进场快（见 **S9**）。
- `✓` 打开 `prefers-reduced-motion` 后各组件仍可用并有淡变反馈。
- `不适用` 动态排版字幕。

#### E. 视频与角色 / F. 图表
- `✓` 立绘联动（倾听 / 回应 / 等确认琥珀边 / 完成庆祝）复用 0.6 驾驶舱机制，四立绘位置不动；其余视频与图表项 `不适用`。

#### G. 文案（`design-copywriting/SKILL.md`）
- `✓` 第一句是结论、无空洞形容词；颜文字只出现在欢迎语等固定位置，未进入报错与确认框；全站统一用「你」。
- `✗` 按钮与反馈细节有问题：
  - 确认卡按钮风险感未拉开，完全权限弹窗未提不可撤销与中断当前轮（见 **M3**、**S5**）。
  - 「等你确认」态输入框写“正在处理”失实（见 **M5**）；「成员改派」Toast 不反映实际改动的非总指挥职位，浮层说明误称“互换”且用错代词「他」（见 **M10**）。
  - 报错缺下一步：成员与分工加载失败说“请重试”却没给重试按钮（见 **M9**）。
  - 同一概念未完全统一：`执行·优先` vs `执行优先`、`会话中断` vs `会话已结束`、「对话栏」按下后翻成「任务栏」（见 **S3**、**S6**、**S8**）。
