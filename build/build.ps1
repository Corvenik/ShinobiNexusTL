# Builds into release\:
#   ShinobiNexusTranslator-Setup-<version>.exe         installer (choose folder, shortcuts, Installed apps, uninstaller)
#   ShinobiNexusTranslator-<version>-portable-win64.zip  no install; data kept next to the exe
# with a .sha256 for each. Checks: unit tests, --selftest of the portable build, and a silent
# install -> --selftest -> uninstall of the installer.
#   powershell -ExecutionPolicy Bypass -File build\build.ps1
# Needs Inno Setup 6.3+ (ISCC on PATH, e.g. `scoop install extras/inno-setup`).
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root '.venv\Scripts\python.exe'
$out = Join-Path $root 'build\out'
$release = Join-Path $root 'release'
Set-Location $root
$iscc = (Get-Command ISCC -ErrorAction SilentlyContinue).Source
if (-not $iscc) { throw 'Inno Setup compiler (ISCC) not found' }

& $py -I -m pip install --disable-pip-version-check -q -r build\requirements-build.txt
if ($LASTEXITCODE) { throw 'pip install failed' }
& $py -I service\run_tests.py
if ($LASTEXITCODE) { throw 'unit tests failed' }
& $py -I build\prepare.py $out
if ($LASTEXITCODE) { throw 'prepare failed' }
$version = (& $py -I -c "import sys; sys.path.insert(0, 'service'); import tlsvc; print(tlsvc.__version__)").Trim()
$icon = Join-Path $out 'app.ico'

Remove-Item -Recurse -Force $release -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force $release | Out-Null

function Test-Build($exe, $report, $dataDir) {
    if ($dataDir) { $env:SNTL_DATA_DIR = $dataDir }
    try { $p = Start-Process -FilePath $exe -ArgumentList '--selftest', "`"$report`"" -Wait -PassThru }
    finally { Remove-Item Env:\SNTL_DATA_DIR -ErrorAction SilentlyContinue }
    if ($p.ExitCode -ne 0) { Get-Content $report; throw "selftest failed: $exe" }
    Get-Content $report
}

# 1. App folder (PyInstaller onedir)
$env:SNTL_ICON = $icon
$env:SNTL_VERSION_FILE = Join-Path $out 'version_info.txt'
$dist = Join-Path $out 'dist'
& $py -I -m PyInstaller --noconfirm --clean --distpath $dist --workpath (Join-Path $out 'work') build\ShinobiNexusTL.spec
if ($LASTEXITCODE) { throw 'PyInstaller failed' }
$app = Join-Path $dist 'Shinobi NEXUS Translator'
$appExe = Join-Path $app 'Shinobi NEXUS Translator.exe'        # the app
$helperExe = Join-Path $app 'ShinobiNexusTranslator.exe'       # Fast launch request only (the VPN-tunneled name)
Copy-Item README.md, THIRD_PARTY_NOTICES.md $app
Copy-Item -Recurse licenses (Join-Path $app 'licenses')

# 2. Portable zip (portable.txt keeps data next to the exe)
Set-Content -Path (Join-Path $app 'portable.txt') -Encoding ascii -Value @(
    'Portable mode: settings, dictionary, models and logs are kept in this folder.',
    'Delete this file to keep them in %LOCALAPPDATA%\ShinobiNexusTL instead.')
Test-Build $appExe (Join-Path $out 'selftest-portable.txt') $null
# Fast launch helper, started the way the app starts it (no request reaches DMM: its folder is empty)
& $py -I build\check_helper.py $helperExe $out
if ($LASTEXITCODE) { throw 'helper check failed' }
Remove-Item -Recurse -Force (Join-Path $out 'empty-appdata'), (Join-Path $out 'helper-data') -ErrorAction SilentlyContinue
foreach ($d in 'data', 'glossary', 'models', 'vendor') {   # left by the selftest: ship a clean folder
    Remove-Item -Recurse -Force (Join-Path $app $d) -ErrorAction SilentlyContinue
}
Compress-Archive -Path $app -DestinationPath (Join-Path $release "ShinobiNexusTranslator-$version-portable-win64.zip") -CompressionLevel Optimal

# 3. Installer (same folder, without portable.txt)
& $iscc /Q "/DAppVersion=$version" "/DSourceDir=$app" "/DIconFile=$icon" "/DOutDir=$release" build\installer.iss
if ($LASTEXITCODE) { throw 'Inno Setup failed' }
$setup = Join-Path $release "ShinobiNexusTranslator-Setup-$version.exe"

# 4. Installer check: silent per-user install into a temp folder, selftest, silent uninstall
$testDir = Join-Path $out 'install-test'
$uninstKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{8F2C5E1A-4B7D-4E39-9A61-3C0D2B7E5F14}_is1'
$machineKey = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\{8F2C5E1A-4B7D-4E39-9A61-3C0D2B7E5F14}_is1'
if ((Test-Path $uninstKey) -or (Test-Path $machineKey)) {
    # Same AppId as a real install on this PC: a test install + uninstall would take over and then
    # delete that install's Installed apps entry. Never touch a real install.
    Write-Warning 'The app is installed on this PC: skipping the install/uninstall test.'
} else {
$p = Start-Process $setup -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/CURRENTUSER', "/DIR=`"$testDir`"", '/TASKS=""' -Wait -PassThru
if ($p.ExitCode -ne 0) { throw "silent install failed ($($p.ExitCode))" }
if (-not (Test-Path $uninstKey)) { throw 'no Installed apps entry after install' }
"installed: $((Get-ItemProperty $uninstKey).DisplayName) $((Get-ItemProperty $uninstKey).DisplayVersion)"
Test-Build (Join-Path $testDir 'Shinobi NEXUS Translator.exe') (Join-Path $out 'selftest-installed.txt') (Join-Path $out 'selftest-data')
Start-Process (Join-Path $testDir 'unins000.exe') -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART' -Wait
for ($i = 0; $i -lt 60 -and ((Test-Path $uninstKey) -or (Test-Path (Join-Path $testDir 'Shinobi NEXUS Translator.exe'))); $i++) { Start-Sleep -Milliseconds 500 }
if (Test-Path $uninstKey) { throw 'Installed apps entry still present after uninstall' }
"uninstalled cleanly"
Remove-Item -Recurse -Force $testDir, (Join-Path $out 'selftest-data') -ErrorAction SilentlyContinue
}

foreach ($f in Get-ChildItem $release -File) {
    $h = (Get-FileHash $f.FullName -Algorithm SHA256).Hash.ToLower()
    Set-Content -Path "$($f.FullName).sha256" -Encoding ascii -Value "$h  $($f.Name)"
}
Get-ChildItem $release | Select-Object Name, @{n = 'MB'; e = { [math]::Round($_.Length / 1MB, 1) } } | Format-Table -AutoSize
