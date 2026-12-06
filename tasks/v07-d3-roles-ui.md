# 派活单：「成员与分工」界面 + 角色接进 orch.py

类型：简单
档位：中（表单 + 两个接口 + 一处挂钩，规格已写死）

## 背景
角色后端 `roles.py` 已经写好（规范 `plans/2026-12-06-v07-spec.md` §8）。这张单把它接进 `orch.py` 并做界面。文案见 §9「成员与分工」那一行，原样用。

## 要做什么
1. `orch.py`：
   - 读分道的地方（搜 `lanes`、`[settings.lanes]` 的读取）：若 agents.toml 有 `[roles]` 且 `[settings] lanes_follow_roles` 不是 `false`，用 `roles.derive_lanes(roles.load_roles(cfg))` 作为默认分道；用户手写的 `[settings.lanes]` 里有的道仍然优先。
   - `GET /api/roles?project=<id>` → `{"roles": {...}, "agents": [{"name", "label", "installed"}], "lanes_follow_roles": bool}`。
   - `POST /api/roles`（X-Orch 头校验，照 `/api/settings` 的写法）体 `{"project", "roles", "sync_lanes": bool}`：`validate_roles` 有错回 400 + 中文错误；否则 `write_roles`，再 `sync_instruction_files`（labels 取 agents.toml 里各 agent 的 `label`），回 `{"ok": true, "files": [...]}`。
   - `GET /api/runs` 的返回加 `roles` 字段。
2. 新建 `ui/js/roles.js`、`ui/css/roles.css`，在 `ui/index.html` 里引入：
   - 设置弹窗新分页「成员与分工」：五行（总指挥、副指挥、执行·优先、执行·后备、审查），每行一个下拉（已安装的 agent；副指挥多一个「不设」）；「分道随分工自动更新」勾选（默认勾）；按钮「应用新分工」；成功 Toast 原样用 §9。
   - 点立绘名牌上的职位标签：就地弹一个小浮层改这个人的职位（选一个位置；原来占这个位置的人和他互换），确认后同样调 `POST /api/roles`。
   - 保存后立绘名牌职位文字、协作流转图的中心节点即时更新（从 `/api/runs` 的 `roles` 读）。
3. 测试 `tests/test_v07_roles_api.py`：两个接口的正常和出错情况，`/api/runs` 带 `roles`，分道跟随角色。

## 设计规范
- `design-ui`（表单、浮层、焦点）、`design-motion`（浮层进出 ≤ 200ms，减弱动效时纯淡变）。用现有 CSS 变量和弹窗样式。

## 不要做
- `orch.py` 只改上面列的三处（分道读取、两个新接口、`/api/runs` 加字段），别的地方不动（另一张单刚改完它的进程部分）。
- 不碰 `roles.py`（有 bug 写进回执）、`harness/`、`electron/`、`ui/js/harness.js`。
- 不改 §9 文案。

## 验收标准
- [ ] `python -m unittest discover -s tests -p "test_v07_roles*.py"` 全部通过
- [ ] 全部测试除 `test_audio`、`test_demo` 和未完成的 `test_v07_*` 外不退步

## 相关文件
- `roles.py`、`plans/2026-12-06-v07-spec.md` §8 §9
- `orch.py`：搜 `/api/settings`（写接口的现成写法）、`lanes`
