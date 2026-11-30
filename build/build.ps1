# Builds release\ShinobiNexusTranslator.exe (single file; the name stays the same across versions so
# VPN split-tunnel rules keep matching) and
# release\ShinobiNexusTranslator-<version>-portable-win64.zip (folder, data kept next to the exe),
# each with a .sha256 file, then checks both builds with --selftest.
#   powershell -ExecutionPolicy Bypass -File build\build.ps1
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root '.venv\Scripts\python.exe'
$out = Join-Path $root 'build\out'
$release = Join-Path $root 'release'
Set-Location $root

& $py -I -m pip install --disable-pip-version-check -q -r build\requirements-build.txt
if ($LASTEXITCODE) { throw 'pip install failed' }
& $py -I service\run_tests.py
if ($LASTEXITCODE) { throw 'unit tests failed' }
& $py -I build\prepare.py $out
if ($LASTEXITCODE) { throw 'prepare failed' }
$version = (& $py -I -c "import sys; sys.path.insert(0, 'service'); import tlsvc; print(tlsvc.__version__)").Trim()

$env:SNTL_ICON = Join-Path $out 'app.ico'
$env:SNTL_VERSION_FILE = Join-Path $out 'version_info.txt'
Remove-Item -Recurse -Force $release -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force $release | Out-Null

function Invoke-Build($onefile, $dist) {
    $env:SNTL_ONEFILE = $onefile
    & $py -I -m PyInstaller --noconfirm --clean --distpath $dist --workpath (Join-Path $out "work$onefile") build\ShinobiNexusTL.spec
    if ($LASTEXITCODE) { throw "PyInstaller failed (onefile=$onefile)" }
}

function Test-Build($exe, $report) {
    $p = Start-Process -FilePath $exe -ArgumentList '--selftest', "`"$report`"" -Wait -PassThru
    if ($p.ExitCode -ne 0) { Get-Content $report; throw "selftest failed: $exe" }
    Get-Content $report
}

# portable folder -> zip
$distDir = Join-Path $out 'dist-portable'
Invoke-Build '0' $distDir
$app = Join-Path $distDir 'ShinobiNexusTranslator'
Set-Content -Path (Join-Path $app 'portable.txt') -Encoding ascii -Value @(
    'Portable mode: settings, dictionary, models and logs are kept in this folder.',
    'Delete this file to keep them in %LOCALAPPDATA%\ShinobiNexusTL instead.')
Copy-Item README.md, THIRD_PARTY_NOTICES.md $app
Copy-Item -Recurse licenses (Join-Path $app 'licenses')
Test-Build (Join-Path $app 'ShinobiNexusTranslator.exe') (Join-Path $out 'selftest-portable.txt')
foreach ($d in 'data', 'glossary', 'models', 'vendor') {   # left by the selftest: ship a clean folder
    Remove-Item -Recurse -Force (Join-Path $app $d) -ErrorAction SilentlyContinue
}
$zip = Join-Path $release "ShinobiNexusTranslator-$version-portable-win64.zip"
Compress-Archive -Path $app -DestinationPath $zip -CompressionLevel Optimal

# single exe
$distOne = Join-Path $out 'dist-onefile'
Invoke-Build '1' $distOne
$exe = Join-Path $release 'ShinobiNexusTranslator.exe'
Copy-Item (Join-Path $distOne 'ShinobiNexusTranslator.exe') $exe
$env:SNTL_DATA_DIR = Join-Path $out 'selftest-data'     # never touch the real %LOCALAPPDATA% data
Test-Build $exe (Join-Path $out 'selftest-onefile.txt')
Remove-Item Env:\SNTL_DATA_DIR
Remove-Item -Recurse -Force (Join-Path $out 'selftest-data') -ErrorAction SilentlyContinue

foreach ($f in Get-ChildItem $release -File) {
    $h = (Get-FileHash $f.FullName -Algorithm SHA256).Hash.ToLower()
    Set-Content -Path "$($f.FullName).sha256" -Encoding ascii -Value "$h  $($f.Name)"
}
Get-ChildItem $release | Select-Object Name, @{n = 'MB'; e = { [math]::Round($_.Length / 1MB, 1) } } | Format-Table -AutoSize
