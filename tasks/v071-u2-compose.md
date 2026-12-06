# 派活单：输入行的完全权限开关、栏头模型铭牌、设置页的对话默认模型

类型：复杂
档位：中（接口和文案已写死，界面集中在 harness.js 和 roles.js）

## 背景
0.7.1 第三张单。布局（u1）和后端模型接口（b1）都已合进来。这张做输入行里的「完全权限：开 / 关」开关、栏头模型铭牌和弹层，以及设置页的「对话默认模型」。规范见 `plans/2026-12-07-v071-spec.md` §1（只看接口形状）、§3、§4。

## 要做什么
1. §3.1–§3.3：权限开关挪进输入行，按规范改样式、文案和确认框；栏头的权限按钮删掉。主对话区和四栏里的每一格都要有。
2. §3.4：栏头模型铭牌和弹层，调用 `harness.models`、`harness.set_model`、`harness.set_default_model`。实现回复中的确认条，以及启动失败时的「恢复为 X」。
3. §3.5：设置页的「对话默认模型」区块。
4. 新增 `tests/test_v071_compose.py`，静态检查：
   - 开关是 `role="switch"`，放在 `.harness-compose` 里；
   - §3.2–§3.5 的文案都在；
   - 界面文件里不再出现「逐条确认」；
   - 确认框的 autofocus 在「保持关闭」上；
   - 模型弹层是 `role="listbox"`。
   同时更新 `tests/test_v07_ui.py` 里过时的断言。
5. 截图存到 `receipts/v071-u2-screenshots/`，共 5 张：
   - 输入行完全权限关、开各一张；
   - 模型弹层展开一张；
   - 回复中换模型的确认条一张；
   - 设置页对话默认模型一张。
   两个主题各截至少一张。

## 接口（必须严格遵守）
- 运行时方法和返回结构见 §1.1–§1.4，一字不改。
- 不改 `window.orchHost` 的用法。

## 设计规范
- 遵守 `D:/Agents/skills/` 里的 design-ui、design-copywriting、design-typography、design-motion。变量取自 `ui/css/tokens.css`。
- 字重最大 500，不新增颜色值。

## 不要做
- 只改：`ui/js/harness.js`、`ui/css/harness.css`、`ui/js/roles.js`、`ui/css/roles.css`、`ui/index.html`（只限确认框和设置页）、`ui/css/dialogs.css`、测试文件。
- 不碰 `orch.py`、`harness/`、`electron/`，也不改 u1 做好的布局结构。

## 验收标准
- [ ] `PYTHONUTF8=1 python -m unittest discover -s tests` 除 `test_audio`、`test_demo` 外全部通过
- [ ] 所有 `ui/**/*.js` 通过 `node --check`
- [ ] 5 张截图齐全
- [ ] 回执列出改了哪些旧测试断言；和 §3 有出入的地方写明理由

## 相关文件
- `plans/2026-12-07-v071-spec.md` §1、§3、§4
