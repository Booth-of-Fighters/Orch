# 派活单：调研 DeepSeek Harness 的对话协议和四家的完全权限参数

类型：调研
档位：中（本机实测命令，写备忘，不写产品代码）

## 背景
orch 0.7 要在界面里直接和每个 AI 对话，并支持「逐条确认 / 完全权限」两档（规范 `plans/2026-12-06-v07-spec.md` §6.3、§6.4）。这张单查清 DeepSeek（dsh）怎么对话，以及四个 CLI 的完全权限参数。

## 要做什么
结论写成 `research/v07-protocols-dsh-permissions.md`：
1. **dsh 对话**
   - `dsh --profile headless --help`、`dsh --profile web --help`、`dsh --profile tui --help` 的关键参数。
   - 实测 `dsh --profile headless --json "只回复 OK，不要调用任何工具"`：记录输出的每种事件（逐行 NDJSON），说明哪一种是文字增量、工具调用、结果、错误，哪个字段是 session id。
   - 用上一步的 session id 再发一句 `--session-id <id> "再回复一次 OK"`，确认能接着上次对话。
   - 有没有能常驻、多轮对话、带审批的模式（例如 `dsh --profile web` 起的本地服务有没有 HTTP / WebSocket 接口能发消息、收事件、回答审批）。有的话写出接口；没有就写「只能回合模式」。
   - `--approval-policy ask` 在 headless 下遇到需要审批的工具时会怎样（等待？直接拒绝？）——读文档或用 `--dump-config` 看配置推断，**不要**真的让它执行写操作。
   - `--permission-mode` 有哪些 preset（`dsh --profile headless --dump-config` 里找），哪个是「工作区可写」、哪个是完全权限。
2. **四家完全权限参数**（只看 `--help` 和文档，不实际开完全权限执行任务）
   - Claude Code：`--permission-mode` 的取值，`bypassPermissions` 是否需要额外确认参数。
   - Codex：`codex exec` 的 `--dangerously-bypass-approvals-and-sandbox`、`-s danger-full-access`、`-a never` 的区别。
   - agy：`--dangerously-skip-permissions`、`--mode` 的取值。
   - dsh：上面查到的 preset + `--approval-policy never`。
   - 每家写一行「逐条确认时的参数」「完全权限时的参数」。

## 不要做
- 不改仓库里任何代码和配置，只新增 `research/v07-protocols-dsh-permissions.md`。
- 实测只发「只回复 OK」这类消息；不开完全权限去执行任何任务。
- 备忘里不要出现 API key、token、账号信息。

## 验收标准
- [ ] 备忘存在，覆盖 1、2 的每一项；事件格式有真实例子
- [ ] 回执 notes 写明哪些是实测确认的、哪些只来自文档

## 相关文件
- `dsh-headless.patch.yml`（orch 现在调用 dsh 时叠加的配置）
- `agents.toml` 里 `[agents.deepseek]` 的 cmd
