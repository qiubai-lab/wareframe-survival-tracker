$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    throw 'Create the virtual environment first (see README.md).'
}
New-Item -Path build -ItemType Directory -Force | Out-Null
& $python -c "from quick_tunnel import prepare_client; print('Verified:', prepare_client())"
if ($LASTEXITCODE -ne 0) { throw 'Cloudflared download or verification failed.' }
& $python -c "from ui import icon_image, MINT; icon_image('logo', MINT, 96).save('build/monitor.ico', sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(96,96)])"
if ($LASTEXITCODE -ne 0) { throw 'Icon generation failed.' }
& $python -m PyInstaller --noconfirm --onefile --windowed --name WFMonitor-v7.6.1 --noupx --icon "build/monitor.ico" --add-data "hud.npz;." --add-data "web;web" --add-data "build/cloudflared.exe;." --add-data "docs/cloudflared-LICENSE.txt;." --collect-submodules winrt app.py
if ($LASTEXITCODE -ne 0) { throw 'Build failed.' }
