# 派活单：Harness 模型选择后端——models / set_model / set_default_model 与四个驱动传模型

类型：复杂
档位：中（接口已写死，要改运行时、会话池和四个驱动，并实测 agy / codex / dsh 的模型参数）

## 背景
0.7.1 要让用户在对话栏里给每个 AI 选模型，并设本机默认模型。规范见 `plans/2026-12-07-v071-spec.md` §1（只读 §1 和 §4）。界面由别的单做，这张只做后端。

## 要做什么
1. 按 §1.1–§1.4 在 `orch.py` 的 `_RuntimeHarness` 里实现 `models`、`set_model`、`set_default_model`，加进 `_HARNESS_METHODS`；`list` 每行补 `model / selected / default / cli`。存储键都放 `state.json`（`AppState`）：`harness_model`、`harness_default_models`、`harness_recent_models`、`harness_model_catalog`、`harness_last_model`。写法照现有 `set_permission`（`app._mutex`、`app._write_lock()`、`_refresh`、`_save`）。
2. 按 §1.5 改 `harness/__init__.py`（`make_session` 加 `model=None`）、`harness/base.py`（`Session` 加 `model`，init 成功时能拿到实际模型和可选清单 `available_models`）、`harness/pool.py`（`_models`、`model()`、`set_model()`，重建判断同时比较权限和模型）、`harness/claude.py`、`harness/codex.py`、`harness/agy.py`、`harness/dsh.py`。
3. 实测并在回执 notes 里写清：
   - agy 怎么换模型（ACP 方法名和参数，或启动参数）；`availableModels` 的字段名；
   - codex app-server 有没有 `model/list`，返回什么样；
   - dsh 的 sdk 和 headless 怎么指定模型，有哪些可用的 DeepSeek 模型名；
   - claude `--model` 配合 `--resume` 是否正常。
   实测只发一句很短的话（如「只回复 OK」），不要跑长任务。
4. 新增 `tests/test_v071_models.py`，用伪造 spawn / 伪造池覆盖：
   - 四个驱动在给了 model 时，argv 或握手参数里带上了模型；没给时和现在完全一样；
   - `set_model` 在会话睡眠时不拉起进程，在跑时重启并 resume；
   - 三个方法的存储读写、`null` 清除、模型名校验、最近自定义最多 5 条；
   - `models` 的 options 顺序和去重；
   - `list` 新字段。

## 接口（必须严格遵守）
见 `plans/2026-12-07-v071-spec.md` §1，字段名和返回结构一字不改。

## 设计规范
- 纯后端，不涉及界面 skill。

## 不要做
- 只改：`orch.py`、`harness/*.py`、`tests/test_v071_models.py`，以及因接口变化必须更新的现有 harness 测试。
- 不碰 `ui/`、`electron/`、`roles.py`（另一张单在改界面）。
- 不改 `dispatch / plan / run` 的命令和档位映射；没指定模型时各驱动启动命令必须和现在完全一样。
- 不把 API key 写进任何文件。

## 验收标准
- [ ] `PYTHONUTF8=1 python -m unittest discover -s tests` 除 `test_audio`、`test_demo` 外全部通过
- [ ] 回执 notes 写清第 3 条的四项实测结果
- [ ] 回执列出改了哪些旧测试断言

## 相关文件
- `plans/2026-12-07-v071-spec.md` §1、§4
- `orch.py` 约 4091–4300 行（`_RuntimeHarness`）
- `harness/pool.py`、`harness/base.py`
