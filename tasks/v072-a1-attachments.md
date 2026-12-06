# 派活单：对话栏上传图片和文件

类型：复杂
档位：重（跨运行时、四个驱动和界面，四家协议的图片格式要自己查证）

## 背景
用户要在 Harness 对话栏里直接发图片和文件给 AI。规范见 `plans/2026-12-07-v072-spec.md` §1，接口名和字段照写。

已有的相关约定：
- 排队消息刚改成合并发送：`harness/base.py` 的 `_next_queued` / `merge_queued`，队列项是 `(text, urgent)`。要改成带上附件，合并时附件按顺序拼起来；「打断并发送」仍单独发。
- 运行时方法列表在 `orch.py` 的 `_HARNESS_METHODS`；会话池在 `harness/pool.py`。
- 界面的输入行在 `ui/js/harness.js` 里生成（`.harness-compose`），主对话区和对话栏四格共用。

## 要做什么
1. 运行时：新增 `harness.upload`，`harness.send` 加 `attachments`（§1.2），加只读路由 `GET /api/harness/upload`，防路径穿越。
2. `harness/base.py`：`send` / 队列 / 合并 / `user` 事件带附件；统一在文字末尾附「附件（已保存在项目里，可以直接读取）」那段（§1.3）。
3. 四个驱动的原生图片输入（§1.3）。**先用各 CLI 自己的协议定义查证格式**，在回执里写明查证的命令和结论；不支持的那家只靠路径那段。
4. 界面（§1.1）：附件按钮、粘贴图片、拖入文件、附件条、20 MB / 8 个限制和提示、气泡里的附件显示（含日志重放）。
5. 测试：新增 `tests/test_v072_attachments.py`，至少覆盖：
   - upload 存盘路径、文件名清洗、超限报错；
   - send 拒收 uploads 目录外的路径；
   - 合并排队时附件合并；
   - 路由防路径穿越；
   - 四个驱动发出的帧里图片格式正确（用现有 fake 进程的写法，参考 `tests/test_v07_harness_codex.py` 的 `HarnessCase`）；
   - 界面静态检查（按钮 aria-label、文案）。
6. 真机冒烟：用已安装的 CLI 对四家各发一张小 PNG（内容是写着一个词的图），问「图里写的是什么」，回执里记录每家的回复，能看图的应答对，不能看图的应能用路径读到文件。
7. 截图存 `receipts/v072-a1-screenshots/`：附件条（图片+文件）、拖入提示、发送后的气泡，两个主题各至少一张，1440×900。

## 接口（必须严格遵守）
- §1.2 的方法名、参数名、返回结构一字不改。
- 不改已有运行时方法的参数和事件格式（只加可选字段）。
- 不改 `window.orchHost` 的用法。

## 设计规范
- 遵守 `D:/Agents/skills/` 里的 design-ui、design-copywriting、design-typography、design-motion；变量取自 `ui/css/tokens.css`。
- 字重最大 500，不新增颜色值；图标用线稿 SVG。

## 不要做
- 只改：`orch.py`、`harness/*.py`、`ui/js/harness.js`、`ui/css/harness.css`、测试文件。
- 不碰 `electron/`、`ui/index.html`、`ui/css/base.css`、`ui/css/bays.css`（另一张单在改顶栏）。
- 不把文件内容写进日志；不在 `.orch/uploads/` 以外的地方存文件。

## 验收标准
- [ ] `PYTHONUTF8=1 python -m unittest discover -s tests` 除 `test_audio`、`test_demo` 外全部通过
- [ ] 所有 `ui/**/*.js` 通过 `node --check`
- [ ] 回执写明四家协议的查证结论和真机冒烟结果
- [ ] 截图齐全

## 相关文件
- `plans/2026-12-07-v072-spec.md` §1
- `harness/base.py`、`harness/claude.py`、`harness/codex.py`、`harness/agy.py`、`harness/dsh.py`、`harness/pool.py`
