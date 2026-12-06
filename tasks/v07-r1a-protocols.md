# 派活单：调研 Codex app-server 和 Antigravity ACP 的对话协议

类型：调研
档位：中（要在本机实测命令并读协议定义，但不写产品代码）

## 背景
orch 0.7 要在界面里直接和每个 AI 对话（规范 `plans/2026-12-06-v07-spec.md` §6.2~§6.4）。Claude 的协议已经实现（`chat.py`）。这张单查清 Codex 和 Gemini（agy）的全双工协议，供写驱动的人照着实现。

## 要做什么
本机已装 `codex`（0.172）和 `agy`。**只读调研 + 本机实测**，结论写成一份备忘 `research/v07-protocols-codex-agy.md`：
1. **`codex app-server`**
   - 用 `codex app-server generate-json-schema --out <临时目录>`（或 `generate-ts`）导出协议定义，读懂后写：怎么启动（stdio 参数）、初始化握手、开新会话 / 继续上次会话、发一条用户消息、流式文字增量、工具调用（命令执行、改文件）、**审批请求和回复的消息格式**、打断当前回合、回合结束、错误。
   - 每种消息给一个真实的 JSON 例子（从 schema 构造，字段名要和 schema 一致）。
   - 写清对应 §6.3 的参数：逐条确认时用哪个 approvalPolicy / sandbox；完全权限时用哪个。
   - 实测：起一个 app-server 进程，做完握手、发一句「只回复 OK，不要调用任何工具」，记录收到的消息序列（去掉账号信息）。
2. **`agy acp`**（Agent Client Protocol）
   - `agy acp --help` 看参数；查 ACP 规范（agentclientprotocol.com 或 GitHub `zed-industries/agent-client-protocol`）里 `initialize`、`session/new`、`session/load`、`session/prompt`、`session/update`、`session/request_permission`、`session/cancel` 的格式。
   - 实测：起 `agy acp`，握手、新建会话、发一句「只回复 OK」，记录消息序列。
   - 写清权限请求里有哪些选项（allow_once / allow_always / reject 之类），怎么映射到 §6.3 的「允许一次 / 允许这次对话 / 拒绝」。
   - 完全权限：`--dangerously-skip-permissions` 在 acp 模式下是否生效。
3. 两者各写一段「回合模式降级」：`codex exec --json` + `codex exec resume --last --json`、`agy -p --input-format stream-json --output-format stream-json` 的事件格式和一个例子。

## 不要做
- 不改仓库里任何代码和配置，只新增 `research/v07-protocols-codex-agy.md`。
- 实测只发「只回复 OK」这类不调用工具的消息，不要让 AI 改文件或跑命令。
- 备忘里不要出现 API key、token、账号邮箱。

## 验收标准
- [ ] `research/v07-protocols-codex-agy.md` 存在，覆盖上面 1~3 的每一项；每种消息有 JSON 例子
- [ ] 回执 notes 写明哪些是实测确认的、哪些只来自文档

## 相关文件
- `chat.py`（Claude 驱动的现成写法，可参考它的结构）
- `plans/2026-12-06-v07-spec.md` §6
