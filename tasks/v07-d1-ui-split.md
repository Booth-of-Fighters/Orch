# 派活单：把 dashboard.html 拆成 ui/ 目录（只搬代码，不改逻辑和样式）

类型：简单
档位：中（量大但机械；要保证一像素不变）

## 背景
`dashboard.html` 有 7200 行，后面几张界面单要并行改它，必须先拆开。规范见 `plans/2026-12-06-v07-spec.md` §7.1。

## 要做什么
1. 新建 `ui/index.html`，以及 §7.1 列出的 `ui/css/*.css` 和 `ui/js/*.js`。按代码所属的功能分到对应文件（星空 → `cosmos.*`，看板泳道 / 任务卡 → `board.*`，驾驶舱 / 立绘 → `bays.*`，协作流转图 → `flow.*`，弹窗 → `dialogs.*`，设置 → `settings.js`，安装中心 / 环境自检 → `install.js`，指挥席抽屉 → `commander.js`，设计变量 → `tokens.css`，动效关键帧和减弱动效 → `motion.css`，其余入口和公共函数 → `app.js` / `base.css`）。分不清的放 `app.js` / `base.css`。
2. **CSS 的先后顺序和 JS 的执行顺序必须和原文件完全一致**：`index.html` 里 `<link rel="stylesheet" href="/ui/css/...">` 和 `<script src="/ui/js/..."></script>` 按原来出现的顺序排；拆的时候是「按顺序切段」，不要把后面的规则挪到前面。不用 ES module，不引入任何打包工具。
3. **不改 `orch.py`**（另一张单同时在改它，`/ui/` 路由由那张单加）。**暂时保留 `dashboard.html` 不删**（后面的单删）。`build/orch.spec` 的 datas 加上 `ui` 目录。
4. 测试：所有读 `dashboard.html` 的测试改成 `from _ui import ui_source` 再用 `ui_source()`（助手已写好：`tests/_ui.py`，它会把 css 包进 `<style>`、js 包进 `<script>` 拼回整段，原来的正则照样能用）。需要 `sys.path.insert(0, str(Path(__file__).resolve().parent))` 才能导入 `_ui`。

## 接口（必须严格遵守）
- 资源路径一律写成以 `/ui/` 开头的绝对路径（例如 `/ui/css/tokens.css`），服务端路由由另一张单按这个前缀提供。
- 原文件里引用的 `/assets/...`（字体、立绘）路径不变。

## 不要做
- **不改任何一行逻辑、样式、文案。** 只搬家。发现 bug 写进回执，不要顺手修。
- 只改 `ui/`、`build/orch.spec` 的 datas、`tests/` 里读页面的那几行。不碰 `orch.py`、`desktop.py`。
- 不要把文件读成整段一次性塞进上下文：用行号区间分段读、分段写。

## 验收标准
- [ ] `python -m unittest discover -s tests` 中除 `test_audio`、`test_demo` 和 `test_v07_*` 外全部通过
- [ ] `python -m unittest tests.test_v07_ui.TestSplit` 通过（在 tests 目录下：`python -m unittest discover -s tests -p "test_v07_ui.py"` 里 TestSplit 两条通过）
- [ ] 回执 notes 列出每个 ui 文件对应原文件的行号区间

## 相关文件
- `dashboard.html`
- `tests/_ui.py`
- `orch.py` 里搜 `dashboard.html`（页面路由）
