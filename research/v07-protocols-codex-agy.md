# orch 0.7 协议调研备忘：Codex `app-server` 与 Antigravity `agy acp`

> 调研日期：2026-12-06
> 本机实测版本：`codex-cli 0.172.0`、`agy 1.5.25`（Windows x64）
> 对应规范：`plans/2026-12-06-v07-spec.md` §6.1 ~ §6.4（参考 `chat.py` 的 Claude 驱动结构）

本文为 `harness/codex.py` 和 `harness/agy.py` 提供可直接照着实现的协议定义、字段映射、本机实测消息序列和关键踩坑点。每节均标明**实测确认**与**仅来自 schema / 官方文档**的边界。

---

## 1. Codex `app-server` 全双工协议

### 1.1 启动参数与传输层（实测确认 + schema 确认）

- **启动命令**：
  ```text
  codex app-server --stdio
  ```
  - `--stdio` 等价于 `--listen stdio://`（`--listen` 默认值就是 `stdio://`）。
  - 支持通过 `-c key=value`（TOML 解析）覆盖 `~/.codex/config.toml` 配置，也支持 `--enable <FEATURE>` / `--disable <FEATURE>`。
  - **注意**：`codex app-server` **不接受** `--dangerously-bypass-approvals-and-sandbox` CLI 参数（该参数只属于 `codex exec` / 顶层命令）；完全权限在 `thread/start` / `thread/resume` / `turn/start` 参数里传 `approvalPolicy: "never"` 与 `sandbox: "danger-full-access"`（详见 §1.3）。
- **线缆格式（JSON-RPC 2.0-lite over NDJSON）**：
  - 每行一条 UTF-8 JSON，换行符 `\n` 分隔；`stderr` 走诊断日志，不能混入解析。
  - **没有 `"jsonrpc": "2.0"` 字段**（经 `generate-json-schema` 的 `JSONRPCRequest.json` / `JSONRPCResponse.json` / `JSONRPCNotification.json` 及本机实测确认）：
    - Request：`{"id": 1, "method": "...", "params": {...}}`（`id` 为 `int64` 或 `string`）
    - Response（成功）：`{"id": 1, "result": {...}}`
    - Response（失败）：`{"id": 1, "error": {"code": -32600, "message": "...", "data": ...}}`
    - Notification：`{"method": "...", "params": {...}}`（服务端发出的通知在线上还会带一个额外的顶层字段 `"emittedAtMs": <int64>`，解析时忽略即可）
  - **双向 RPC**：不仅客户端向服务端发 Request（`ClientRequest`），服务端也会主动向客户端发 Request（`ServerRequest`，如审批请求、提问请求），客户端必须按相同 `id` 回 `JSONRPCResponse`。

### 1.2 协议消息全集与 JSON 示例

以下所有字段名均与 `codex app-server generate-ts` / `generate-json-schema`（`codex-cli 0.172.0`）逐字核对。

#### (1) 初始化握手（实测确认）

客户端先发 `initialize` 请求，收到成功响应后再发 `initialized` 通知（`ClientNotification` 唯一成员）：

```json
// Client → Server (Request)
{
  "id": 1,
  "method": "initialize",
  "params": {
    "clientInfo": {
      "name": "orch",
      "title": "Orch",
      "version": "0.7.0"
    },
    "capabilities": null
  }
}

// Server → Client (Response)
{
  "id": 1,
  "result": {
    "userAgent": "orch/0.172.0 (Windows 10.0.26300; x86_64) dumb (orch; 0.7.0)",
    "codexHome": "<CODEX_HOME>",
    "platformFamily": "windows",
    "platformOs": "windows"
  }
}

// Client → Server (Notification)
{
  "method": "initialized"
}
```

> `capabilities` 可选传 `{"experimentalApi": false, "requestAttestation": false, "optOutNotificationMethods": [...]}` 来抑制不需要的通知（例如 `account/rateLimits/updated`、`mcpServer/startupStatus/updated`）。

#### (2) 开新会话 / 继续上次会话

- **开新会话**（`thread/start`，实测确认）：
  ```json
  // Client → Server
  {
    "id": 2,
    "method": "thread/start",
    "params": {
      "cwd": "C:\\path\\to\\project",
      "approvalPolicy": "on-request",
      "approvalsReviewer": "user",
      "sandbox": "workspace-write",
      "ephemeral": false
    }
  }

  // Server → Client
  {
    "id": 2,
    "result": {
      "thread": {
        "id": "01a24a9e-ef5c-7843-9f19-61356951ba56",
        "sessionId": "01a24a9e-ef5c-7843-9f19-61356951ba56",
        "cwd": "C:\\path\\to\\project",
        "status": { "type": "idle" },
        "turns": []
      },
      "model": "gpt-...",
      "modelProvider": "openai",
      "cwd": "C:\\path\\to\\project",
      "approvalPolicy": "on-request",
      "approvalsReviewer": "user",
      "sandbox": {
        "type": "workspaceWrite",
        "writableRoots": [],
        "networkAccess": false,
        "excludeTmpdirEnvVar": false,
        "excludeSlashTmp": false
      },
      "reasoningEffort": "high"
    }
  }
  ```
  服务端随后会推送 `{"method": "thread/started", "params": {"thread": {...}}}` 通知。

- **继续上次会话**（`thread/list` + `thread/resume`，schema 确认）：
  先用 `thread/list` 按当前项目 `cwd` 查最新一条（或直接读取 orch 自己持久化的上次 `threadId`），再调 `thread/resume`（切换 `ask`/`full` 权限重启时，也可直接在 `thread/resume` 里传新的 `approvalPolicy` 和 `sandbox`）：
  ```json
  // Step A（若本地未保存 threadId）：按 cwd 取最近一条线程
  {
    "id": 2,
    "method": "thread/list",
    "params": {
      "cwd": "C:\\path\\to\\project",
      "sortKey": "updated_at",
      "sortDirection": "desc",
      "archived": false,
      "limit": 1
    }
  }
  // Response: { "id": 2, "result": { "data": [ { "id": "01a24a9e-...", ... } ], "nextCursor": null, "backwardsCursor": null } }

  // Step B：恢复线程（excludeTurns: true 避免把全量旧历史塞进响应；历史由 orch 的 jsonl 重放）
  {
    "id": 3,
    "method": "thread/resume",
    "params": {
      "threadId": "01a24a9e-ef5c-7843-9f19-61356951ba56",
      "cwd": "C:\\path\\to\\project",
      "approvalPolicy": "on-request",
      "approvalsReviewer": "user",
      "sandbox": "workspace-write",
      "excludeTurns": true
    }
  }
  ```
  > 若 `thread/list` 返回空或 `thread/resume` 报线程不存在错误，自动退回 `thread/start` 开新会话（与 `chat.py` 的 `--continue` 兜底策略一致）。

#### (3) 发一条用户消息（实测确认）

```json
// Client → Server
{
  "id": 3,
  "method": "turn/start",
  "params": {
    "threadId": "01a24a9e-ef5c-7843-9f19-61356951ba56",
    "input": [
      {
        "type": "text",
        "text": "只回复 OK，不要调用任何工具",
        "text_elements": []
      }
    ]
  }
}

// Server → Client (Response，注意：turn/started 通知可能先于或紧随该 Response 到达)
{
  "id": 3,
  "result": {
    "turn": {
      "id": "01a24a9e-efda-7622-a7de-4dd2a1d5f603",
      "rootTurnId": "01a24a9e-efda-7622-a7de-4dd2a1d5f603",
      "items": [],
      "itemsView": "notLoaded",
      "status": "inProgress",
      "error": null,
      "startedAt": null,
      "completedAt": null,
      "durationMs": null
    }
  }
}
```
> **补充**：Codex 还支持 `turn/steer`（在活跃回合中追加指令，需带 `expectedTurnId`），但为和 §6.1 的 `mode: "send" | "queue" | "interrupt"` 保持统一语义，建议：`queue` 由驱动本地队列在 `turn/completed` 后发下一次 `turn/start`；`interrupt` 先调 `turn/interrupt` 再发 `turn/start`。

#### (4) 流式文字增量（实测确认）

文本回复遵循 `item/started` → 零或多条 `item/agentMessage/delta` → `item/completed`：

```json
// 1. 开始生成 assistant 文本项
{
  "method": "item/started",
  "params": {
    "threadId": "01a24a9e-ef5c-7843-9f19-61356951ba56",
    "turnId": "01a24a9e-efda-7622-a7de-4dd2a1d5f603",
    "startedAtMs": 1796548263004,
    "item": {
      "type": "agentMessage",
      "id": "msg_0066ae01...",
      "text": "",
      "phase": "final_answer",
      "moderation": null,
      "memoryCitation": null,
      "delivery": null,
      "questions": null
    }
  }
}

// 2. 流式文本增量（映射到 §6.2 delta 事件）
{
  "method": "item/agentMessage/delta",
  "params": {
    "threadId": "01a24a9e-ef5c-7843-9f19-61356951ba56",
    "turnId": "01a24a9e-efda-7622-a7de-4dd2a1d5f603",
    "itemId": "msg_0066ae01...",
    "delta": "OK"
  }
}

// 3. 文本项结束（映射到 §6.2 assistant 事件；若之前没有 delta 也能保底拿到完整 text）
{
  "method": "item/completed",
  "params": {
    "threadId": "01a24a9e-ef5c-7843-9f19-61356951ba56",
    "turnId": "01a24a9e-efda-7622-a7de-4dd2a1d5f603",
    "completedAtMs": 1796548263370,
    "item": {
      "type": "agentMessage",
      "id": "msg_0066ae01...",
      "text": "OK",
      "phase": "final_answer"
    }
  }
}
```
> 推理过程若开启，会有 `item/started` (`type: "reasoning"`)、`item/reasoning/summaryTextDelta` / `item/reasoning/textDelta`、`item/completed`。

#### (5) 工具调用：命令执行与改文件（schema 确认）

**A. 命令执行（`commandExecution`）**：

```json
// 开始
{
  "method": "item/started",
  "params": {
    "threadId": "01a24a9e-...",
    "turnId": "01a24a9e-...",
    "startedAtMs": 1796548270000,
    "item": {
      "type": "commandExecution",
      "id": "call_cmd_1",
      "command": "git status",
      "cwd": "C:\\path\\to\\project",
      "processId": "pty_1",
      "source": "agent",
      "status": "inProgress",
      "commandActions": [],
      "aggregatedOutput": null,
      "exitCode": null,
      "durationMs": null,
      "pluginId": null,
      "scriptPath": null
    }
  }
}

// 流式输出增量
{
  "method": "item/commandExecution/outputDelta",
  "params": {
    "threadId": "01a24a9e-...",
    "turnId": "01a24a9e-...",
    "itemId": "call_cmd_1",
    "delta": "On branch main\n"
  }
}

// 完成（status: "completed" | "failed" | "declined"）
{
  "method": "item/completed",
  "params": {
    "threadId": "01a24a9e-...",
    "turnId": "01a24a9e-...",
    "completedAtMs": 1796548270210,
    "item": {
      "type": "commandExecution",
      "id": "call_cmd_1",
      "command": "git status",
      "cwd": "C:\\path\\to\\project",
      "processId": "pty_1",
      "source": "agent",
      "status": "completed",
      "commandActions": [],
      "aggregatedOutput": "On branch main\nnothing to commit\n",
      "exitCode": 0,
      "durationMs": 210,
      "pluginId": null,
      "scriptPath": null
    }
  }
}
```

**B. 改文件（`fileChange`）**：

```json
// 开始
{
  "method": "item/started",
  "params": {
    "threadId": "01a24a9e-...",
    "turnId": "01a24a9e-...",
    "startedAtMs": 1796548280000,
    "item": {
      "type": "fileChange",
      "id": "call_patch_1",
      "changes": [
        {
          "path": "C:\\path\\to\\project\\foo.py",
          "kind": { "type": "update", "move_path": null },
          "diff": "@@ -1,1 +1,1 @@\n-old\n+new\n"
        }
      ],
      "status": "inProgress"
    }
  }
}

// 补丁更新通知（注意：item/fileChange/outputDelta 已废弃，服务端不再发送）
{
  "method": "item/fileChange/patchUpdated",
  "params": {
    "threadId": "01a24a9e-...",
    "turnId": "01a24a9e-...",
    "itemId": "call_patch_1",
    "changes": [
      {
        "path": "C:\\path\\to\\project\\foo.py",
        "kind": { "type": "update", "move_path": null },
        "diff": "@@ -1,1 +1,1 @@\n-old\n+new\n"
      }
    ]
  }
}

// 完成（status: "completed" | "failed" | "declined"；kind.type 可为 "add" | "delete" | "update"）
{
  "method": "item/completed",
  "params": {
    "threadId": "01a24a9e-...",
    "turnId": "01a24a9e-...",
    "completedAtMs": 1796548280120,
    "item": {
      "type": "fileChange",
      "id": "call_patch_1",
      "changes": [
        {
          "path": "C:\\path\\to\\project\\foo.py",
          "kind": { "type": "update", "move_path": null },
          "diff": "@@ -1,1 +1,1 @@\n-old\n+new\n"
        }
      ],
      "status": "completed"
    }
  }
}
```
> 其他常见 `ThreadItem.type` 还包括 `mcpToolCall`、`dynamicToolCall`、`webSearch`、`imageView`、`plan`、`contextCompaction`。

#### (6) 审批请求、提问请求与回复格式（schema 确认）

服务端以 **ServerRequest**（带 `id`）发送，客户端按同一 `id` 回 **JSONRPCResponse**。当请求被解决或取消时，服务端还会推送 `{"method": "serverRequest/resolved", "params": {"threadId": "...", "requestId": <id>}}`。

**A. 命令执行审批（`item/commandExecution/requestApproval`）**：

```json
// Server → Client (Request)
{
  "id": "srv_req_1",
  "method": "item/commandExecution/requestApproval",
  "params": {
    "kind": "command",
    "threadId": "01a24a9e-...",
    "turnId": "01a24a9e-...",
    "itemId": "call_cmd_1",
    "startedAtMs": 1796548270005,
    "approvalId": null,
    "environmentId": "local",
    "reason": "Run git status in workspace",
    "command": "git status",
    "cwd": "C:\\path\\to\\project",
    "commandActions": [],
    "proposedExecpolicyAmendment": null,
    "proposedNetworkPolicyAmendments": null
  }
}

// Client → Server (Response)
// decision 取值:
//   "accept" | "acceptForSession" | "decline" | "cancel"
//   | { "acceptWithExecpolicyAmendment": { "execpolicy_amendment": [...] } }
//   | { "applyNetworkPolicyAmendment": { "network_policy_amendment": {...} } }
{
  "id": "srv_req_1",
  "result": {
    "decision": "accept"
  }
}
```
> `kind` 可能为 `"command"` | `"humanCommand"` | `"writeStdin"`。若 `kind == "humanCommand"`（需 `experimentalApi`），只能返回一次性决策。

**B. 改文件审批（`item/fileChange/requestApproval`）**：

```json
// Server → Client (Request)
{
  "id": "srv_req_2",
  "method": "item/fileChange/requestApproval",
  "params": {
    "threadId": "01a24a9e-...",
    "turnId": "01a24a9e-...",
    "itemId": "call_patch_1",
    "startedAtMs": 1796548280005,
    "reason": "Write changes to foo.py",
    "grantRoot": "C:\\path\\to\\project"
  }
}

// Client → Server (Response)
// decision 取值: "accept" | "acceptForSession" | "decline" | "cancel"
{
  "id": "srv_req_2",
  "result": {
    "decision": "accept"
  }
}
```
> **重要细节**：`FileChangeRequestApprovalParams` 本身不携带具体 `changes` 列表，文件列表和 diff 在此前同 `itemId` 的 `item/started`（`type: "fileChange"`）或 `item/fileChange/patchUpdated` 里。驱动必须按 `itemId` 缓存正在进行的 `fileChange` 项，才能在弹确认卡时拿到路径和 diff，并交给 `PermissionRules.key("apply_patch", {"path": ...})`！

**C. 额外权限申请（`item/permissions/requestApproval`）**：

```json
// Server → Client (Request)
{
  "id": "srv_req_3",
  "method": "item/permissions/requestApproval",
  "params": {
    "threadId": "01a24a9e-...",
    "turnId": "01a24a9e-...",
    "itemId": "call_perm_1",
    "environmentId": "local",
    "startedAtMs": 1796548285000,
    "cwd": "C:\\path\\to\\project",
    "reason": "Need network access",
    "permissions": {
      "network": { "enabled": true },
      "fileSystem": null
    }
  }
}

// Client → Server (Response)
// scope: "turn" | "session"；拒绝时传空 permissions {}
{
  "id": "srv_req_3",
  "result": {
    "permissions": { "network": { "enabled": true } },
    "scope": "turn"
  }
}
```

**D. 向用户提问（`item/tool/requestUserInput`，对应 §6.2 `question` 事件）**：

```json
// Server → Client (Request)
{
  "id": "srv_req_4",
  "method": "item/tool/requestUserInput",
  "params": {
    "threadId": "01a24a9e-...",
    "turnId": "01a24a9e-...",
    "itemId": "call_ask_1",
    "isBlocking": true,
    "autoResolutionMs": null,
    "questions": [
      {
        "id": "q1",
        "header": "Target",
        "question": "Which environment?",
        "isOther": true,
        "isSecret": false,
        "options": [
          { "label": "dev", "description": "Development" },
          { "label": "prod", "description": "Production" }
        ]
      }
    ]
  }
}

// Client → Server (Response)
{
  "id": "srv_req_4",
  "result": {
    "answers": {
      "q1": { "answers": ["dev"] }
    }
  }
}
```

> **兼容提示**：schema 里还保留了旧版 v1 请求 `execCommandApproval` / `applyPatchApproval`（回复为 `{"decision": "approved" | "approved_for_session" | "denied" | "abort"}`）；v2 `thread/start` 流程下实际触发的是 `item/commandExecution/requestApproval` 与 `item/fileChange/requestApproval`。
> **与 §6.3 按钮映射注意**：
> - `allow_once` → `"accept"`。
> - `allow_session`（允许这次对话）→ 推荐由 orch 的 `PermissionRules` 记规则并回 `"accept"`，后续命中同一 `(tool, 程序名/目录)` 时驱动直接自动回 `"accept"` 并发 `approval_auto`；不建议直接回 Codex 原生的 `"acceptForSession"`（否则由 Codex 内部静默放行，界面看不到 `approval_auto` 灰字，且粒度不受 §6.3 规则控制）。
> - `deny`（拒绝）→ `"decline"`（只拒本次调用让模型继续处理；`"cancel"` 会直接中止整轮）。**注意**：Codex 的审批响应 schema **没有**自由文本拒绝理由字段，用户填写的 `message` 只能记录在 orch 的 `approval_done` 事件中，无法随审批响应传回给 Codex。

#### (7) 打断当前回合（schema 确认）

```json
// Client → Server
{
  "id": 4,
  "method": "turn/interrupt",
  "params": {
    "threadId": "01a24a9e-ef5c-7843-9f19-61356951ba56",
    "turnId": "01a24a9e-efda-7622-a7de-4dd2a1d5f603"
  }
}

// Server → Client (Response)
{
  "id": 4,
  "result": {}
}
// 随后服务端推送 turn/completed，其中 turn.status == "interrupted"
```

#### (8) 回合结束（实测确认）

```json
// 1. 线程状态回到 idle
{
  "method": "thread/status/changed",
  "params": {
    "threadId": "01a24a9e-ef5c-7843-9f19-61356951ba56",
    "status": { "type": "idle" }
  }
}

// 2. 回合完成通知（turn.status: "completed" | "interrupted" | "failed"）
{
  "method": "turn/completed",
  "params": {
    "threadId": "01a24a9e-ef5c-7843-9f19-61356951ba56",
    "turn": {
      "id": "01a24a9e-efda-7622-a7de-4dd2a1d5f603",
      "rootTurnId": "01a24a9e-efda-7622-a7de-4dd2a1d5f603",
      "items": [
        {
          "type": "agentMessage",
          "id": "msg_0066ae01...",
          "text": "OK",
          "phase": "final_answer"
        }
      ],
      "itemsView": "summary",
      "status": "completed",
      "error": null,
      "startedAt": 1796548259,
      "completedAt": 1796548263,
      "durationMs": 3692
    }
  }
}
```

#### (9) 错误格式（schema 确认）

有三种错误形态：

1. **JSON-RPC 请求级错误**（如参数错误、线程不存在）：
   ```json
   {
     "id": 3,
     "error": {
       "code": -32602,
       "message": "Invalid params: missing field `threadId`",
       "data": null
     }
   }
   ```
2. **异步 `error` 通知**（流式中断、限流、认证失败等，`willRetry: true` 表示服务端正在自动重试）：
   ```json
   {
     "method": "error",
     "params": {
       "threadId": "01a24a9e-...",
       "turnId": "01a24a9e-...",
       "willRetry": false,
       "error": {
         "message": "Rate limit exceeded",
         "codexErrorInfo": "rateLimitExceeded",
         "additionalDetails": null,
         "misalignment": null
       }
     }
   }
   ```
   常见 `codexErrorInfo`：`contextWindowExceeded`、`usageLimitExceeded`、`rateLimitExceeded`、`unauthorized`、`sandboxError`、`serverOverloaded`、`modelNotFound`、`{"httpConnectionFailed": {"httpStatusCode": 502}}` 等。
3. **回合失败**：`turn/completed` 中 `turn.status == "failed"` 且 `turn.error` 非空。

### 1.3 对应 §6.3 权限档位的参数配置

`AskForApproval` 共有 4 种取值：`"untrusted"` | `"on-request"` | `{"granular": {...}}` | `"never"`；
`SandboxMode`（用于 `thread/start`、`thread/resume`）共有 3 种取值：`"read-only"` | `"workspace-write"` | `"danger-full-access"`。
（注意：`turn/start` 覆盖沙箱时字段名是 `sandboxPolicy`，格式为 `{"type": "workspaceWrite", ...}` / `{"type": "dangerFullAccess"}` / `{"type": "readOnly", "networkAccess": false}`。）

| §6.3 权限档位 | `approvalPolicy` | `sandbox` (`thread/start` & `thread/resume`) | `approvalsReviewer` | 行为说明 |
|---|---|---|---|---|
| **`ask`（逐条确认，默认）** | **`"untrusted"`**（严格逐条确认）或 `"on-request"`（仅沙箱外/提权时询问） | **`"workspace-write"`** | **`"user"`** | **重要区别**：在 `"on-request"` + `"workspace-write"` 下，工作区内的安全写文件/沙箱内命令可能被直接放行而不弹确认；若要求对所有非只读命令和改文件都弹窗逐条确认，应使用 **`approvalPolicy: "untrusted"` + `sandbox: "workspace-write"` + `approvalsReviewer: "user"`**。 |
| **`full`（完全权限）** | **`"never"`** | **`"danger-full-access"`** | `"user"` | 对应 CLI 的 `--dangerously-bypass-approvals-and-sandbox`，永不发审批请求且无沙箱限制。 |

> `approvalsReviewer` 显式传 `"user"` 可防止用户全局配置了 `"auto_review"` / `"guardian_subagent"` 时把审批拦截在服务端内部、导致界面收不到确认卡。

### 1.4 本机实测消息序列（`codex app-server --stdio`）

实测条件：`codex-cli 0.172.0`，`thread/start` 传 `approvalPolicy: "on-request"`, `sandbox: "workspace-write"`, `ephemeral: true`，发送「只回复 OK，不要调用任何工具」。以下为实际收到的完整消息顺序（已剔除机器名、安装 ID、账号套餐/额度/token 统计与本机用户名路径）：

1. `← response (id=1)`：`initialize` 成功，返回 `userAgent`、`codexHome`、`platformFamily: "windows"`、`platformOs: "windows"`。
2. `← notification`：`remoteControl/status/changed`（可忽略）
3. `← response (id=2)`：`thread/start` 成功，返回 `thread.id`、`model`、`approvalPolicy: "on-request"`、`approvalsReviewer: "user"`、`sandbox.type: "workspaceWrite"`。
4. `← notification`：`mcpServer/startupStatus/updated` ×3（内置 MCP 启动中，可忽略）
5. `← notification`：`thread/started`
6. `← notification`：`thread/status/changed` → `{"type": "active", "activeFlags": []}`
7. `← notification`：`turn/started` → `turn.id`, `status: "inProgress"`
8. `← response (id=3)`：`turn/start` 成功（**注意**：`turn/started` 通知在本机实测中**先于** `id=3` 的响应到达！驱动不能假设 response 一定先于 notification）
9. `← notification`：`mcpServer/startupStatus/updated` / `account/updated`（可忽略）
10. `← notification`：`item/started` (`type: "userMessage"`) → `item/completed` (`type: "userMessage"`)
11. `← notification`：`item/started` (`type: "agentMessage"`, `text: ""`, `phase: "final_answer"`)
12. `← notification`：`item/agentMessage/delta` → `{"itemId": "msg_...", "delta": "OK"}`
13. `← notification`：`item/completed` (`type: "agentMessage"`, `text: "OK"`)
14. `← notification`：`thread/tokenUsage/updated`、`account/rateLimits/updated`（可忽略）
15. `← notification`：`thread/status/changed` → `{"type": "idle"}`
16. `← notification`：`turn/completed` → `turn.status: "completed"`, `durationMs: 3692`, `items: [agentMessage("OK")]`

---

## 2. Antigravity `agy acp` 全双工协议（Agent Client Protocol）

### 2.1 启动参数与传输层（实测确认）

`agy acp --help`（`agy 1.5.25`）关键参数：

```text
agy acp [--stdio] [--dangerously-skip-permissions] [--sandbox]
        [--agent <name>] [--add-dir <dir>] [--process-per-session]
        [--log-file <path>]
```

- `--stdio`：使用 stdio JSON-RPC 2.0（默认）。
- `--dangerously-skip-permissions`：自动批准所有工具权限请求（**这是 `agy acp` 子命令原生声明的参数**）。
- `--sandbox`：开启终端受限沙箱。
- `--login`：交互式 Google 登录后退出（非对话模式）。
- **线缆格式**：标准 **JSON-RPC 2.0 over NDJSON**，**必须携带 `"jsonrpc": "2.0"`**，每行一个 JSON 对象。`stderr` 为 glog 格式诊断日志。

### 2.2 核心方法与 JSON 格式

规范依据：ACP v1 规范（`agentclientprotocol.com` / `agentclientprotocol/agent-client-protocol`）+ 本机 `agy acp` 1.5.25 实测。

#### (1) `initialize`（实测确认）

ACP **没有** `initialized` 通知，收到 `initialize` 响应即可调用 `session/new` 或 `session/load`。

```json
// Client → Agent
{
  "jsonrpc": "2.0",
  "id": 1,
  "method": "initialize",
  "params": {
    "protocolVersion": 1,
    "clientCapabilities": {},
    "clientInfo": {
      "name": "orch",
      "version": "0.7.0"
    }
  }
}

// Agent → Client（本机 agy 1.5.25 实测响应）
{
  "jsonrpc": "2.0",
  "id": 1,
  "result": {
    "protocolVersion": 1,
    "agentCapabilities": {
      "loadSession": true,
      "load_session": true,
      "promptCapabilities": {
        "image": true,
        "audio": false,
        "embeddedContext": true
      },
      "sessionCapabilities": {
        "resume": {},
        "close": {},
        "load": {},
        "list": {},
        "additionalDirectories": {},
        "fork": {}
      },
      "auth": { "logout": {} },
      "_meta": {
        "antigravity": {
          "tier": true,
          "systemPrompt": { "append": true },
          "autoReview": true
        }
      }
    },
    "agentInfo": {
      "name": "Antigravity ACP Server",
      "version": "1.5.25"
    },
    "authMethods": [
      { "id": "oauth-personal", "name": "Log in with Google", "description": "..." },
      { "id": "oauth-business", "name": "Log in with Gemini Enterprise", "description": "..." },
      { "id": "gemini-api-key", "name": "Gemini API key", "description": "..." },
      { "id": "agent-platform", "name": "Gemini Enterprise Agent Platform", "description": "..." }
    ]
  }
}
```
> 只有当客户端在 `clientCapabilities` 声明 `fs` / `terminal` 时，Agent 才会反调客户端的读写/终端能力；orch 只做聊天壳而不接管文件系统，保持 `clientCapabilities: {}` 即可让 `agy` 用自身内置工具。

#### (2) `session/new`（实测确认）

```json
// Client → Agent
{
  "jsonrpc": "2.0",
  "id": 2,
  "method": "session/new",
  "params": {
    "cwd": "C:\\path\\to\\project",
    "mcpServers": []
  }
}

// Agent → Client（本机 agy 1.5.25 实测响应，模型列表已节选）
{
  "jsonrpc": "2.0",
  "id": 2,
  "result": {
    "sessionId": "56720139-1edb-4936-87f5-5e79ccde24a8",
    "models": {
      "currentModelId": "gemini-4-neon-high",
      "availableModels": [
        { "modelId": "gemini-4-neon-high", "name": "Gemini 4 Neon (High)" }
      ]
    },
    "modes": {
      "currentModeId": "default",
      "availableModes": [
        { "id": "default", "name": "Default", "description": "Ask before edits and commands, per your permission settings." },
        { "id": "accept-edits", "name": "Accept edits", "description": "Approve file edits in the workspace without asking." },
        { "id": "auto", "name": "Auto", "description": "Approve edits and safe commands; ask before irreversible actions." },
        { "id": "plan", "name": "Plan", "description": "Plan carefully before executing a task." }
      ]
    },
    "configOptions": [
      { "id": "model", "category": "model", "type": "select", "currentValue": "gemini-4-neon", "options": ["..."] },
      { "id": "thought_level", "category": "thought_level", "type": "select", "currentValue": "high", "options": ["..."] },
      { "id": "mode", "category": "mode", "type": "select", "currentValue": "default", "options": ["..."] }
    ]
  }
}
```

#### (3) `session/load`（实测确认）

`agy acp` 声明了 `loadSession: true` 以及 `sessionCapabilities.list` / `resume` / `load`。继续上次对话时，传入 orch 保存的上次 `sessionId`（或调 `session/list` 查最近一条）：

```json
// Client → Agent
{
  "jsonrpc": "2.0",
  "id": 2,
  "method": "session/load",
  "params": {
    "sessionId": "56720139-1edb-4936-87f5-5e79ccde24a8",
    "cwd": "C:\\path\\to\\project",
    "mcpServers": []
  }
}
```
**实测行为**：在 `id=2` 的 Response 返回**之前**，`agy acp` 会按时间顺序推送历史回放通知：
- `session/update` (`sessionUpdate: "user_message_chunk"`)
- `session/update` (`sessionUpdate: "agent_message_chunk"`)
然后再返回 `id=2` 的 Response（字段结构与 `session/new` 完全相同），随后推送 `usage_update` 与 `session_info_update`。
> **驱动实现注意**：在等待 `session/load` 响应期间收到的 `session/update` 属于历史重放，不要当成新的一轮流式回复重复写入 `.orch/harness/gemini.jsonl`（可用一个 `_loading` 标志位过滤）。

#### (4) `session/prompt`（实测确认）

`session/prompt` 是一个**长生命周期请求**：发送后 Agent 通过 `session/update` 推送所有增量和工具状态，期间可能反调 `session/request_permission`，直到整个回合结束才返回对应 `id` 的 Response。

```json
// Client → Agent
{
  "jsonrpc": "2.0",
  "id": 3,
  "method": "session/prompt",
  "params": {
    "sessionId": "56720139-1edb-4936-87f5-5e79ccde24a8",
    "prompt": [
      { "type": "text", "text": "只回复 OK，不要调用任何工具" }
    ]
  }
}

// Agent → Client (回合结束响应)
// stopReason: "end_turn" | "max_tokens" | "max_turn_requests" | "refusal" | "cancelled"
{
  "jsonrpc": "2.0",
  "id": 3,
  "result": {
    "stopReason": "end_turn",
    "usage": {
      "inputTokens": 0,
      "outputTokens": 0,
      "cachedReadTokens": 0,
      "cachedWriteTokens": 0,
      "thoughtTokens": 0,
      "totalTokens": 0
    }
  }
}
```

#### (5) `session/update`（流式文本、工具调用与元信息）

Agent → Client 单向通知（无 `id`），以 `params.update.sessionUpdate` 区分类型：

- **流式文本增量（`agent_message_chunk`，实测确认）**：
  ```json
  {
    "jsonrpc": "2.0",
    "method": "session/update",
    "params": {
      "sessionId": "56720139-1edb-4936-87f5-5e79ccde24a8",
      "update": {
        "sessionUpdate": "agent_message_chunk",
        "content": { "type": "text", "text": "OK" }
      }
    }
  }
  ```
- **工具调用开始与更新（`tool_call` / `tool_call_update`，来自 ACP 规范）**：
  ```json
  // 工具开始（kind: "read" | "edit" | "delete" | "move" | "search" | "execute" | "think" | "fetch" | "other"）
  {
    "jsonrpc": "2.0",
    "method": "session/update",
    "params": {
      "sessionId": "56720139-...",
      "update": {
        "sessionUpdate": "tool_call",
        "toolCallId": "call_001",
        "title": "Run git status",
        "kind": "execute",
        "status": "pending",
        "rawInput": { "command": "git status" },
        "locations": [{ "path": "C:\\path\\to\\project" }]
      }
    }
  }

  // 工具状态/结果更新（status: "pending" | "in_progress" | "completed" | "failed"）
  {
    "jsonrpc": "2.0",
    "method": "session/update",
    "params": {
      "sessionId": "56720139-...",
      "update": {
        "sessionUpdate": "tool_call_update",
        "toolCallId": "call_001",
        "status": "completed",
        "content": [
          { "type": "content", "content": { "type": "text", "text": "On branch main\n" } }
        ],
        "rawOutput": { "stdout": "On branch main\n", "exitCode": 0 }
      }
    }
  }
  ```
  > 改文件工具的 `content` 还可能是 diff 块：`{"type": "diff", "path": "...", "oldText": "...", "newText": "..."}`。
- **实测还观察到的其他 `sessionUpdate` 类型**：
  - `available_commands_update`：可用 slash 命令 / skill 列表（在 `session/new` 后立即推送）
  - `usage_update`：`{"sessionUpdate": "usage_update", "used": 11671, "size": 1048576}`
  - `session_info_update`：`{"sessionUpdate": "session_info_update", "title": "..."}`
  - `user_message_chunk`：`session/load` 重放时的用户消息

#### (6) `session/request_permission`（来自 ACP 规范）

Agent 需要用户确认时，向 Client 发起 JSON-RPC Request（带 `id`），Client 响应用户选择：

```json
// Agent → Client (Request)
{
  "jsonrpc": "2.0",
  "id": 42,
  "method": "session/request_permission",
  "params": {
    "sessionId": "56720139-...",
    "toolCall": {
      "toolCallId": "call_001",
      "title": "Run command: git status",
      "kind": "execute",
      "status": "pending",
      "rawInput": { "command": "git status" },
      "locations": [{ "path": "C:\\path\\to\\project" }]
    },
    "options": [
      { "optionId": "allow-once",    "name": "Allow once",    "kind": "allow_once" },
      { "optionId": "allow-always",  "name": "Allow always",  "kind": "allow_always" },
      { "optionId": "reject-once",   "name": "Reject",        "kind": "reject_once" },
      { "optionId": "reject-always", "name": "Always reject", "kind": "reject_always" }
    ]
  }
}

// Client → Agent (Response — 选中某个选项)
{
  "jsonrpc": "2.0",
  "id": 42,
  "result": {
    "outcome": {
      "outcome": "selected",
      "optionId": "allow-once"
    }
  }
}

// Client → Agent (Response — 回合被取消或无法决策)
{
  "jsonrpc": "2.0",
  "id": 42,
  "result": {
    "outcome": {
      "outcome": "cancelled"
    }
  }
}
```
> 注意：不同 ACP 实现的 `optionId` 字符串不固定（可能是 `"allow_once"` 或 `"allow-once"` 或 UUID），**驱动必须按每个选项的 `kind` 字段匹配，再把该选项原始的 `optionId` 原样回传**！

#### (7) `session/cancel`（来自 ACP 规范）

客户端打断当前 `session/prompt` 回合时发送单向**通知**（无 `id`）：

```json
// Client → Agent (Notification)
{
  "jsonrpc": "2.0",
  "method": "session/cancel",
  "params": {
    "sessionId": "56720139-1edb-4936-87f5-5e79ccde24a8"
  }
}
```
Agent 收到后应中止当前生成/工具，若有挂起的 `session/request_permission`，客户端应立即回 `{"outcome": {"outcome": "cancelled"}}`；随后原本挂起的 `session/prompt` 请求会返回 `{"stopReason": "cancelled"}`（驱动也要兼容部分版本返回 `"end_turn"` 的情况）。

### 2.3 权限选项到 §6.3 的映射

ACP 规范定义的 4 种 `PermissionOptionKind`：`allow_once`、`allow_always`、`reject_once`、`reject_always`。

| §6.3 按钮 / `decision` | 推荐处理方式 | 匹配 ACP `options[].kind` | 说明 |
|---|---|---|---|
| **允许一次** (`allow_once`) | 回 `selected` + 对应 `optionId` | `allow_once`（若缺失再兜底 `allow_always`） | 只放行这一次 |
| **允许这次对话** (`allow_session`) | **先写入 orch 的 `PermissionRules`**，然后回 `selected` + **`allow_once` 的 `optionId`** | `allow_once` | **原因**：① ACP 的 `allow_always` 作用域由 Agent 自行管理，某些实现可能持久化或放宽范围，且后续不会再发 `session/request_permission`，导致 orch 无法发 §6.2 的 `approval_auto` 灰字；② 由 `PermissionRules` 在驱动侧按 `(tool, 程序名/目录)` 放行并自动回 `allow_once`，可保证四家 AI 行为和规则粒度完全一致、会话重启即清空。 |
| **拒绝** (`deny`) | 回 `selected` + 对应 `optionId` | `reject_once`（若缺失回 `{"outcome": "cancelled"}`） | ACP 响应不带自由文本拒绝理由字段，用户的 `message` 记入 orch 的 `approval_done` 事件即可。 |

> 从 `toolCall` 提取 `PermissionRules.key(tool, tool_input)` 时：工具名可结合 `toolCall.kind` 与 `toolCall.rawInput` 推导（例如 `kind == "execute"` 归为 `"run_shell_command"`，`kind == "edit"` / `"delete"` 归为 `"edit_file"`，路径从 `rawInput.path` / `rawInput.file_path` / `locations[0].path` 取，命令从 `rawInput.command` / `rawInput.cmd` 取）。

### 2.4 完全权限：`--dangerously-skip-permissions` 在 ACP 模式下是否生效

- **CLI 帮助确认**：`agy acp --help` 明确列出 `--dangerously-skip-permissions  Auto-approve all tool permission requests`，是 `acp` 子命令的一等参数。
- **本机启动与握手实测确认**：运行 `agy acp --dangerously-skip-permissions` 可正常启动并通过 `initialize` 与 `session/new`，无报错。
- **实测观察到的细节**：带 `--dangerously-skip-permissions` 时，`session/new` 返回的 `modes.currentModeId` **仍为 `"default"`**（`availableModes` 只有 `default` / `accept-edits` / `auto` / `plan`，没有 `bypass` 模式）。该参数是在 ACP 服务端权限拦截层生效的自动放行开关，不改变 `modes.currentModeId`。
- **边界说明**：本次实测遵循「不调用工具」约束，未实际触发写入/命令工具调用来验证是否跳过 `session/request_permission`；其跳过权限提示的行为来自 `agy acp --help` 及 Antigravity 官方 CLI 文档（详见回执 `notes`）。

### 2.5 本机实测消息序列（`agy acp`）

实测条件：`agy 1.5.25`，运行 `agy acp`，发送 `initialize` → `session/new` → `session/prompt`（「只回复 OK，不要调用任何工具」）。实际收到序列（已脱敏）：

1. `← response (id=1)`：`initialize` 成功，`protocolVersion: 1`，`agentInfo: {"name": "Antigravity ACP Server", "version": "1.5.25"}`，`agentCapabilities.loadSession: true`。
2. `← response (id=2)`：`session/new` 成功，返回 `sessionId`、`models`、`modes`（`currentModeId: "default"`）、`configOptions`。
3. `← notification`：`session/update` (`sessionUpdate: "available_commands_update"`，含内置 slash 命令与可用 skills 列表)。
4. `← notification`：`session/update` (`sessionUpdate: "usage_update"`, `used: 0`, `size: 1048576`)。
5. `← notification`：`session/update` (`sessionUpdate: "session_info_update"`, `title: "Simple Acknowledgment Request"`)。
6. `← notification`：`session/update` (`sessionUpdate: "agent_message_chunk"`, `content: {"type": "text", "text": "OK"}`)。
7. `← notification`：`session/update` (`sessionUpdate: "usage_update"`, `used: 11671`, `size: 1048576`)。
8. `← response (id=3)`：`session/prompt` 成功，`result: {"stopReason": "end_turn", "usage": {...}}`。

另外实测了 `session/load`（加载上述 `sessionId`）：
1. `← response (id=1)`：`initialize` 成功。
2. `← notification`：`session/update` (`user_message_chunk`: `"只回复 OK，不要调用任何工具"`)。
3. `← notification`：`session/update` (`agent_message_chunk`: `"OK"`)。
4. `← response (id=2)`：`session/load` 成功，返回与 `session/new` 相同结构的会话元数据。
5. `← notification`：`session/update` (`usage_update`) 与 `session/update` (`session_info_update`)。

---

## 3. 回合模式降级（`protocol = "turn"`）

当全双工握手失败时，按 §6.4 降级到回合模式。

### 3.1 Codex：`codex exec --json` + `codex exec resume --last --json`

#### 启动命令与权限参数（实测确认）

- **首轮**：
  - `ask` 档（沙箱保护，不自动给完全权限）：
    ```text
    codex exec --json -s workspace-write -C <project_root> -
    ```
  - `full` 档：
    ```text
    codex exec --json --dangerously-bypass-approvals-and-sandbox -C <project_root> -
    ```
- **续轮**（`resume --last` 默认按 `cwd` 过滤当前项目的最近会话，也可用首轮拿到的 `thread_id` 替代 `--last`）：
  - `ask` 档（注意：`codex exec resume` 子命令**没有** `-s` 选项，需用 `-c sandbox_mode="workspace-write"`）：
    ```text
    codex exec resume --last --json -c sandbox_mode="workspace-write" -
    ```
  - `full` 档：
    ```text
    codex exec resume --last --json --dangerously-bypass-approvals-and-sandbox -
    ```
- **实测踩坑提示**：当 prompt 作为命令行参数传入且子进程 `stdin` 是未关闭的管道时，`codex exec` 会打印 `Reading additional input from stdin...` 并阻塞等待 EOF。驱动务必把 prompt 写成 `-` 从 `stdin` 传入后立即 `stdin.close()`（或显式 `stdin=DEVNULL`）。

#### JSONL 事件格式与本机实测例子

每行一个 JSON，顶层字段为 `"type"`：

| `type` | 说明 | 关键字段 |
|---|---|---|
| `thread.started` | 会话建立 / 恢复（实测） | `thread_id` |
| `turn.started` | 回合开始（实测） | — |
| `item.started` / `item.updated` / `item.completed` | 各类条目生命周期（`item.completed` 实测，其余来自文档） | `item: {id, type, ...}`；`item.type` 含 `agent_message`（`text`）、`reasoning`、`command_execution`（`command`, `aggregated_output`, `exit_code`, `status`）、`file_change`（`changes`, `status`）、`mcp_tool_call` |
| `turn.completed` | 回合正常结束（实测） | `usage: {input_tokens, cached_input_tokens, output_tokens, ...}` |
| `turn.failed` / `error` | 回合或流错误（文档） | `error: {message}` / `message` |

**本机实测输出（`codex exec --json`，以及后续 `codex exec resume --last --json` 均返回完全相同的 4 事件结构）**：

```json
{"type":"thread.started","thread_id":"01a24aa2-cb79-7f12-8ba9-55cdb3f9051b"}
{"type":"turn.started"}
{"type":"item.completed","item":{"id":"item_0","type":"agent_message","text":"OK"}}
{"type":"turn.completed","usage":{"input_tokens":0,"cached_input_tokens":0,"cache_write_input_tokens":0,"output_tokens":0,"reasoning_output_tokens":0}}
```
> 续轮实测 `codex exec resume --last --json` 返回了**同一个 `thread_id`**（`01a24aa2-cb79-7f12-8ba9-55cdb3f9051b`），并输出 `"OK2"`。注意 `codex exec --json` 的 `agent_message` 是整段在 `item.completed` 里输出，没有逐字 delta。

---

### 3.2 Antigravity：`agy` 的 `stream-json` 模式

#### 启动命令与关键踩坑（实测发现！）

> **重要纠偏（针对 §6.4 规范里的示例命令）**：
> 本机实测 `agy 1.5.25` 表明，**不能**写 `agy -p --input-format stream-json --output-format stream-json`！
> `-p` / `--print` 会把紧跟其后的 `--input-format` 吞掉当成 prompt 文本，直接以退出码 `2` 报错：
> `Error: -p took "--input-format" as its prompt, so the intended prompt was left as an argument and ignored.`

实测可用的两种正确写法：

1. **推荐：常驻多轮 NDJSON 管道模式（不带 `-p`）**：
   - `ask` 档降级：`agy --input-format stream-json --output-format stream-json --sandbox [--continue | --conversation <id>]`
   - `full` 档：`agy --input-format stream-json --output-format stream-json --dangerously-skip-permissions [--continue | --conversation <id>]`
   - **输入格式（实测确认，与 Claude 不同！）**：每行一个 JSON，**必须使用 `"event": "user"`**（写 `"type": "user"` 会报错 `stream input message is missing the "event" field`）：
     ```json
     {"event":"user","message":{"content":"只回复 OK，不要调用任何工具"}}
     ```
2. **单轮 print 模式**（每条消息一个进程）：
   ```text
   agy -p "<prompt>" --output-format stream-json [--continue | --conversation <id>] [--sandbox | --dangerously-skip-permissions]
   ```

#### JSONL 输出事件格式与本机实测例子

每行一个 JSON，顶层字段为 `"event"`（而非 `"type"`）：

| `event` | 说明 | 关键字段 |
|---|---|---|
| `init` | 启动初始化（实测） | `conversation_id`, `init: {cwd, tools: [...], permission_mode}` |
| `step_update` | 步骤状态与流式增量（实测） | `step_update: {conversation_id, step_index, state: "ACTIVE"\|"DONE", step_type: "user_input"\|"agent_response"\|..., text_delta?, duration_seconds?, usage?}` |
| `result` | 回合结束（实测） | `result: {conversation_id, status: "SUCCESS"\|"ERROR", response, error?, duration_seconds, num_turns, usage, finished_reason?}` |

**本机实测输出（`agy --input-format stream-json --output-format stream-json`，输入 `{"event":"user","message":{"content":"只回复 OK，不要调用任何工具"}}`）**：

```json
{"event":"init","conversation_id":"cd7e2b2f-98ad-4386-8778-315e5e1aacb4","init":{"cwd":"C:\\path\\to\\project","tools":["run_command","view_file","replace_file_content","write_to_file"],"permission_mode":"request-review"}}
{"event":"step_update","step_update":{"conversation_id":"cd7e2b2f-98ad-4386-8778-315e5e1aacb4","step_index":0,"state":"DONE","step_type":"user_input"}}
{"event":"step_update","step_update":{"conversation_id":"cd7e2b2f-98ad-4386-8778-315e5e1aacb4","step_index":1,"state":"ACTIVE","step_type":"agent_response","text_delta":"OK"}}
{"event":"step_update","step_update":{"conversation_id":"cd7e2b2f-98ad-4386-8778-315e5e1aacb4","step_index":1,"state":"DONE","step_type":"agent_response","text_delta":"\n","duration_seconds":4.03,"usage":{"input_tokens":0,"output_tokens":0,"thinking_tokens":0,"cache_read_tokens":0,"total_tokens":0}}}
{"event":"result","result":{"conversation_id":"cd7e2b2f-98ad-4386-8778-315e5e1aacb4","status":"SUCCESS","response":"OK\n","duration_seconds":4.14,"num_turns":1,"usage":{"input_tokens":0,"output_tokens":0,"thinking_tokens":0,"cache_read_tokens":0,"total_tokens":0}}}
```
> 实测同时验证了单轮 `agy -p "只回复 OK，不要调用任何工具" --output-format stream-json`，其 5 条输出事件结构与上述完全一致。当发生工具调用时，`step_update` 还会输出工具对应的 `step_type`（来自官方文档）。

---

## 4. 映射到 orch §6.2 统一事件速查（供 C2 驱动实现参考）

| §6.2 事件 | `codex app-server` 来源 | `agy acp` 来源 |
|---|---|---|
| `ready` | `initialize` + `initialized` + `thread/start`（或 `thread/resume`）完成 | `initialize` + `session/new`（或 `session/load`）完成 |
| `init` | `thread/start` 响应（`thread.id`, `model`） | `session/new` 响应（`sessionId`, `models.currentModelId`） |
| `delta` | `item/agentMessage/delta` (`params.delta`) | `session/update` (`agent_message_chunk`, `content.text`) |
| `assistant` | `item/completed` (`item.type == "agentMessage"`) | 累积的 `agent_message_chunk` 在 `session/prompt` 返回或切换工具前落盘 |
| `tool_result` | `item/completed` (`commandExecution` / `fileChange` / `mcpToolCall`) | `session/update` (`tool_call_update`, `status in ("completed", "failed")`) |
| `approval` | ServerRequest：`item/commandExecution/requestApproval`、`item/fileChange/requestApproval`、`item/permissions/requestApproval` | ServerRequest：`session/request_permission` |
| `question` | ServerRequest：`item/tool/requestUserInput` | —（ACP v1 无独立提问 RPC） |
| `approval_done` / `approval_auto` | `decide()` 或命中 `PermissionRules` 自动回 `"accept"` 时由驱动发出 | `decide()` 或命中 `PermissionRules` 自动回 `allow_once` 时由驱动发出 |
| `result` | `turn/completed`（`status: "completed" \| "interrupted" \| "failed"`） | `session/prompt` 响应（`stopReason`） |
| `error` | JSON-RPC `error` 响应 / `error` 通知（`willRetry == false`）/ `turn/completed` (`failed`) | JSON-RPC `error` 响应 / `stopReason == "refusal"` |
