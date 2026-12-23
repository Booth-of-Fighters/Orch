# 派活单：0.7.5 读取 Claude 自己存的会话

类型：简单
档位：标准

## 背景
orch 要列出 Claude 应用在这个项目里的会话，让用户选一个接着做。Claude 把会话存成 `~/.claude/projects/<slug>/<会话 id>.jsonl`。

## 要做什么
- 只新建 `harness/claude_sessions.py`，照 `plans/2026-12-23-v075-spec.md` 的 §7.2 实现，接口、文案、数值以那一节为准。
- 测试已经写好，先读测试再写代码。
- 不要读用户真实的 `~/.claude` 目录，测试里有假数据；里面是私人对话。
- 判断行类型先看便宜的条件，文件大时别对无关的行做多余工作（大多数行都是很长的工具结果）。

## 设计规范
- 不涉及

## 不要做
- 不改其他任何文件（测试、index.html、orch.py、别的 js/css 都不动）。别的单正在并行改它们。
- 不加依赖，只用标准库 / 浏览器原生 API。不提交 git。

## 验收标准
- [ ] `python -m unittest tests.test_v075_claude_sessions -v` 全部通过（在 tests 目录的上一级，即项目根目录运行，命令写成 `python -m unittest discover -s tests -p test_v075_claude_sessions.py`）
- [ ] 代码风格和旁边的文件一致：紧凑、少注释、注释只写为什么

## 相关文件
- `tests/test_v075_claude_sessions.py`
