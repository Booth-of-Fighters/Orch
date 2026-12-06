# 返工单：0.7.2 界面——按 Gemini 验收意见修附件和顶栏细节

类型：复杂
档位：轻（意见已给出具体改法，集中在样式和几行 JS）

## 背景
0.7.2 的附件和顶栏在副指挥验收里没通过。意见全文在 `reviews/2026-12-07-v072-gemini.md`，总指挥已核对，结论成立。

## 要做什么
1. 「一、必须改」1–3 全部照改：
   - 四栏下附件 × 被 padding 挤偏；
   - 气泡缩略图按原比例，最大 160px 宽、120px 高；
   - 拖入提示层不切穿标题和输入行，背景不透字。
2. 「二、建议改」1–6 全部照改，包括：
   - × 补 title，常态去掉描边；
   - 图片链接加 hover 和「点击在新窗口查看原图」；
   - 附件条对齐 📎；
   - 窄栏折行阈值放宽到 500px；
   - `.settings-actions` 换行，版本号文字为空时不输出 "Orch "；
   - 顶栏两行态补 `padding-block`；
   - `#more-menu` 对齐 ⋯ 按钮并避开窗口按钮区；
   - 删掉 `cosmos.css` 里废弃的 `grid-area`；
   - 模型弹层 `maxHeight` 扣掉 `minTop`。
3. 「三、可以不改」不做。
4. 重截 `receipts/v072-a1-screenshots/` 里的 6 张图（同名覆盖），再加一张四栏模式下带附件条的 1440×900（暮色）。

## 接口（必须严格遵守）
- 不改运行时方法、事件格式和 `window.orchHost`。

## 设计规范
- design-ui、design-copywriting；变量取自 `ui/css/tokens.css`，字重最大 500，不新增颜色值。

## 不要做
- 只改：`ui/js/harness.js`、`ui/css/harness.css`、`ui/css/bays.css`、`ui/css/cosmos.css`、`ui/css/dialogs.css`、`ui/js/dialogs.js`、`ui/js/app.js`（只限 `#more-menu` 定位）、测试文件。
- 不碰 `orch.py`、`harness/`、`electron/`。

## 验收标准
- [ ] `PYTHONUTF8=1 python -m unittest discover -s tests` 除 `test_audio`、`test_demo` 外全部通过
- [ ] 所有 `ui/**/*.js` 通过 `node --check`
- [ ] 回执逐条写「已改 / 未改 + 理由」
- [ ] 截图齐全
