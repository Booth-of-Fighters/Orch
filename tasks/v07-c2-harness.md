# 派活单：Harness 会话驱动（四个 AI）+ 权限三档 + 会话池

类型：复杂
档位：重（四种协议、并发状态机、权限安全边界）

## 背景
0.7 在界面里直接和四个 AI 对话。规范 `plans/2026-12-06-v07-spec.md` §6 全部（驱动接口、统一事件、权限、协议、会话池）。协议细节以调研备忘为准：`research/v07-protocols-codex-agy.md`（Codex app-server、agy ACP）和 `research/v07-protocols-dsh-permissions.md`（dsh 和四家的完全权限参数）。

## 要做什么
1. `harness/base.py`：`Session` 基类（§6.1 的方法）、事件序列和 `events_since`（照 `chat.py` 的 `_emit` / `events_since` 写法）、`PermissionRules`（§6.3 代码块，规则细节按 §6.3 原文）、`.orch/harness/<agent>.jsonl` 追加记录和重启后重放最近 2000 条。
2. `harness/claude.py`：把 `chat.py` 的 `ChatSession` 搬过来改成 `ClaudeSession`：
   - `decide(request_id, decision, message, answers)`，`decision` 取 `deny` / `allow_once` / `allow_session`；`allow_session` 时记规则；之后 `can_use_tool` 命中规则就直接回 allow 并发 `approval_auto`，不发 `approval`。
   - `permission="full"` 时启动参数加 `--permission-mode bypassPermissions`；`ask` 时不加任何放宽权限的参数。
   - `send(text, mode)`：`queue` 时如果正在回应就先存着，等 `result` 后自动发并发 `queued` 事件；`interrupt` 先发打断再发新消息。
   - 保留 `chat.py` 里的代理修正、`--continue` 失败自动开新会话、stderr 尾巴报错这些行为。
3. `harness/codex.py`：优先 `codex app-server`（备忘里的握手、会话、消息、审批），审批映射到 `approval` 事件、三档决定映射回 app-server 的回复；握手失败降级 `codex exec --json`（每条消息一个进程，`exec resume --last` 接上次），`protocol="turn"`。
4. `harness/agy.py`：优先 `agy acp`；`session/request_permission` 映射三档；降级 `agy -p --input-format stream-json --output-format stream-json`。
5. `harness/dsh.py`：优先 `dsh --profile sdk`（备忘 §1.4.2，带 `approval/request` 审批，映射三档）；降级回合模式时每条消息起一次 `dsh --profile headless --json --session-id <id>`（第一次没有 id，从事件里取），带 orch 的 `dsh-headless.patch.yml`（`--patch`，路径用 `orch.resource_path`）。
6. 每个驱动：完全权限参数按备忘第 2 节（Claude 完全权限用 `--permission-mode bypassPermissions --dangerously-skip-permissions`）；子进程用 `procs.spawn`（它会处理 dsh 这类需要额外环境变量的垫片；自己拼命令时用 `procs.resolve_launch` + `procs.launch_env`，不要用 `resolve_command`）（`procs.py` 由另一张单写，接口见规范 §5.2；测试会传入假的 `spawn`）；事件格式统一成 §6.2。
7. `harness/pool.py`：`SessionPool`（§6.1 代码块和后面的行为说明）。权限持久化不在这里做（运行时负责存 state），`set_permission` 只改内存并重启会话。
8. `harness/__init__.py`：`DRIVERS = {"claude": ClaudeSession, "codex": CodexSession, "gemini": AgySession, "deepseek": DshSession}`，以及 `make_session(project_id, agent, root, permission, agent_cfg)`：按 agents.toml 里该 agent 的 `cmd[0]`（claude / codex / agy / dsh）选驱动，不按名字硬编码。
9. 每个驱动写假进程测试 `tests/test_v07_harness_<agent>.py`（照 `tests/test_v07_harness.py` 的 `FakeClaude` 写法）：握手、流式文字、一次审批走完三档、打断、降级。
10. 让 `tests/test_v07_harness.py` 全部通过。`chat.py` 和 `tests/test_chat.py` 先不删（后面的迁移单删），但 `harness/claude.py` 不能 import `chat`。

## 接口（必须严格遵守）
规范 §6.1（类和构造签名、`SessionPool`）、§6.2（事件名和字段）、§6.3（`PermissionRules`、三档语义、完全权限默认关）。

## 不要做
- 不碰 `orch.py`、`procs.py`、`runtime_bridge.py`、`electron/`、`ui/`、`roles.py`。
- 永远不替用户回答确认：只有 `decide()` 和「允许这次对话」规则能放行；规则不覆盖带 `&&`、`||`、`;`、`|` 的命令。
- 回合模式下没有逐条确认时，`ask` 档只用该 CLI 的只读 / 工作区可写沙箱，不能偷偷给完全权限。

## 验收标准
- [ ] `python -m unittest discover -s tests -p "test_v07_harness*.py"` 全部通过
- [ ] 实机冒烟（回执里贴结果）：对四个 AI 各起一个会话，发「只回复 OK，不要调用任何工具」，收到 `assistant` 和 `result` 事件；Claude 再发一句会触发只读工具的话，走一次「允许这次对话」
- [ ] 回执写清每个 AI 实际用的是全双工还是回合模式

## 相关文件
- `chat.py`、`tests/test_chat.py`（现成的 Claude 写法和假进程测试）
- `research/v07-protocols-codex-agy.md`、`research/v07-protocols-dsh-permissions.md`
- `plans/2026-12-06-v07-spec.md` §6
