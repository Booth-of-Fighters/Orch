# 派活单：角色配置模块 roles.py

类型：简单
档位：中（接口写死了，按测试实现；要处理 TOML 文本的局部改写）

## 背景
0.7 让总指挥、副指挥、执行优先、执行后备、审查五个位置都能换人。规范 `plans/2026-12-06-v07-spec.md` §8 写了全部接口和行为。

## 要做什么
1. 新建 `roles.py`，按 §8 实现 `ROLE_KEYS`、`DEFAULT_ROLES`、`load_roles`、`validate_roles`、`derive_lanes`、`write_roles`、`instruction_file`、`render_workflow_section`、`sync_instruction_files`。只用标准库（`tomllib` 读；写入用文本局部替换，不引入 toml 写库）。
2. `render_workflow_section`：从 `orch.py` 里的 `CLAUDE_SECTION` 常量（搜 `CLAUDE_SECTION =`）复制一份文本到 `roles.py`，把写死的「Claude（总指挥）」「Gemini（副指挥）」「ChatGPT / Codex（执行·优先）」「DeepSeek」等称呼换成按 `roles` + `labels` 填的占位符。结构和其余措辞不变。不要改 `orch.py` 里的原常量。
3. `write_roles`：
   - `[roles]` 段存在就只替换这一段（到下一个 `[` 开头的表头或文件末尾为止），不存在就在文件末尾追加（前面空一行）。
   - `sync_lanes=True` 时同样处理 `[settings.lanes]` 段。
   - 其余文本逐字节不变；写完用 `tomllib.loads` 自检能解析。
4. 让 `tests/test_v07_roles.py` 全部通过。

## 接口（必须严格遵守）
见规范 §8 的代码块，函数名、参数、返回值一字不改。

## 不要做
- 只新增 `roles.py`。不改 `orch.py`、`tests/test_v07_roles.py` 和其他文件（`orch.py` 的挂钩由后面的单接）。
- 不引入第三方库。

## 验收标准
- [ ] `python -m unittest discover -s tests -p "test_v07_roles.py"` 全部通过

## 相关文件
- `plans/2026-12-06-v07-spec.md` §8
- `orch.py`：只读 `CLAUDE_SECTION`
- `tests/test_v07_roles.py`
