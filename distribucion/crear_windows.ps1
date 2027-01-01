# Run with a native x64 Windows Python environment and Inno Setup 6.
param([switch]$SmokeTest)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
    function Assert-Exit([string]$step) {
        if ($LASTEXITCODE -ne 0) { throw "$step exited with $LASTEXITCODE" }
    }
    $bundle = Join-Path $root "dist\orbit_calc_windows"
    $out = Join-Path $root "dist"
    python -m PyInstaller --noconfirm distribucion/orbit_calc_windows.spec
    Assert-Exit "PyInstaller"
    python distribucion/licencias_paquete.py "$bundle\Third-party"
    Assert-Exit "Third-party notices"
    foreach ($p in @("orbit_calc.exe", "orbit_calc_diagnostico.exe", "_internal\ssl\cacert.pem", "_internal\manual\orbit_calc_3_manual.pdf", "_internal\manual\orbit_calc_3_manual_en.pdf")) {
        if (-not (Test-Path (Join-Path $bundle $p))) { throw "Missing $p" }
    }
    # Neither observatory data nor previous catalogue downloads may be included.
    if (Get-ChildItem $bundle -Recurse -File | Where-Object { $_.Name -match '^(mpcorb.*|de440.*\.bsp|configuracion\.json|preferencias_aplicacion\.json|alcdef\.npz|cometels\.txt)$' }) {
        throw "Unexpected personal configuration or catalogue in package"
    }
    $iscc = Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6\ISCC.exe"
    if (-not (Test-Path $iscc)) { $iscc = (Get-Command ISCC.exe -ErrorAction Stop).Source }
    & $iscc "/DBundleDir=$bundle" "/DOutputPath=$out" "distribucion\orbit_calc_windows.iss"
    Assert-Exit "Inno Setup"
    $setup = Join-Path $out "orbit-calc_3.0-preview4_windows_x64.exe"
    if (-not (Test-Path $setup)) { throw "Installer not produced" }

    if ($SmokeTest) {
        # Use a throw-away directory; never read the operator's configured data.
        $test = Join-Path ([System.IO.Path]::GetTempPath()) ("orbit-calc-test-" + [guid]::NewGuid())
        New-Item -ItemType Directory -Path $test | Out-Null
        $env:ORBIT_CALC_DATA_DIR = "$test\datos"
        $env:ORBIT_CALC_CONFIG_DIR = "$test\config"
        $env:QT_QPA_PLATFORM = "offscreen"
        $env:OPENBLAS_NUM_THREADS = "1"
        $installed = "$test\instalado"
        $proc = Start-Process $setup -ArgumentList "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /DIR=`"$installed`" /LOG=`"$test\setup.log`"" -Wait -PassThru
        if ($proc.ExitCode -ne 0) { Get-Content "$test\setup.log" -Tail 100; throw "Install failed: $($proc.ExitCode)" }
        foreach ($lang in @("es","en")) {
            $env:ORBIT_CALC_LANGUAGE = $lang
            & "$installed\orbit_calc_diagnostico.exe" --smoke-test
            Assert-Exit "Installed smoke test ($lang)"
        }
        # The GUI entrypoint has no console; ensure it can run too.
        $proc = Start-Process "$installed\orbit_calc.exe" -ArgumentList "--smoke-test" -Wait -PassThru
        if ($proc.ExitCode -ne 0) { throw "GUI smoke test failed: $($proc.ExitCode)" }
        # The uninstaller must leave the user-selected data directory intact.
        New-Item -ItemType Directory -Force -Path $env:ORBIT_CALC_DATA_DIR | Out-Null
        Set-Content "$env:ORBIT_CALC_DATA_DIR\preserve.txt" "personal-data"
        $proc = Start-Process "$installed\unins000.exe" -ArgumentList "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART" -Wait -PassThru
        if ($proc.ExitCode -ne 0 -or -not (Test-Path "$env:ORBIT_CALC_DATA_DIR\preserve.txt")) { throw "Uninstall or data preservation failed" }
        Write-Host "Windows installer smoke tests passed (Spanish and English; data preserved)."
    }
    $sha = (Get-FileHash -Algorithm SHA256 $setup).Hash.ToLower()
    "$sha  $(Split-Path -Leaf $setup)" | Set-Content -Encoding ascii "$setup.sha256"
    Write-Host "Installer: $setup"
} finally {
    Pop-Location
}
