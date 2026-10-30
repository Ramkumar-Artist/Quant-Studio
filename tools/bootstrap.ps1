# ---------------------------------------------------------------
#  Quant Studio - Windows bootstrap: puts a portable Python into
#  runtime\python. No Python needs to be installed on the machine.
#  Uses an offline archive from wheelhouse\ when present, otherwise
#  downloads the pinned build and checks its SHA-256 (runtime.lock).
# ---------------------------------------------------------------
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"     # Invoke-WebRequest is much faster without the progress bar
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$lock = @{}
Get-Content "runtime.lock" | Where-Object { $_ -match "^[^#].*=" } | ForEach-Object {
    $k, $v = $_ -split "=", 2; $lock[$k.Trim()] = $v.Trim()
}

$arch = if ($env:PROCESSOR_ARCHITECTURE -eq "ARM64") { "aarch64" } else { "x86_64" }
$triple = "$arch-pc-windows-msvc"
$expected = $lock[$triple]
if (-not $expected) { throw "No portable Python build listed for $triple in runtime.lock" }

$name = "cpython-$($lock.python)+$($lock.release)-$triple-install_only.tar.gz"
$bundle = Join-Path $root ("wheelhouse\windows-" + $env:PROCESSOR_ARCHITECTURE.ToLower() + "\python-runtime.tar.gz")
New-Item -ItemType Directory -Force "runtime" | Out-Null
$archive = Join-Path $root "runtime\$name"

if (Test-Path $bundle) {
    Write-Host "[setup] Using offline Python from $bundle"
    Copy-Item $bundle $archive -Force
} else {
    $url = "$($lock.base_url)/$($lock.release)/" + $name.Replace("+", "%2B")
    Write-Host "[setup] Downloading portable Python $($lock.python) ($triple, ~30 MB) ..."
    Invoke-WebRequest -Uri $url -OutFile $archive -UseBasicParsing
}

$actual = (Get-FileHash $archive -Algorithm SHA256).Hash.ToLower()
if ($actual -ne $expected) {
    Remove-Item $archive -Force
    throw "Checksum mismatch for $name (expected $expected, got $actual) - download refused."
}
Write-Host "[setup] Checksum OK - extracting ..."
if (Test-Path "runtime\python") { Remove-Item "runtime\python" -Recurse -Force }
tar -xzf $archive -C runtime
Remove-Item $archive -Force
if (-not (Test-Path "runtime\python\python.exe")) { throw "Extraction failed: runtime\python\python.exe missing" }
Write-Host "[setup] Portable Python ready in runtime\python"
