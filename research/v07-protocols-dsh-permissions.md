# dsh 对话协议 与 四家 CLI 完全权限参数

- 日期：2026-12-06
- 对应派活单：`tasks/v07-r1b-dsh-permissions.md`（规范 `plans/2026-12-06-v07-spec.md` §6.3、§6.4）
- 环境：Windows 11，DeepSeek Harness **0.2.2-rc.5**，Claude Code **2.1.331**，Codex CLI **0.172.0**，agy **1.5.25**
- 证据标记：**[实测]** = 本机真跑过；**[文档]** = 读随发行版打包的包 README / `--help`；**[推断]** = 由配置或行为推出来，未单独验证

> 测试方式：把 `DSH_HOME` 指到工作区下一个临时目录（复制 `profiles/headless`、`profiles/web` 的配置），所有会话和 cordis 重写都落在临时目录，没有改真实的 `~/.dsh/profiles`，也没有改仓库代码。跑完临时目录已删除。
> 每次 dsh 启动都会重写 `$DSH_HOME/profiles/<name>/cordis.yml`；如果 `DSH_HOME` 不可写，启动会直接 EPERM。orch 调 dsh 时要保证这个目录可写。

---

## 1. dsh 对话

### 1.1 各 profile 的关键参数

dsh 启动器本身只负责选 profile、叠加 patch：

```
dsh [--profile] <name> [options] [app-args...]
  --profile <name>               $DSH_HOME/profiles 下的 profile
  --patch <path>                 额外 patch 层（可重复）
  --dump-config                  打印组合后的配置树后退出
  --from-default-profile <name>  用随发行版模板重建自定义 profile
```

本机随发行版带的 profile：`desktop`、`headless`、`web`、`sdk`。**没有 `tui`**：

```
$ dsh --profile tui --help
Error: dsh: profile "tui" does not exist; create it with 'dsh plugin --profile tui add <package>'
```

#### headless（`dsh --profile headless --help`）[实测]

```
Usage: dsh --profile headless [options] [task...]
  task                       任务文本；多个词用空格拼，`-` 读 stdin
  --json                     输出按行 JSON 运行事件（替代最终消息）
  --session-id <id>          沿用这个 id 的持久化 Session；未知 id 直接报错
  --permission-mode <preset> 本次任务选一个权限预设（恢复会话时也生效）
  --approval-policy <policy> 选完预设后再定审批行为："ask" | "never"
  --add-dir <path>           workspace-write 下额外可写目录（可重复）
  -h, --help
```

- 不带 `--json`：stdout 只有最终答案，推理增量写 stderr（`dsh: reasoning:` 段）。[文档]
- 退出码：只有最后一轮 `turn/end` 是 `completed` 才是 0；error / aborted / 没有轮次都是 1。[文档 + 实测]

#### web（`dsh --profile web --help`）[实测]

```
Usage: dsh --profile web [options]
  --host <host>                  绑一个具体本机 IPv4/IPv6；拒绝通配地址
  --no-open                      不自动开浏览器
  --port <port>                  监听端口；0 让系统分配
  --public-url <url>             对外公告的 HTTP(S) 根（不授予信任）
  --trusted-host <authority...>  额外允许的 authority（可重复）
  --tls-cert/--tls-key           直接提供 HTTPS
  -h, --help
```

- 默认只监听 loopback；文档写默认端口 3080。[文档]
- 启动后打印带一次性 `?token=...` 的 URL，并默认打开浏览器。[文档]

#### sdk（`dsh --profile sdk --help`）[实测]

```
Usage: dsh --profile sdk [options]
  -h, --help
Example: dsh --profile sdk     serve one SDK runtime until its client disconnects
```

这是随发行版带的 **stdio JSON-RPC 2.0 服务**，常驻、多轮、带审批。详见 1.4.2。

### 1.2 `--json` 的事件格式（逐行 NDJSON）[实测]

命令：

```
dsh --profile headless --json "只回复 OK，不要调用任何工具"
```

真实输出（成功，exit 0）：

```json
{"type":"session","sessionId":"session-39930286-551c-4b88-8037-4e6998b03273","cwd":"C:\\Users\\zhang\\Desktop\\agent-workflow"}
{"type":"status","phase":"turn_start","turn":1}
{"type":"status","phase":"step_start","turn":1,"step":1}
{"type":"thinking","text":""}
{"type":"text","text":"OK"}
{"type":"status","phase":"step_end","turn":1,"step":1,"usage":{"inputTokens":4648,"outputTokens":2,"cacheReadTokens":5888,"cacheWriteTokens":0,"totalTokens":10538}}
{"type":"status","phase":"turn_end","turn":1,"reason":{"kind":"completed"}}
{"type":"final","sessionId":"session-39930286-551c-4b88-8037-4e6998b03273","reason":{"kind":"completed"},"text":"OK"}
```

工具调用（真实，节选；`read` 工具）：

```json
{"type":"tool_call","callId":"call_00_ET_uSGhQIIpX8T9Q55cdn9T3636","tool":"read","input":{"file_path":"dsh-headless.patch.yml","limit":3}}
{"type":"tool_result","callId":"call_00_ET_uSGhQIIpX8T9Q55cdn9T3636","status":"completed","result":"<path>…</path>\n<content>…</content>"}
```

模型报错（真实：这一轮请求被上游拒绝，exit 1）：

```json
{"type":"status","phase":"turn_end","turn":1,"reason":{"kind":"error","error":{"message":"(上游错误信息)","code":"AUTH","status":401}}}
{"type":"final","sessionId":"session-2ebaaa0e-2d2f-4193-b2fd-cc5913b7a636","reason":{"kind":"error","error":{"message":"(同上)","code":"AUTH","status":401}},"text":""}
```

runner 级错误（真实：`--session-id` 指向不存在的会话，exit 1，没有 `final`）：

```json
{"type":"error","message":"session \"session-00000000-0000-0000-0000-000000000000\" does not exist; omit --session-id to start a new Session"}
```

事件词汇：

| type | 字段 | 含义 |
|---|---|---|
| `session` | `sessionId`, `cwd` | 流的第一条，带本次运行的 session id |
| `status` | `phase`: `turn_start` / `step_start` / `step_end` / `turn_end`；`turn`、`step`、`usage`、`reason` | 生命周期。`step_end.usage` 是这一步的 token 统计 |
| `thinking` | `text` | 已提交的推理内容；可能为空串。**不是逐 token** |
| `text` | `text` | 已提交的 assistant 文字。**不是逐 token** |
| `tool_call` | `callId`, `tool`, `input` | 模型发起工具调用 |
| `tool_result` | `callId`, `status`, `result` 或 `error{name,code,reason?}` | 工具返回；`completed` 只表示工具跑完，不保证 shell 里命令的退出码是 0 |
| `error` | `message` | runner 在轮次之外失败；后面没有 `final` |
| `final` | `sessionId`, `reason`, `text` | 流最后一条；`text` 是完整最终答案 |

要点（会影响 orch 的 UI 设计）：

- **`text`/`thinking` 不是流式增量**。headless README 明确写：它们只从已提交的 assistant 消息投影，在步骤提交时一次性到达；默认模式下的 stderr 推理才是实时文本通道。做“打字机”效果不能靠 `--json` 的 `text`。
- `session id`：开头 `session` 事件的 `sessionId`；`final` 里也带一份。别从 stderr 解析。
- `final.reason` 是最后一轮的终止原因：`{"kind":"completed"}` 或 `{"kind":"error","error":{...}}`；没有终止事件时可能是 `null`。
- 除 `final` 外，每个字符串/对象键最多 8 KiB，单行最多 32 KiB，超了带 `truncated`。`final` 不限长。[文档]
- 判定运行成功：进程退出码 0 **且** `final.reason.kind === "completed"`。[文档]

### 1.3 用 `--session-id` 接着上次对话 [实测]

第一条命令拿到 `session-39930286-551c-4b88-8037-4e6998b03273`，第二条：

```
dsh --profile headless --session-id session-39930286-551c-4b88-8037-4e6998b03273 --json "再回复一次 OK"
```

真实输出（同一 id，`turn` 变成 2，`cacheReadTokens` 变大，说明历史被带上了）：

```json
{"type":"session","sessionId":"session-39930286-551c-4b88-8037-4e6998b03273","cwd":"…"}
{"type":"status","phase":"turn_start","turn":2}
{"type":"status","phase":"step_start","turn":2,"step":1}
{"type":"thinking","text":""}
{"type":"text","text":"OK"}
{"type":"status","phase":"step_end","turn":2,"step":1,"usage":{"inputTokens":178,"outputTokens":2,"cacheReadTokens":10368,"cacheWriteTokens":0,"totalTokens":10548}}
{"type":"status","phase":"turn_end","turn":2,"reason":{"kind":"completed"}}
{"type":"final","sessionId":"session-39930286-551c-4b88-8037-4e6998b03273","reason":{"kind":"completed"},"text":"OK"}
```

沿用会话的限制：[文档]

- 必须是同一工作目录、同一权限预设；子 agent 会话、没记录 cwd 的会话、preset 记录坏掉的会话都拒绝。
- 本进程里已有存活的 Agent 持有该 id 会拒绝（拿不到独占运行区间）。
- 需要组合 `sessionPersistence` 与 `sessionQuery`；headless 自带。

### 1.4 常驻、多轮、带审批的模式

**headless：只能回合模式。** 一次进程只跑一个任务，没有实时审批响应通道。[文档]
- `--approval-policy ask`：请求会交给审批 responder；headless 没组合 responder，结果按 `unavailable` **拒绝**（fail closed），不会挂起等人。[文档 + 配置]
- `--approval-policy never`：在分发前确定性拒绝，不弹任何东西。[文档]
- 多轮只能拆成多次 `--session-id` 调用，每轮一个进程。

#### 1.4.1 web：常驻、多轮、有 HTTP + WebSocket 接口 [文档，未实跑接口]

web profile 起一个本地 HTTP 服务，浏览器通过 Remote RPC 与 Host 通信：

- 启动：`dsh --profile web --no-open --port <n>`；默认只监听 loopback，默认端口 3080。
- 认证：
  - 浏览器打开 `GET /?token=<启动token>`：校验后写签名 cookie，302 到干净的 `./`。
  - 纯 API 客户端：`GET /connect?token=<启动token>&interactions=answer|none`，返回 302、API cookie 和 Mux 目标地址；`interactions` 默认 `none`，要参与事件/审批必须 `answer`。
  - 之后所有 HTTP 与 WebSocket 都要求这个 cookie；Host/Origin 栅栏不过返回 403，没认证返回 401。
- 一元 RPC：**HTTP POST `/api`**（JSON 信封；结果里有二进制时用 multipart，metadata 里是 RPC 响应信封 + 附件表）。
- 流与事件：**WebSocket `/api/remote.mux`**；逻辑流 `$events` 的第一帧是 `{"type":"ready","clientId":…,"host":{"home":…}}`，之后推 Host 事件；客户端的上行帧走同一条逻辑流。
- 审批：浏览器审批 UI 走的是 **agent-scoped Remote Event waterfall**（Host 发事件 → 浏览器回结果，结果经 HTTP 一元调用送回），没有看到独立的“POST /approval”这类简单接口。orch 要想通过 web 替人点“允许”，得实现这套 UI 协议，成本高。
- 结论：web 适合“人用浏览器”，不适合 orch 直接当聊天/审批后端。

#### 1.4.2 sdk：最适合 orch 的常驻方案 [实测]

`dsh --profile sdk` 是 stdio 上的 **NDJSON 帧、JSON-RPC 2.0** 服务：常驻、多会话、多轮、可回答审批，stdout 只放协议帧。

方法表 [文档]：

| 方向 | 方法 | 载荷 |
|---|---|---|
| client→server | `initialize` | `{cwd, provider, model, reasoningEffort?, maxTokens?, approvalRequests?, capabilities?:{userQuestions?}}` |
| client→server | `session/prompt` | `{sessionId, contentBlocks}` → 立即回 `{messageId}`（入队回执，不是模型结果） |
| client→server | `session/query` | `{sessionId, contentBlocks}`；支持 `/compact`、`/permission <preset>`、`/plan`、`/goal` 等原生命令 |
| client→server | `session/resume` | `{sessionId}` → `{}` |
| client→server | `session/wait` | `{sessionId}`；等根 Agent 空闲、后代工作结束 → `{}` |
| client→server | `session/working-directory/get` / `set` | `{sessionId[,path]}` → `{cwd}` |
| client→server | `shutdown` | `{}`，然后进程退出 |
| server→client | `approval/request` | `{sessionId, toolName, callId?, reason?}`，客户端回 `{outcome:"allowed-once"|"rejected"|"cancelled"}` |
| server→client | `session.event` | 每个持久会话事件（`turn/start`、`step/start`、`assistant/message`、`turn/end`…） |
| server→client | `session.status` | `running` / `idle` |
| server→client | `session.query.completed` | `{sessionId, commandId, finalResponse, finishReason}` |
| server→client | `user-question/ask` | 启用 `capabilities.userQuestions` 后才有 |

- 审批：`initialize.approvalRequests: true` 才会把内部审批变成服务端到客户端的 `approval/request`。只接受 `allowed-once`（单次）、`rejected`、`cancelled`；客户端不答、断线或 shutdown 都会按拒绝放行处理。等待模型期间客户端必须继续读并回答请求。[文档]
- sdk profile 默认模型路由是 `deepseek-official`（API key）；要用账号路由，在 `initialize.provider` 里显式传 `deepseek-account`。[文档 + 配置]
- 已实测的握手：

```json
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"cwd":"C:\\Users\\zhang\\Desktop\\agent-workflow","provider":"deepseek-account","model":"deepseek-flash","reasoningEffort":"low","approvalRequests":true}}
→ {"jsonrpc":"2.0","id":1,"result":{"serverInfo":{"name":"deepseek-harness-sdk-runtime","version":"0.0.1"}}}
```

- 已实测的一轮对话（真实事件，节选）：

```json
{"jsonrpc":"2.0","method":"session.event","params":{"sessionId":"session-1111…","event":{"type":"permission/preset","seq":0,"data":{"preset":"workspace-write"}}}}
{"jsonrpc":"2.0","method":"session.event","params":{"sessionId":"session-1111…","event":{"type":"approval/policy","seq":2,"data":{"policy":"ask"}}}}
{"jsonrpc":"2.0","method":"session.event","params":{"sessionId":"session-1111…","event":{"type":"turn/start","seq":4,"data":{"turn":1}}}}
{"jsonrpc":"2.0","id":2,"result":{"messageId":"1c307381-65a8-4d34-ac44-66d0f1703731"}}
{"jsonrpc":"2.0","method":"session.event","params":{"sessionId":"session-1111…","event":{"type":"assistant/message","seq":17,"data":{"turn":1,"step":1,"message":{"role":"assistant","content":[{"type":"reasoning","text":""},{"type":"text","text":"OK"}]}}}}}
{"jsonrpc":"2.0","method":"session.event","params":{"sessionId":"session-1111…","event":{"type":"turn/end","seq":19,"data":{"turn":1,"reason":{"kind":"completed"}}}}}
{"jsonrpc":"2.0","method":"session.status","params":{"sessionId":"session-1111…","status":"idle"}}
{"jsonrpc":"2.0","id":3,"result":{}}   // session/wait
{"jsonrpc":"2.0","id":4,"result":{}}   // shutdown，随后 exit 0
```

- `initialize` 必须带 `cwd`；漏了会报 `The "paths[0]" argument must be of type string. Received undefined`（实测）。[实测]
- stdout 只能有协议帧，诊断走 stderr；组合里不要挂 stdout logger。[文档]
- 这是 orch 0.7 想要“逐条确认 / 完全权限”时最合适的入口：审批用 `approval/request` 明着问，不用猜。

### 1.5 `--approval-policy ask` 在 headless 下的实际行为

结论：**不会等，直接拒绝这一次工具调用。**

依据：

- `dsh-user-approval` 文档：`ask` 把每个请求交给已组合的 responder；没有最终 responder、responder 抛错或返回非法值时，请求结算为 `unavailable`，操作以拒绝方式关闭。`never` 在分发之前就确定性拒绝。
- `dsh-headless` 文档：headless 没有实时审批响应通道；Auto review 一节写“Headless 没有实时审批响应通道”。
- `--dump-config` 的 headless 树里只有 `approval`（`@deepseek-ai/dsh-user-approval`）本身，没有浏览器/终端 responder 行；web 的 responder 来自 UI，sdk 的来自 `approvalRequests`。
- 所以 `ask` 下模型会收到一个“被拒绝”的工具结果，然后继续；进程不会卡住。

**没有真的让它执行写操作来验证拒绝路径**（派活单要求）。这一条是文档 + 配置推断，标 [文档+推断]。

### 1.6 `--permission-mode` 的 preset [实测 dump-config]

`dsh --profile headless --dump-config` 里的 `permission` 行：

```yaml
- id: permission
  name: '@deepseek-ai/dsh-permission-presets'
  config:
    presets:
      read-only:
        sandbox: read-only
        approval: ask
      workspace-write:
        sandbox: workspace-write
        approval: ask
      danger-full-access:
        sandbox: danger-full-access
        approval: never
```

- `read-only`：文件系统只读，审批 ask。
- `workspace-write`：只能写工作区（`--add-dir` 可加额外目录），审批 ask；这是**默认**。
- `danger-full-access`：沙箱关掉，审批 never；这就是“完全权限”预设。
- `auto` 是保留名，只有挂载 Auto review integration 时才出现；`custom` 是推导出来的非预设组合，不能选。[文档]
- 环境变量 `DSH_PERMISSION_MODE` 会同时决定默认沙箱模式和默认审批策略：

```yaml
mode: !!js process.env.DSH_PERMISSION_MODE ?? 'workspace-write'
policy: !!js (process.env.DSH_PERMISSION_MODE ?? 'workspace-write') === 'danger-full-access' ? 'never' : 'ask'
```

- `--permission-mode` 只改本次任务（恢复会话时同样生效），不写回 profile 或用户设置；`--approval-policy` 在预设之后生效。[文档]
- 组合写法：
  - 逐条确认：`--permission-mode workspace-write --approval-policy ask`（要有 responder；headless 没有）
  - 不弹审批但仍沙箱：`--permission-mode workspace-write --approval-policy never`
  - 完全权限：`--permission-mode danger-full-access`（已含 never）

---

## 2. 四家 CLI 的完全权限参数

> 只看了 `--help` 和随发行版文档，没有用完全权限跑任何任务。

### 2.1 Claude Code 2.1.331

`--permission-mode` 取值 [实测 help]：

`acceptEdits`、`auto`、`bypassPermissions`、`manual`、`dontAsk`、`plan`

- **逐条确认**：默认（不传 `--permission-mode`，或 `manual`）会问；`-p` 打印模式默认 `--permission-prompts host`，由宿主/`--permission-prompt-tool` 回答；`none` 表示没人回答，凡是要问的都自动拒绝。
- **完全权限**：`--permission-mode bypassPermissions` **还要**加 `--dangerously-skip-permissions`（或 `--allow-dangerously-skip-permissions`：只是把“允许绕过”作为可选项打开，并不默认启用）。单独 `--dangerously-skip-permissions` 也直接绕过所有检查。
- 帮助原话：`--dangerously-skip-permissions  Bypass all permission checks. Recommended only for sandboxes with no internet access.`
- 另有 `--allowedTools` / `--disallowedTools` 做细粒度白/黑名单。
- [推断] `bypassPermissions` 需要额外确认参数这一点来自帮助里两个 bypass 开关的措辞，没有实际拿它跑任务验证。

### 2.2 Codex CLI 0.172.0

三个旋钮是分开的 [实测 help]：

- `-s, --sandbox <read-only|workspace-write|danger-full-access>`：只选沙箱策略。
- `-a, --ask-for-approval <on-request|never>`：只选审批策略；**这是顶层选项，不能写在 `exec` 后面**（实测 `codex exec -a never` 报 `unexpected argument '-a'`，要写成 `codex -a never exec …`）。
- `--dangerously-bypass-approvals-and-sandbox`：一次性把审批和沙箱都关掉（EXTREMELY DANGEROUS，只给外部已隔离的环境）。

区别：

| 写法 | 沙箱 | 还会不会问人 |
|---|---|---|
| `codex exec -s danger-full-access` | 关 | 按 `-a` / 配置里的 approval policy，可能仍会问或拒 |
| `codex -a never exec …` | 按 `-s`（默认 workspace-write） | 不问；命令失败直接回给模型 |
| `codex exec --dangerously-bypass-approvals-and-sandbox` | 关 | 不问 |

- **逐条确认**：`codex -a on-request exec …`（让模型自己决定何时问）；`exec` 子命令没有自己的 `-a`。
- **完全权限**：`codex exec --dangerously-bypass-approvals-and-sandbox`，或 `codex -a never exec -s danger-full-access`。
- `codex exec --json` 也是 JSONL 事件；`exec resume` / `exec fork` 可接会话。

### 2.3 agy (Antigravity CLI) 1.5.25

- `--mode <accept-edits|auto|plan>`：执行模式，不是权限开关。
- `--dangerously-skip-permissions`：自动批准所有工具权限请求，不弹提示。
- `--sandbox`：开终端限制（沙箱）。
- `-p/--print`、`--output-format text|json|stream-json`、`--input-format text|stream-json`（stream-json 是逐行 NDJSON，一行一轮）、`--continue`、`--conversation <id>`。
- 子命令里还有 `agy acp`（Agent Client Protocol stdio server）。

| | 参数 |
|---|---|
| 逐条确认 | 默认（不加 `--dangerously-skip-permissions`）；打印模式下的交互审批行为未验证 |
| 完全权限 | `--dangerously-skip-permissions`（必要时再加 `--mode auto`） |

### 2.4 dsh 0.2.2-rc.5

| | 参数 |
|---|---|
| 逐条确认 | `--permission-mode workspace-write --approval-policy ask`（headless 没有 responder，会按拒绝处理；web/sdk 才能真的问） |
| 完全权限 | `--permission-mode danger-full-access`（预设已带 `approval: never`）；或 `--permission-mode danger-full-access --approval-policy never` |

- 只想“不问、但还关在沙箱里”：`--permission-mode workspace-write --approval-policy never`。
- sdk profile 的审批走 JSON-RPC `approval/request`，不要用 CLI 的两个 flag 去推。

### 2.5 一行总结

| CLI | 逐条确认 | 完全权限 |
|---|---|---|
| Claude Code | 默认 / `--permission-mode manual`；`-p` 下 `--permission-prompts none` 是“无人回答就拒” | `--permission-mode bypassPermissions --dangerously-skip-permissions` |
| Codex | `codex -a on-request exec …` | `codex exec --dangerously-bypass-approvals-and-sandbox` 或 `codex -a never exec -s danger-full-access` |
| agy | 默认 | `--dangerously-skip-permissions` |
| dsh | `--permission-mode workspace-write --approval-policy ask` | `--permission-mode danger-full-access` |

---

## 3. 对 orch 0.7 的建议

1. **对话 + 审批**：用 `dsh --profile sdk` 的 stdio JSON-RPC。`initialize(approvalRequests:true)` → `session/prompt` → 读 `session.event` → 需要时回 `approval/request`。一个进程能一直养着，多会话靠 `sessionId` 区分，`session/wait` 等一轮结束。
2. **批量/一次性任务**：继续用 headless + `--json`；要连续追问就 `--session-id`，别为多轮把进程留着。
3. **事件解析**：先按 `type` 分派；把 `status.step_end.usage` 记下来做 token 统计；`text` 不是增量，UI 不要按 token 打字机处理（要实时只能读 stderr 的 reasoning，或者改用 sdk 的 `session.event`）。
4. **成功判定**：`exit code === 0 && final.reason.kind === "completed"`；`tool_result.status === "completed"` 不代表 shell 命令成功。
5. **完全权限**：orch 的“完全权限”档位在 dsh 上就传 `--permission-mode danger-full-access`；Codex 用 `--dangerously-bypass-approvals-and-sandbox`（注意 `-a` 是顶层选项）；Claude 用 `--permission-mode bypassPermissions --dangerously-skip-permissions`；agy 用 `--dangerously-skip-permissions`。
6. **不要**为了审批去接 web 的 UI Remote 协议；sdk 的 `approval/request` 是明面上的接口。

---

## 4. 没做到 / 不确定的

- `tui` profile 在本机版本不存在；没法测它的参数。
- web 的 HTTP/WS 接口是读打包 README 得来的，**没有起服务实际发请求**；审批 waterfall 的具体帧格式也没抓。orch 真要走 web 之前需要再实测一轮。
- headless `ask` 的拒绝路径是文档 + 配置推断，没有真的触发一次需要审批的工具调用。
- Claude Code 的 `bypassPermissions` 需要额外 flag 这一点来自帮助措辞，没有实际开完全权限验证。
- agy 的打印模式审批行为没验证；`--mode auto` 与 `--dangerously-skip-permissions` 的组合没测。
- 测试期间为了不让临时会话写进真实 home，`DSH_HOME` 指向了临时目录，测试完已删除；仓库代码和 `~/.dsh/profiles` 都没改。
