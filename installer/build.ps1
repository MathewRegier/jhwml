$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot\..
$version = python -B -c "import sys; sys.path.insert(0,'tools'); from launcher_version import VERSION; print(VERSION)"
$env:JHWML_STAGE = Join-Path $env:TEMP ('jhwml-public-mods-' + [guid]::NewGuid().ToString())
python tools/sync_bridge.py
if ($LASTEXITCODE -ne 0) { throw 'Bridge preparation failed' }
python -c "import os, shutil, pathlib; src=pathlib.Path('mods'); dest=pathlib.Path(os.environ['JHWML_STAGE']); dest.mkdir(parents=True); skip={'jimbobs-builder','jimbobs-level-cloner'};
[shutil.copytree(p, dest/p.name) if p.is_dir() else shutil.copy2(p, dest/p.name) for p in src.iterdir() if p.name not in skip and not p.name.startswith('.')]
print(dest)"
if ($LASTEXITCODE -ne 0) { throw 'Could not stage mods' }
python -c "import PyInstaller" 
if ($LASTEXITCODE -ne 0) { python -m pip install --disable-pip-version-check pyinstaller }
python -m PyInstaller --noconfirm --clean --distpath dist/launcher-$version --windowed --onefile --noupx --name "JHWML - Mod Launcher" `
  --icon installer\icon.ico `
  --paths tools `
  --hidden-import build_compat `
  --hidden-import packager `
  --hidden-import mod_store `
  --hidden-import launcher_update `
  --hidden-import launcher_diag `
  --hidden-import launcher_version `
  --add-data "core;core" `
  --add-data "$env:JHWML_STAGE;mods" `
  --add-data "tools\build_compat.py;tools" `
  --add-data "tools\game-manifest.json;tools" `
  --add-data "tools\packager.py;tools" `
  --add-data "tools\mod_store.py;tools" `
  --add-data "tools\launcher_update.py;tools" `
  --add-data "tools\launcher_diag.py;tools" `
  --add-data "tools\launcher_version.py;tools" `
  --add-data "installer\icon.ico;installer" `
  --add-data "installer\icon.png;installer" `
  --add-data "node_modules\ws;node_modules\ws" `
  installer\app.py
if ($LASTEXITCODE -ne 0) { throw "Launcher build failed" }
Write-Output "Built: $PWD\dist\launcher-0.4.0\JHWML - Mod Launcher.exe"
