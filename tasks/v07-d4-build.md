# 派活单：0.7 打包——PyInstaller 运行时 + electron-builder

类型：简单
档位：中（脚本和配置，步骤写死了；要实际跑通）

## 背景
规范 `plans/2026-12-06-v07-spec.md` §10。现在的 `build.ps1` 用 PyInstaller 打 pywebview 桌面版 + Inno Setup 安装包，要改成 Electron。

## 要做什么
1. `build/orch.spec` 改成只打运行时 `orch-runtime.exe`（console=False 也可以，但 stdout/stdin 必须可用——用 `console=True` + Electron 起子进程时 `windowsHide: true`）：hiddenimports 去掉 `webview.*`、`console`、`chat`，加 `harness`、`harness.*`、`procs`、`roles`、`runtime_bridge`；datas 带 `ui/`、`assets/`（不含 `assets/vendor/xterm`）、`skills/`、`templates/`、`VERSION`、`dsh-headless.patch.yml`；排除 pywebview、pythonnet、pystray、pywinpty。
2. `electron/package.json` 加 electron-builder 配置（`build` 字段）：appId `io.github.nitrobenzene05.orch`、productName `Orch`、win target `nsis` + `zip`、只 x64、`electronLanguages: ["zh-CN", "en-US"]`、`extraResources` 把 PyInstaller 产物目录放到 `resources/runtime/`、nsis：`oneClick: false`、`perMachine: false`、安装到 `%LOCALAPPDATA%\Programs\Orch`、中文 / 英文安装界面、桌面快捷方式可选；产物名 `Orch-Setup-${version}-win64.exe` / `Orch-Portable-${version}-win64.zip`，输出到仓库 `dist/`。版本号从仓库根 `VERSION` 读（build.ps1 写进 package.json 的 version）。
3. `build.ps1` 改写：检查依赖（python、pyinstaller、node、npm）→ 跑测试（同 CI 列表）→ PyInstaller → 隐私扫描（`build/check_privacy.py` 扫运行时目录）→ `icacls` 完整性级别步骤保留 → `npm ci`（electron 目录）→ `npx electron-builder --win` → 冒烟 `dist/win-unpacked/Orch.exe --smoke`（退出码 0）→ 输出 SHA-256。不再需要 Inno Setup（`build/installer.iss` 删除）。
4. 覆盖安装 0.6.x：nsis 安装前检测并结束运行中的旧 `orch-desk.exe`（提示用户）；开机自启注册表项改指向新 exe；旧版 Inno 卸载项清理（`HKCU\...\Uninstall\Orch_is1` 之类，按实际键名）。
5. `.github/workflows/build-windows.yml`：装 Node 20+，跑新的 `build.ps1`，上传两个产物。
6. 版本号改为 `0.7.0`（`VERSION`）。

## 不要做
- 不改应用代码（`orch.py`、`harness/`、`electron/main.js` 等）；`electron/package.json` 只加 build 配置和版本。
- 不提交 `dist/`、`node_modules/`。

## 验收标准
- [ ] 本机 `powershell -ExecutionPolicy Bypass -File .\build.ps1` 跑通，生成两个产物，冒烟退出码 0（回执贴最后 20 行输出）
- [ ] 回执写安装包大小、解压后大小
- [ ] `python -m unittest discover -s tests -p "test_release.py"` 通过（按新打包方式更新它的断言，改了哪些列在回执里）

## 相关文件
- `build.ps1`、`build/orch.spec`、`build/installer.iss`、`build/check_privacy.py`、`.github/workflows/build-windows.yml`
- `plans/2026-12-06-v07-spec.md` §10
