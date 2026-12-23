# orch：多 agent 小总控 (ง •̀_•́)ง

让 Claude Code 当主控，通过 `orch.py` 调用 Gemini CLI 和 DeepSeek（经由 Codex CLI），
并在浏览器看板上实时查看每个 agent 在做什么。

- 单文件、只用 Python 标准库，**不需要 pip install**
- macOS / Windows 通用（需要 **Python 3.11+**）
- 每次调用都会留下记录：任务内容、实时日志、输出文件、回执

---

## 0.7.5 新功能

**分成三页。** 左侧一条导航：「总览」看协作流转和任务，「对话」和 AI 聊天，「事件」看谁在什么时候做了什么。Ctrl+1 / 2 / 3 切换，下次打开停在上次那一页。顶栏只留一行，播报收进中间的胶囊，点一下跳到对应的地方。

**代码能折叠，也能只看文字。** 对话页右上角三档：「只看文字」把工具步骤收成一行、代码块收成标题；「折叠代码」收起长代码；「全部展开」什么都不收。手动展开过的代码块会保持展开。需要你确认的卡片和报错在哪一档都看得见。

**历史对话和项目文件。** 对话页左侧按日期列出这个项目的全部对话，点开接着聊；「新对话」不会丢掉旧的。「项目」标签能浏览文件、预览、把文件引用到输入框。只读，不会改文件；`.env` 这类常放密钥的文件不显示内容。

**和 Claude 应用联动。** 「转到应用里继续」把 orch 里 Claude 的当前对话带到 Claude 应用；「查看应用里的会话」选一段，复制副本接回 orch。打开「新会话自动带入 orch 进展」后，在 Claude 应用里给这个项目开新会话，会自动带上 orch 的最近对话和任务进展（默认关，开关只改本项目的 `.claude/settings.local.json`）。

**事件页。** 可以搜索，也能按成员、类型、状态筛选；点一条，右侧直接看日志、指令和回执。

**修复。** 顶栏空白处现在能拖动窗口；新版 DeepSeek (dsh) 的启动脚本不再解析失败；看不见的页面不再重画，长对话只先画最近 200 条。

## 0.7.2 新功能

**对话栏能发图片和文件。** 输入框左边的回形针按钮选文件，也可以直接 Ctrl+V 粘贴截图，或把文件拖进对话栏。单个文件不超过 20 MB，一次最多 8 个，只发附件不写字也行。附件存在项目的 `.orch/uploads/` 里；四个 AI 都能直接看图，其他文件按路径自己读。

**排队的消息合成一条发。** AI 正在回应时接着发的几条消息，等这一轮结束后合成一条一起送过去，不再一条占一轮。「打断并发送」仍然单独先发。

**窗口按钮不再挡住顶栏。** 窗口变窄时，顶栏按优先级收起徽标、同步文字、时钟和按钮文字，最窄时排成两行；右上角的最小化 / 最大化 / 关闭按钮不再盖住任何按钮。

**版本号统一。** 「指挥台设置」底部显示当前版本；外壳和运行时版本对不上时会提示重新安装。覆盖安装后「设置 → 应用」里的版本也会跟着更新，升级时不再删掉桌面快捷方式。

## 0.7.1 新功能

**对话栏和任务栏左右排。** 播报条右侧有「◧ 对话」（Alt+1）和「◨ 任务」（Alt+2）两个开关。两栏都开时左右并排，中间的分隔条能拖动，双击恢复默认比例；只开一栏时占满；都关时显示全景协作流转。四栏对话放进了对话栏（Alt+H 切换）；事件流变成任务栏的第三个标签。点空闲的立绘，直接跳到和这个 AI 的对话。

**每个 AI 都能选模型。** 点栏头的模型名，可以从 CLI 报告的清单里选，也可以直接输入模型名。换模型会重启会话并接着上次对话；模型名写错时会提示，并给一个「恢复为上一个模型」按钮。弹层里能把当前模型设为默认；「指挥台设置 → 成员与分工 → 对话默认模型」里也能统一设，所有项目通用。后台派活（dispatch）的模型不受影响。

**完全权限开关挪到「发送」旁边。** 写作「完全权限：关 / 开」，开着时输入行顶上有一条警示色细线。开启前仍会再确认一次，默认焦点在「保持关闭」。

## 0.7 新功能

**原生 Harness 对话区。** 桌面版换成 Electron 外壳，不再用 WebView2 和 PowerShell 指挥席。界面中间就是对话区：顶上选「总指挥」或单独某个 AI，直接下指令。四个 AI（Claude、ChatGPT (Codex)、Gemini (agy)、DeepSeek (dsh)）都走各自 CLI 的常驻会话协议，回复是流式的。

**对话栏。** 看板旁边的「对话栏」按钮（Alt+H）：四个立绘不动，四条任务泳道换成四个对话栏，每栏都能直接下任务。

**确认卡三档。** AI 要改文件、跑命令时弹确认卡：「拒绝」「允许一次」「允许这次对话」。选「允许这次对话」后，同一会话里同类操作自动放行（带 `&&`、`|` 这类串联的命令每次都问）。每个成员都能切到「完全权限」，默认关，切换前会再确认一次。

**谁来干都能改。** 「指挥台设置 → 成员与分工」里，任何成员都能任命为总指挥、副指挥、执行者；立绘上的职位标签点一下也能改派。保存后自动更新 `agents.toml`、分道和项目指令文件。

**更省资源。** 后端直接起子进程，不再经过 PowerShell 或 cmd；子进程放进 Windows 作业对象，退出时整棵进程树一起清掉。成员会话发第一条消息时才启动，空闲 30 分钟自动休眠。

## 0.6.1 新功能

**指挥席聊天界面。** 指挥席默认改成聊天界面：Claude 要做没被允许过的操作时弹出确认卡，只有「拒绝」和「允许这一次」。想用原来的终端，在「指挥台设置 → 打开项目后启动 Claude」里选「内置终端」。

**省显存。** 窗口最小化或进托盘时释放星图画布。「指挥台设置 → 外观与性能 → 显存占用」可选「省显存」档。

**协作流转图。** 成员分两列排开，连线画成五线谱，有任务时音符沿谱线走，交付时一页乐谱飞到接收的人那里。

详细说明见 `LOCAL-SETUP.md` 第 10、11 节。

## 0.6 新功能

**一键安装。** 打开看板时会自动检查 Node.js、Git、Claude、ChatGPT (Codex)、Gemini (agy)、DeepSeek (dsh) 六项。没装的点「安装」，orch 按依赖顺序跑脚本，缺 Node.js 时先装 Node.js。DeepSeek Harness 没有一行安装命令，按钮会打开官方下载页。装完 Claude、Codex、agy 点「去登录」就能用，驾驶舱也会从「尚未安装Agent」恢复成正常状态。

**自动按任务大小选模型。** 在「指挥台设置」里打开这个开关后，Claude 会在派活单里写档位（轻 / 中 / 重），orch 按档位换模型和推理强度。做不下来时自动升一档重派一次，只升一档。档位映射可以在 `agents.toml` 的 `[agents.<名>.tiers]` 里改。

**外观。** 两套主题：暮色星穹（默认，深色）和晨曦星穹（亮色）。背景的代码星图可选动态、静态或关闭；系统开了「减弱动态效果」时自动用静态。

---

## 1. 安装前准备

| 东西 | macOS | Windows |
|---|---|---|
| Python 3.11+ | `brew install python` 或去 python.org 下载 | python.org 下载，安装时勾选 **Add to PATH** |
| Node.js 18+ | `brew install node` | nodejs.org 下载 LTS 版 |
| git | `xcode-select --install` | git-scm.com 下载 |

> macOS 自带的 `python3` 可能是 3.9，版本不够。用 `python3 --version` 检查一下。
> Windows 上命令一般是 `python` 或 `py`，下文的 `python` 请按你电脑的实际情况替换。

然后安装三个 CLI：

```bash
npm install -g @anthropic-ai/claude-code   # Claude Code（安装方式以官方文档为准）
npm install -g @google/gemini-cli          # Gemini CLI
npm install -g @openai/codex               # Codex CLI（用来跑 DeepSeek）
```

### Gemini：用 Google 账号登录
运行一次 `gemini`，选择 **Login with Google**（不要选 API key），登录后 Pro 订阅的额度会自动生效。
额度看起来没变时，退出后重新打开 Gemini CLI，再用 `/stats` 检查。

### DeepSeek：让 Codex 走 DeepSeek
推荐直接用 DeepSeek 官方的一键配置脚本（会先备份你原来的 Codex 配置）：

- Windows（PowerShell）：`irm https://cdn.deepseek.com/api-docs/codex-deepseek-setup-en.ps1 | iex`
- macOS：`bash <(curl -fsSL https://cdn.deepseek.com/api-docs/codex-deepseek-setup.sh)`

按提示选择模型、输入 API Key（以 `sk-` 开头）。配好后先手动试一次：

```bash
codex exec -m deepseek-v4-pro "说一句你好"
```

想改用 DeepSeek Harness（dsh）的话，`agents.toml` 里留了注释掉的那一行，换过去就行。

---

## 2. 在项目里启用

把 `orch.py` 复制到你的项目根目录，然后：

```bash
python orch.py init      # 生成 agents.toml、tasks/_TEMPLATE.md，并在 CLAUDE.md 里写入工作流说明
python orch.py doctor    # 检查每个 CLI 是否都找得到
python orch.py dashboard # 打开看板（会自动开浏览器），这个窗口保持开着
```

之后另开一个终端运行 `claude`，直接跟它说需求就行。
`CLAUDE.md` 里已经写好了流程，它会自己调用 orch。

---

## 3. 命令一览

| 命令 | 作用 |
|---|---|
| `python orch.py plan "需求" --bg` | 让 Gemini 独立出方案，输出到 `plans/` |
| `python orch.py run gemini -f 设计稿.md --out plans/ux.md` | 通用调用（这里是审交互和文案） |
| `python orch.py dispatch tasks/xxx.md` | 把派活单发给 DeepSeek（默认后台），回执写到 `receipts/xxx.json` |
| `python orch.py review` | 让 Claude（Opus 5，只读）审查当前分支相对 main 的改动（每个分支最多 2 轮） |
| `python orch.py status` | 列出最近的任务 |
| `python orch.py logs <id> -f` | 实时跟踪某个任务的输出 |
| `python orch.py wait <id>` | 等任务结束（默认最多 9 分钟） |
| `python orch.py stop <id>` | 停止任务（看板上也有「停止」按钮） |

`<id>` 只写开头几位也可以，比如 `1124-1830`。

---

## 4. 看板

- 每个 agent 一列，最上面显示它**现在正在做什么**
- 「账号与额度」面板：各家登没登录、Codex 额度、API key 配没配和余额、近 7 天用量。登录走官方命令，key 只读环境变量
- 左上角可以切到**按任务**看：一行一个任务，画出它从派出、验收到返工经过了谁、各花了多久、结果如何。
  验收时给 `orch run` 加上 `--task tasks/<名字>.md`，这次验收就会归到那张派活单名下
- 点任意一张卡片：右侧显示**实时输出**、任务内容、输出文件、回执、派活单
- 卡片标签：`回执:done`、`通过` / `要改`（审查结论）、`⚠`（比如 agent 结束了却没写回执）
- 只监听 `127.0.0.1`，局域网里的其他设备访问不到

---

## 5. 换 agent / 改参数

全部在 `agents.toml` 里改，例如：

```toml
[agents.deepseek]
label = "DeepSeek"
role = "写成块的后端"
cmd = ["codex", "exec", "--full-auto", "-m", "deepseek-v4-pro", "-"]
```

- 任务内容默认通过 **stdin** 传给 agent；如果 `cmd` 里写了 `{prompt_file}`，就换成任务文件的路径（比如 dsh）
- 想换成其他 CLI，只要改 `cmd`（前提是它有「做完一个任务就退出」的非交互模式）
- 再加一个 agent，就多写一段 `[agents.名字]`，看板会自动多出一列

---

## 6. 注意事项

- **权限**：`--full-auto` 允许 DeepSeek 在项目目录里改文件、跑命令。重要项目请先 commit，出问题时 `git` 可以回滚
- **冲突**：DeepSeek 写后端时，Claude 同时写前端，尽量让两边改不同的目录。如果经常冲突，下一步可以给 orch 加上「每个任务一个 git worktree」
- **密钥**：API key 只放在各个 CLI 自己的配置或环境变量里，不要写进派活单
- `.orch/` 和 `logs/` 已经加进 `.gitignore`；`plans/`、`tasks/`、`receipts/`、`reviews/` 建议提交，方便以后回顾
- 电脑休眠或进程被关掉后，正在跑的任务会显示为「失联」，重新 dispatch 就行

---

## 贡献者

- [Nitrobenzene05](https://github.com/Nitrobenzene05)：发起和维护
- [feather0000（零羽）](https://github.com/feather0000)：指挥席聊天界面、省显存、协作流转图（五线谱）、账号与额度面板、任务完成通知、GitHub 打包工作流
