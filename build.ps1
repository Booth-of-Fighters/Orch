$ErrorActionPreference = 'Stop'
$utf8 = [Text.UTF8Encoding]::new($false)

function Get-OrchPython {
    if ($env:ORCH_PYTHON) {
        return (Get-Command -Name $env:ORCH_PYTHON -CommandType Application | Select-Object -First 1).Source
    }

    $defaultPython = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python313\python.exe'
    $launcher = Get-Command py.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($launcher) {
        try {
            $executable = & $launcher.Source -3.13 -c 'import sys; print(sys.executable)' 2>$null
            if ($LASTEXITCODE -eq 0 -and $executable) {
                return $executable
            }
        } catch {
            Write-Verbose "py -3.13: $_"
        }
    }

    if (Test-Path -LiteralPath $defaultPython -PathType Leaf) {
        return $defaultPython
    }
    $pythonOnPath = Get-Command python.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($pythonOnPath) {
        return $pythonOnPath.Source
    }
    throw '找不到 Python 3.13。请检查 py -3.13、PATH，或设置 ORCH_PYTHON。'
}

function Get-Tool([string]$Name) {
    # PATH 里可能有好几份（如 CI 机器上的 hostedtoolcache 和系统自带的 node），取第一份。
    $tool = Get-Command -Name $Name -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $tool) {
        throw "找不到 $Name。请先安装并把它放进 PATH。"
    }
    return $tool.Source
}

function Invoke-Checked([string]$Program, [string[]]$Arguments) {
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$Program $($Arguments -join ' ') 退出码为 $LASTEXITCODE。"
    }
}

function Set-IntegrityLevel([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path)) { return }
    $item = Get-Item -LiteralPath $Path -Force
    if ($item.PSIsContainer) {
        & icacls $Path /setintegritylevel '(OI)(CI)M' /T /C /Q | Out-Null
    } else {
        & icacls $Path /setintegritylevel M /C /Q | Out-Null
    }
    if ($LASTEXITCODE -ne 0) { throw "重设 $Path 的完整性级别失败" }
}

function Assert-Runtime([string]$Runtime, [string]$Version) {
    $required = @(
        'orch-runtime.exe',
        '_internal\VERSION',
        '_internal\dsh-headless.patch.yml',
        '_internal\ui\index.html',
        '_internal\ui\js\app.js',
        '_internal\skills\README.md',
        '_internal\templates\demo-project\agents.toml',
        '_internal\templates\demo-project\tasks\hello-orch.md',
        '_internal\assets\fonts\Exo2-Variable.woff2',
        '_internal\assets\brand\icon-64.png',
        '_internal\assets\brand\orch.ico'
    )
    foreach ($relative in $required) {
        $file = Join-Path $Runtime $relative
        if (-not (Test-Path -LiteralPath $file -PathType Leaf)) {
            throw "运行时缺少 $file"
        }
    }
    foreach ($character in @('claude', 'gemini', 'chatgpt', 'deepseek')) {
        foreach ($state in @('idle', 'working', 'done', 'failed')) {
            $sprite = Join-Path $Runtime "_internal\assets\characters\$character\$state.webp"
            if (-not (Test-Path -LiteralPath $sprite -PathType Leaf)) {
                throw "运行时缺少立绘 $sprite"
            }
        }
    }
    $xterm = Join-Path $Runtime '_internal\assets\vendor\xterm'
    if (Test-Path -LiteralPath $xterm) {
        throw "运行时不应包含 $xterm"
    }
    $bundledVersion = (Get-Content -LiteralPath (Join-Path $Runtime '_internal\VERSION') -Raw -Encoding UTF8).Trim()
    if ($bundledVersion -cne $Version) {
        throw "运行时 VERSION 为 $bundledVersion，应为 $Version。"
    }
    $metadata = [Diagnostics.FileVersionInfo]::GetVersionInfo((Join-Path $Runtime 'orch-runtime.exe'))
    if ($metadata.ProductName -cne 'Orch' -or $metadata.FileVersion -cne $Version) {
        throw "Windows 文件版本应为 Orch $Version，发现 $($metadata.ProductName) $($metadata.FileVersion)。"
    }
    Write-Host '通过  运行时内容、立绘和版本资源'
}

function Invoke-SmokeTest([string]$Unpacked, [string]$Version) {
    $exe = Join-Path $Unpacked 'Orch.exe'
    if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) {
        throw "打包产物缺少 $exe"
    }
    $metadata = [Diagnostics.FileVersionInfo]::GetVersionInfo($exe)
    if ($metadata.ProductName -cne 'Orch' -or $metadata.FileVersion -cne $Version) {
        throw "Windows 文件版本应为 Orch $Version，发现 $($metadata.ProductName) $($metadata.FileVersion)：$exe"
    }
    $runtime = Join-Path $Unpacked 'resources\runtime\orch-runtime.exe'
    if (-not (Test-Path -LiteralPath $runtime -PathType Leaf)) {
        throw "打包产物缺少 $runtime"
    }
    $locale = Join-Path $Unpacked 'locales'
    if (-not (Test-Path -LiteralPath (Join-Path $locale 'zh-CN.pak') -PathType Leaf) -or
        -not (Test-Path -LiteralPath (Join-Path $locale 'en-US.pak') -PathType Leaf)) {
        throw '打包产物缺少 zh-CN / en-US 语言包。'
    }

    $tempRoot = (Resolve-Path -LiteralPath $env:TEMP).ProviderPath
    $smokeDir = Join-Path $tempRoot ("Orch-Smoke-" + [Guid]::NewGuid().ToString('N'))
    $previousAppDir = $env:ORCH_APP_DIR
    $previousPythonEncoding = $env:PYTHONIOENCODING
    New-Item -Path $smokeDir -ItemType Directory | Out-Null
    try {
        $env:ORCH_APP_DIR = Join-Path $smokeDir 'app'
        $env:PYTHONIOENCODING = 'utf-8'
        $userDataDir = Join-Path $smokeDir 'profile'
        $process = Start-Process -FilePath $exe -WorkingDirectory $Unpacked -WindowStyle Hidden -Wait -PassThru `
            -ArgumentList "--smoke --user-data-dir=$userDataDir"
        try {
            if ($process.ExitCode -ne 0) {
                throw "Orch.exe --smoke 退出码为 $($process.ExitCode)。"
            }
        } finally {
            $process.Dispose()
        }
        Start-Sleep -Milliseconds 300
        $leftover = Get-CimInstance Win32_Process -Filter "Name='orch-runtime.exe'" -ErrorAction SilentlyContinue |
            Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($Unpacked, [StringComparison]::OrdinalIgnoreCase) }
        if ($leftover) {
            throw "Orch.exe --smoke 退出后仍有运行时进程：$($leftover.ProcessId -join ', ')"
        }
        Write-Host '通过  Orch.exe --smoke（退出码 0，无残留运行时进程）'
    } finally {
        $env:ORCH_APP_DIR = $previousAppDir
        $env:PYTHONIOENCODING = $previousPythonEncoding
        $created = Get-Item -LiteralPath $smokeDir -Force -ErrorAction SilentlyContinue
        if ($created -and $created.FullName -eq $smokeDir -and $created.PSIsContainer -and
            -not ($created.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            Remove-Item -LiteralPath $created.FullName -Recurse -Force
        }
    }
}

Push-Location -LiteralPath $PSScriptRoot
try {
    foreach ($inputFile in @('VERSION', 'templates/demo-project/agents.toml',
                             'templates/demo-project/README.md', 'templates/demo-project/tasks/hello-orch.md')) {
        if (-not (Test-Path -LiteralPath $inputFile -PathType Leaf)) {
            throw "缺少 release-core 交付文件 $inputFile。请先完成 release-core。"
        }
    }
    $version = (Get-Content -LiteralPath 'VERSION' -Raw -Encoding UTF8).Trim()
    if ($version -notmatch '^[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}$' -or
        ($version.Split('.') | Where-Object { [int]$_ -gt 65535 })) {
        throw 'VERSION 应为 major.minor.patch，三段分别使用 0 至 65535 的整数。'
    }

    # 只拦从本仓库 dist\ 里跑起来的进程（它们会占用产物）；已安装的旧版在别的目录，不影响打包。
    $distRoot = (Join-Path $PSScriptRoot 'dist')
    $running = Get-Process -Name 'Orch', 'orch-desk', 'orch-runtime' -ErrorAction SilentlyContinue |
        Where-Object { $_.Path -and $_.Path.StartsWith($distRoot, [System.StringComparison]::OrdinalIgnoreCase) }
    if ($running) {
        throw "Orch 还在运行（$($running.Id -join ', ')）。先关掉它再打包，否则产物会被占用。"
    }

    $python = Get-OrchPython
    Write-Host "使用 Python $python"
    $checkPython = @'
import os, sys, sysconfig
if sysconfig.get_platform() != 'win-amd64':
    raise SystemExit('Windows x64 Python is required')
if not os.environ.get('ORCH_PYTHON') and sys.version_info[:2] != (3, 13):
    raise SystemExit('Python 3.13 is required by default')
'@
    Invoke-Checked $python @('-c', $checkPython)

    $checkDeps = @'
from importlib.util import find_spec
dependencies = {
    'pyinstaller': 'PyInstaller',
    'Pillow': 'PIL',
}
print(' '.join(package for package, module in dependencies.items() if find_spec(module) is None))
'@
    $missing = Invoke-Checked $python @('-c', $checkDeps)
    if ($missing) {
        throw "缺少构建依赖。请运行 $python -m pip install $missing"
    }

    $node = Get-Tool 'node.exe'
    $nodeVersion = (& $node --version).Trim()
    if ($nodeVersion -notmatch '^v(\d+)\.' -or [int]$Matches[1] -lt 20) {
        throw "Node 需要 20 或更高，当前是 $nodeVersion。"
    }
    $npm = Get-Tool 'npm.cmd'
    $npx = Get-Tool 'npx.cmd'
    $npmVersion = (& $npm --version).Trim()
    Write-Host "使用 Node $nodeVersion / npm $npmVersion"
    Write-Host '通过  构建依赖检查'

    $tests = @(
        'tests.test_accounts', 'tests.test_settings_api',
        'tests.test_dashboard', 'tests.test_desktop_core', 'tests.test_desktop_shell',
        'tests.test_flow_layout', 'tests.test_follow', 'tests.test_glass_ui', 'tests.test_history',
        'tests.test_lanes', 'tests.test_privacy_scan', 'tests.test_release', 'tests.test_skills_note',
        'tests.test_threads', 'tests.test_v06_backend', 'tests.test_v06_ui', 'tests.test_vram'
    )
    $env:PYTHONUTF8 = '1'
    Invoke-Checked $python (@('-m', 'unittest', '-v') + $tests)
    Write-Host '通过  单元测试'

    Invoke-Checked $python @('build/gen_icon.py')
    Invoke-Checked $python @('-m', 'PyInstaller', '--noconfirm', '--clean', 'build/orch.spec')

    $dist = Join-Path $PSScriptRoot 'dist'
    $runtime = Join-Path $dist 'OrchRuntime'
    Assert-Runtime $runtime $version
    # 项目目录可能被 Codex 沙箱标成 Low 完整性级别，打出来的 exe 会继承它，
    # 启动后只能写 Low 标记的目录（%TEMP%、项目外都写不了）。把产物重设为 Medium。
    Set-IntegrityLevel $runtime
    Invoke-Checked $python @('build/check_privacy.py', $runtime)
    Write-Host '通过  隐私扫描'

    # 版本号只在仓库根 VERSION 维护，打包前同步给 Electron。
    $syncVersion = @'
import json
from pathlib import Path
version = Path('VERSION').read_text(encoding='utf-8').strip()
for name in ('package.json', 'package-lock.json'):
    path = Path('electron') / name
    data = json.loads(path.read_text(encoding='utf-8'))
    data['version'] = version
    root_package = data.get('packages', {}).get('')
    if isinstance(root_package, dict):
        root_package['version'] = version
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
'@
    Invoke-Checked $python @('-c', $syncVersion)

    $env:CSC_IDENTITY_AUTO_DISCOVERY = 'false'
    Push-Location -LiteralPath (Join-Path $PSScriptRoot 'electron')
    try {
        Invoke-Checked $npm @('ci')
        Invoke-Checked $npx @('electron-builder', '--win', '--x64')
    } finally {
        Pop-Location
    }

    $unpacked = Join-Path $dist 'win-unpacked'
    $setup = Join-Path $dist "Orch-Setup-$version-win64.exe"
    $portable = Join-Path $dist "Orch-Portable-$version-win64.zip"
    foreach ($artifact in @($setup, $portable)) {
        if (-not (Test-Path -LiteralPath $artifact -PathType Leaf)) {
            throw "electron-builder 没有生成 $artifact"
        }
    }
    # 同上：产物在项目目录里生成，会继承 Low 完整性级别，本机直接运行安装包会写不了 %TEMP%
    Set-IntegrityLevel $unpacked
    Invoke-SmokeTest $unpacked $version
    foreach ($artifact in @($setup, $portable)) {
        Set-IntegrityLevel $artifact
    }

    $setupItem = Get-Item -LiteralPath $setup
    $portableItem = Get-Item -LiteralPath $portable
    $unpackedSize = (Get-ChildItem -LiteralPath $unpacked -Recurse -File | Measure-Object -Property Length -Sum).Sum
    Write-Host ("安装包 {0}：{1:N1} MB" -f $setupItem.Name, ($setupItem.Length / 1MB))
    Write-Host ("便携包 {0}：{1:N1} MB" -f $portableItem.Name, ($portableItem.Length / 1MB))
    Write-Host ("解压后 win-unpacked：{0:N1} MB" -f ($unpackedSize / 1MB))

    $hashes = foreach ($artifact in @($setupItem, $portableItem)) {
        $hash = (Get-FileHash -LiteralPath $artifact.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
        "{0}  {1}" -f $hash, $artifact.Name
        [PSCustomObject]@{ Name = $artifact.Name; Sha256 = $hash }
    }
    $sumFile = Join-Path $dist "SHA256SUMS-$version.txt"
    $sumLines = @($hashes | Where-Object { $_ -is [string] })
    [IO.File]::WriteAllLines($sumFile, $sumLines, $utf8)
    foreach ($entry in ($hashes | Where-Object { $_ -is [PSCustomObject] })) {
        Write-Host ("SHA-256 {0}  {1}" -f $entry.Sha256, $entry.Name)
    }
    Write-Host "已生成 $sumFile"
    Write-Host '打包完成。'
} catch {
    Write-Error $_ -ErrorAction Continue
    exit 1
} finally {
    Pop-Location
}
exit 0
