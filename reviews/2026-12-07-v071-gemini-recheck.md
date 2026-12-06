**结论：通过。**

已对照上一轮意见 [2026-12-07-v071-gemini.md](file:///C:/Users/zhang/Desktop/agent-workflow/reviews/2026-12-07-v071-gemini.md)、返工回执 [v071-u3-fix1.json](file:///C:/Users/zhang/Desktop/agent-workflow/receipts/v071-u3-fix1.json)、返工提交 `87a4ebf`（`ui/` 改动）及更新后的三张截图逐条核验，「必须改」1–5 均已正确落实，附带完成的 4 项建议改与新增静态测试也未引入新问题（4 个改动 JS 文件通过 `node --check`，[test_v071_compose.py](file:///C:/Users/zhang/Desktop/agent-workflow/tests/test_v071_compose.py) 7 项测试全部通过）。

### 逐条核对结果

1. **搜索过滤后按 Enter 选模型**：通过。
   - [harness.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/harness.js#L653) 在非空过滤且有结果时默认高亮第 0 项；[harness.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/harness.js#L705-L706) 按 `Enter` 直接取 `picker.options[picker.index] || picker.options[0]`，移除了误命中底部自定义前缀项的 `.find(...)` 逻辑。
2. **待命 / 已结束时清单显示 `✓`**：通过。
   - [harness.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/harness.js#L625) 与 [harness.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/harness.js#L639-L642) 改为以 `activeModel = info.current ?? info.selected` 判定当前项并同步 `✓` 与 `aria-selected`。截图 [twilight-model-picker.png](file:///C:/Users/zhang/Desktop/agent-workflow/receipts/v071-u2-screenshots/twilight-model-picker.png) 中待命/就绪态的 `opus` 已正确打勾，与栏头铭牌一致。
3. **回复中点击已生效默认模型或等效「跟随默认」不误弹确认条**：通过。
   - [harness.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/harness.js#L729-L741) 计算 `nextModel = model ?? info.default` 与 `activeModel = s.model ?? info.current ?? info.selected`，配置与生效模型均未变化时直接关闭弹层，仅在 `busy(s) && nextModel !== activeModel` 时才弹出「中止并切换」确认条。
4. **「设为默认」目标明确且与确认条互斥**：通过。
   - [harness.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/harness.js#L575-L605) 将 `candidate` 固定为 `info.selected ?? info.current`，不再随方向键重绘导致动作栏跳动，并为按钮补上 `title`（`将 ${candidate} 设为 ${cliNames[info.cli]} 默认`）。
   - [harness.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/harness.js#L651-L652) 与 [harness.js](file:///C:/Users/zhang/Desktop/agent-workflow/ui/js/harness.js#L741-L748) 在显示确认条时隐藏 `picker.actions`，取消或重绘候选时隐藏确认条并恢复动作栏。截图 [twilight-model-switch-confirmation.png](file:///C:/Users/zhang/Desktop/agent-workflow/receipts/v071-u2-screenshots/twilight-model-switch-confirmation.png) 中确认条与动作栏已完全互斥。
5. **单栏输入行按钮高度与基线对齐**：通过。
   - [harness.css](file:///C:/Users/zhang/Desktop/agent-workflow/ui/css/harness.css#L96) 已补充 `.harness-compose .btn-primary { height:auto; min-height:32px; padding:0 var(--space-3) }`，且不破坏后续四栏紧凑样式的覆盖优先级。截图 [twilight-permission-off.png](file:///C:/Users/zhang/Desktop/agent-workflow/receipts/v071-u2-screenshots/twilight-permission-off.png) 与 [twilight-model-switch-confirmation.png](file:///C:/Users/zhang/Desktop/agent-workflow/receipts/v071-u2-screenshots/twilight-model-switch-confirmation.png) 中「完全权限：关」「停止」「发送 / 排进下一条」等高 32px 且上下边线平齐。
