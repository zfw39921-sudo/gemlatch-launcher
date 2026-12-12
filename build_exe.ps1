#requires -Version 5.1
<#
.SYNOPSIS
    使用 PyInstaller 将 GemLatch MCP 启动器打包为独立单文件 GemLatch启动器.exe。
.DESCRIPTION
    自动使用项目 .venv（并自动按需安装 pyinstaller），导出矢量图标为 .ico，
    排除无用的大型 Qt 模块（WebEngine / QML / Quick / 3D 等）以大幅减小单文件体积。
#>
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $RootDir

$VenvPy = Join-Path $RootDir '.venv\Scripts\python.exe'
if (-not (Test-Path $VenvPy)) {
    throw "未找到虚拟环境 $VenvPy，请先创建 .venv 并安装 requirements.txt。"
}

Write-Host '[1/4] 检查 PyInstaller 打包依赖...' -ForegroundColor Cyan
& $VenvPy -c "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('PyInstaller') else 1)"
if ($LASTEXITCODE -ne 0) {
    Write-Host '正在安装 PyInstaller 到项目 .venv...' -ForegroundColor Yellow
    if (Get-Command uv -ErrorAction SilentlyContinue) {
        & uv pip install --python $VenvPy pyinstaller
    } else {
        & $VenvPy -m pip install pyinstaller
    }
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller 安装失败。' }
}

Write-Host '[2/4] 生成高分屏应用图标 (assets\app.ico)...' -ForegroundColor Cyan
$AssetsDir = Join-Path $RootDir 'assets'
New-Item -ItemType Directory -Force -Path $AssetsDir | Out-Null
$IconPath = Join-Path $AssetsDir 'app.ico'
$env:QT_QPA_PLATFORM = 'offscreen'
& $VenvPy -c "import sys; from PySide6.QtWidgets import QApplication; from launcher.ui.icons import save_ico_file; app = QApplication(sys.argv); save_ico_file(r'$IconPath')"
Remove-Item Env:QT_QPA_PLATFORM -ErrorAction SilentlyContinue
if ($LASTEXITCODE -ne 0) { throw '生成 app.ico 失败。' }

Write-Host '[3/4] 开始 PyInstaller 单文件打包（精简冗余 Qt 模块）...' -ForegroundColor Cyan
$Excludes = @(
    'PySide6.QtWebEngineCore',
    'PySide6.QtWebEngineWidgets',
    'PySide6.QtWebEngineQuick',
    'PySide6.QtWebChannel',
    'PySide6.QtWebSockets',
    'PySide6.QtQml',
    'PySide6.QtQuick',
    'PySide6.QtQuickWidgets',
    'PySide6.QtPdf',
    'PySide6.QtPdfWidgets',
    'PySide6.QtMultimedia',
    'PySide6.QtMultimediaWidgets',
    'PySide6.Qt3DCore',
    'PySide6.Qt3DRender',
    'PySide6.QtCharts',
    'PySide6.QtDataVisualization',
    'PySide6.QtOpenGL',
    'PySide6.QtOpenGLWidgets',
    'PySide6.QtSql',
    'PySide6.QtTest',
    'PySide6.QtXml',
    'PySide6.QtSvg',
    'PySide6.QtSvgWidgets',
    'PySide6.QtPositioning',
    'PySide6.QtLocation',
    'PySide6.QtSensors',
    'PySide6.QtSerialPort',
    'PySide6.QtBluetooth',
    'PySide6.QtNfc',
    'PySide6.QtDesigner',
    'PySide6.QtHelp',
    'PySide6.QtDBus',
    'PySide6.QtPrintSupport',
    'tkinter',
    'unittest',
    'pydoc'
)

$PyArgs = @(
    '-m', 'PyInstaller',
    '--noconfirm',
    '--clean',
    '--onefile',
    '--windowed',
    '--name', 'GemLatch启动器',
    '--icon', $IconPath
)
foreach ($mod in $Excludes) {
    $PyArgs += @('--exclude-module', $mod)
}
$PyArgs += 'main.py'

& $VenvPy @PyArgs
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller 打包失败。' }

$OutExe = Join-Path $RootDir 'dist\GemLatch启动器.exe'
if (-not (Test-Path $OutExe)) {
    throw "未找到预期产物：$OutExe"
}

$SizeMB = [Math]::Round((Get-Item $OutExe).Length / 1MB, 1)
Write-Host "[4/4] 打包完成：$OutExe (${SizeMB} MB)" -ForegroundColor Green
Write-Host '提示：可直接将 dist\GemLatch启动器.exe 固定到 Windows 任务栏，config.json 会自动保存在同目录。' -ForegroundColor Gray
