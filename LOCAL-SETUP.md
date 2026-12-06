# 在自己的机器上用 Orch（Windows）

这份说明针对这套组合：Claude 当总指挥，Codex（ChatGPT 订阅）、Gemini（Antigravity）、DeepSeek 当成员。
先在浏览器里把看板跑起来，桌面窗口和安装包放到后面。

## 1. 准备

需要 Python 3.11 以上、Node.js、Git。在 PowerShell 里检查：

```powershell
python --version
node --version
git --version
```

缺哪个装哪个：

```powershell
winget install --id Python.Python.3.12 -e
winget install --id OpenJS.NodeJS.LTS -e
winget install --id Git.Git -e
```

装完重开一个 PowerShell 窗口。

## 2. 先看到看板（不需要任何 AI 工具）

在这个仓库的文件夹里运行：

```powershell
python orch.py --root templates\demo-project dashboard
```

浏览器会打开 `http://127.0.0.1:8765`。点「跑一次连通试音」，能看到一条任务从工作中变成交付。
这一步只在本机运行，不花额度。看完按 Ctrl+C 关掉。

## 3. 让成员就位

0.6 起可以直接在界面顶部的「环境自检」里点「安装」，不用自己敲命令。下面这张表是手动安装的方式，界面里装不上时再照着来。

| 成员 | 怎么装 | 怎么登录 |
| --- | --- | --- |
| Claude | `npm install -g @anthropic-ai/claude-code` | 运行 `claude`，按提示登录 |
| Codex | `npm install -g @openai/codex` | 运行 `codex login`，用 ChatGPT 账号 |
| Gemini | 双击仓库里的 `install-agy.bat`（装 Antigravity 命令行 `agy`） | 装完按提示登录 Google 账号 |
| DeepSeek | 装 DeepSeek Harness（`dsh`），见 DeepSeek 官方文档 | 在 `dsh` 自己的配置里填 API key |

DeepSeek 不想装 `dsh` 的话，可以先不管它：分道派活会自动跳过没装的成员。

注意：不要运行 DeepSeek 那个「让 Codex 走 DeepSeek」的一键配置脚本。它会改 `~/.codex/config.toml`，
之后 Codex 可能不再走你的 ChatGPT 订阅。原仓库的 `run-setup.bat` 会调用它，所以这个分支里已经删掉了。

## 4. 在自己的项目里启用

```powershell
cd 你的项目文件夹
python 这个仓库的路径\orch.py init      # 生成 agents.toml、tasks\_TEMPLATE.md，并在 CLAUDE.md 里写入工作流
python 这个仓库的路径\orch.py doctor    # 逐个检查成员的命令找不找得到
python 这个仓库的路径\orch.py dashboard # 打开看板，这个窗口保持开着
```

`doctor` 里打 ✗ 的成员，按第 3 步补装；不打算用的可以不管。

想真的发一句话验证登录（会消耗一点额度），回到这个仓库的文件夹双击 `test-agents.bat`。

## 5. 开始用

另开一个终端，在你的项目里运行 `claude`，直接说需求。`CLAUDE.md` 里已经写好流程，
它会自己调用 `orch plan`、`orch dispatch`，你在看板上看进度。

## 6. 接上 Nowledge Mem（可选）

只让总指挥读写记忆：Claude 在写方案前查以前的决定，方案裁定后和验收通过后各存一条。
其他成员不碰记忆，需要的背景由 Claude 摘进派活单。流程已经写在 `CLAUDE.md` 的「记忆」一节，装好下面这些就会生效。

1. 确认 Nowledge Mem 桌面应用开着，命令行可用：

   ```powershell
   nmem status
   ```

   Windows 上装了桌面应用就自带 `nmem`。提示找不到命令的话，重开一个 PowerShell 窗口再试。

2. 给 Claude Code 装上 Mem 的插件。在项目里运行 `claude`，把这句话发给它：

   ```
   Read https://mem.nowledge.co/SKILL.md and follow the instructions to install or update Nowledge Mem for the AI tool I am using.
   ```

   这是 Nowledge Mem 官方给的安装方式，它会按步骤装好插件。

3. 已经用 `orch init` 初始化过的项目，运行 `python 这个仓库的路径\orch.py init --update-claude`，把 `CLAUDE.md` 里的流程更新到带「记忆」一节的版本。
   它只替换 orch 自己那一段，你在 `CLAUDE.md` 里写的其他内容不动。新项目直接 `init` 就是新版。

两点要知道：

- 这个插件是装在你的 Claude Code 上的，你平时所有的 `claude` 会话都会带上它。Orch 的分支审查（`claude-review`）
  调用时加了不存会话、不加载 MCP 的参数，按理不会进 Mem；如果发现还是有，在 Mem 里按来源筛掉。
- 记忆只在你本机，但 Claude 摘进派活单的内容会随派活发给 Codex、Gemini、DeepSeek。`CLAUDE.md` 里已经写明私人信息不进派活单。

## 7. 账号与额度

看板里「按成员 | 按任务」那一行的右边有个「账号与额度」按钮，点开能看到：

- **订阅账号**：Claude、ChatGPT（Codex）、Gemini（Antigravity）各自登没登录。点「登录」会新开一个终端窗口，
  里面已经在运行官方的登录命令（`claude auth login`、`codex login`、`agy`），照提示完成后回来点「重新检测」。
  Codex 还会显示 5 小时和本周的额度用了多少。
- **API key**：每家配没配、末 4 位、余额。目前只有 DeepSeek 能查余额。
- **这个项目近 7 天**：每个成员跑了几次、失败几次、总共用了多久。

key 的设置方式：orch 不保存 key，只读环境变量。在 PowerShell 里运行（面板上有复制按钮）：

```powershell
setx DEEPSEEK_API_KEY "你的key"
```

然后**关掉看板重新启动**，它才读得到新设的变量。想加别的服务商，在项目的 `agents.toml` 里加一节 `[providers.xxx]`，
写上 `label` 和 `key_env`；`agents.toml` 末尾有注释掉的例子。

几个限制：

- Gemini 的登录状态查不到。Antigravity 没有提供查询命令，面板会显示「查不到」，派一句话过去才知道。
- Claude 和 Gemini 没有额度数据，只有 Codex 有。
- 用量只统计次数和时长，不是 token 数或金额。金额只有 DeepSeek 的余额这一项。
- 这里的 key 只用来查余额。DeepSeek 成员（`dsh`）实际用哪个 key，由它自己的配置决定。

## 8. 打包成 exe

不用在本机装打包工具。仓库里有一个 GitHub Actions 工作流（`.github/workflows/build-windows.yml`），
在 GitHub 的 Windows 机器上跑测试、运行 `build.ps1`，产出安装包和便携版。

- 每次往 `local-setup` 推送代码会自动打一次；也可以在仓库的 Actions 页面选「Build Windows」，点 Run workflow 手动打。
- 打完后进那次运行的页面，底部 Artifacts 里下载 `Orch-windows-<提交号>`。解压后有两个文件：
  `Orch-Setup-<版本>-win64.exe`（安装包）和 `Orch-Portable-<版本>-win64.zip`（解压即用）。
- 产物保留 30 天，过期了重新打一次即可。
- 安装包没有代码签名，第一次运行 Windows 会提示「未知发布者」，点「更多信息」再点「仍要运行」。

想在本机打包也可以：装 Python 3.13、Inno Setup 6，`pip install pyinstaller pywebview pystray Pillow`，然后运行 `.\build.ps1`。

## 9. 任务完成时的 Windows 通知

桌面版（安装包或便携版里的 `orch-desk.exe`）开着的时候，下面这些事会弹系统通知：

- 派出去的活交回来了：正常交付、只完成一部分、卡住、或者结束了但回执有问题，标题会分别写明。
- 验收做完了。
- 原来就有的三类：方案就位等你拍板、分支审查出结论、任务失败或失联。

几点说明：

- Orch 窗口正在最前面的时候不弹，因为你正看着它。
- 只有桌面版会弹。只用浏览器看板（`python orch.py dashboard`）时没有托盘，也就没有通知。
- 通知出现在 Windows 的通知中心里。如果一条都没看到，检查「设置 → 系统 → 通知」里有没有关掉 Orch，以及是不是开着专注模式。
- 不想要「任务完成」这一类，在项目的 `agents.toml` 的 `[settings]` 里写 `notify_done = false`。失败、方案、审查的通知不受影响。

## 10. 显存占用

默认就生效、不改观感的几处：星图画布按屏幕的真实缩放比例建（原来 125%、150% 都按 200% 建）；看板外层不再重复模糊；
窗口最小化或进托盘时释放星图画布，并请 WebView2 把内存目标调低，回到前台时恢复。

想再省一些，在「指挥台设置 → 外观与性能 → 显存占用」里选「省显存」：泳道、任务视图和事件流不再模糊背景（底色相应调实），
星图固定按 100% 分辨率绘制。顶栏、播报条、驾驶舱的毛玻璃不变。

量显存：任务管理器 → 详细信息 → 右键列标题 → 选择列 → 勾「专用 GPU 内存」，把几个 `msedgewebview2.exe` 加起来看。
WebView2 的 GPU 进程本身有一块降不下去的底，页面怎么优化都不会低于它。

## 11. 指挥席的聊天界面

指挥席默认是聊天界面：不再把 Claude Code 的终端嵌进来，而是让它用结构化消息对话，orch 把消息画成聊天。

- 登录沿用你本机的 Claude Code，不需要 API key。项目里的 `CLAUDE.md` 和你自己的 Claude Code 设置照常生效。
- Claude 要做没被允许过的操作时，聊天里出现一张确认卡，写明工具和完整输入，只有「拒绝」和「允许这一次」两个按钮。
  orch 不替你点，也没有「以后都允许」。想加长期规则，把启动方式切回「内置终端」，用 Claude Code 自己的 `/permissions`。
- Claude 提问时（多选一那种）会显示成可点的选项，也可以自己写。
- Enter 发送，Shift+Enter 换行；回应中可以点「停止」，也可以直接再发一条补充说明。
- 聊天和终端一样只走桌面窗口内部的通道，没有能发消息或点确认的 HTTP 接口；浏览器看板只显示状态。
- 「继续上次对话」照常可用，但之前的消息不会重新显示在聊天里（它们在 Claude Code 自己的记录里）。
- 需要全屏交互的命令（`/login`、`/mcp` 这类）聊天里做不了：在「指挥台设置 → 打开项目后启动 Claude」里选「内置终端」，
  然后点「重启会话」。改这个设置只对之后启动的会话生效。

- 用代理上网的话，环境变量 `HTTPS_PROXY` / `HTTP_PROXY` 要写成 `http://` 开头的完整地址（例如 `http://127.0.0.1:7890`）。
  只写 `127.0.0.1:7890` 在终端里能用，聊天模式下 Claude Code 会报 `UnsupportedProxyProtocol`；orch 启动聊天时会替你补上 `http://`。
  SOCKS 代理 Claude Code 不支持，要换成代理工具的 HTTP 端口或混合端口。

实现上没有引入官方 SDK（它的安装包有 160 MB，还带二十多个依赖），而是照着它的线上格式用标准库写了一个精简版，见 `chat.py` 开头的说明。
这套格式是 Claude Code 给 SDK 用的；如果哪次 Claude Code 升级后聊天界面起不来，先切回「内置终端」。

## 这个分支相对原仓库改了什么

- 根目录的 `agents.toml` 和 `CLAUDE.md` 换成了 `orch init` 生成的干净默认值。
  原来的写死了作者机器上的路径（`D:/Agents/skills`）和模型名。
- 删掉了 `run-setup.bat` 和 `setup-windows.ps1`：它们是旧流程，会装已经用不上的 Gemini CLI，
  还会改 Codex 的配置。
- `test-agents.ps1` 里补上了 Codex 的连通测试。
- 新增了这份说明。
- 看板加了「按任务」视图，`orch run` 加了 `--task`（见 `plans/2026-11-30-task-view-claude.md`）。
- `CLAUDE.md` 的流程里加了「记忆」一节，让总指挥读写 Nowledge Mem。
- 看板加了「账号与额度」面板（见 `plans/2026-12-01-accounts-claude.md`）。
- 桌面版在任务完成时弹系统通知（原来只通知方案、审查和失败）。
- 降低显存占用（见第 10 节）；修复关窗时弹出确认对话框后卡死。
- 指挥席加聊天界面并设为默认（见第 11 节），内置终端保留。
- 加了在 GitHub 上打包 Windows 安装包的工作流；顺带修了 `test_follow` 里一处在 Windows 短路径下误报的断言。

`desktop.py` 没有改动。
