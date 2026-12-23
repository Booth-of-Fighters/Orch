# 派活单：0.7.5 项目文件只读浏览

类型：简单
档位：标准

## 背景
对话页侧栏要显示项目里的文件，只读。这个模块由桌面运行时调用，用户可以点任何文件，所以路径越界和密钥文件必须拦住。

## 要做什么
- 只新建 `harness/project_files.py`，照 `plans/2026-12-23-v075-spec.md` 的 §7.1 实现，接口、文案、数值以那一节为准。
- 测试已经写好，先读测试再写代码。
- 判断越界用 resolve() 之后的真实路径；隐藏目录里的内容也不能靠直接传路径打开。

## 设计规范
- 不涉及

## 不要做
- 不改其他任何文件（测试、index.html、orch.py、别的 js/css 都不动）。别的单正在并行改它们。
- 不加依赖，只用标准库 / 浏览器原生 API。不提交 git。

## 验收标准
- [ ] `python -m unittest tests.test_v075_files -v` 全部通过（在 tests 目录的上一级，即项目根目录运行，命令写成 `python -m unittest discover -s tests -p test_v075_files.py`）
- [ ] 代码风格和旁边的文件一致：紧凑、少注释、注释只写为什么

## 相关文件
- `harness/attachments.py`（同目录代码的写法参考，约 150 行）
- `tests/test_v075_files.py`
