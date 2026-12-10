#requires -Version 5.1
<#
.SYNOPSIS
    One-time Windows 10/11 setup for ewb-mcp.

.DESCRIPTION
    Creates a local virtual environment, installs the package (with the optional
    Windows extras), applies the Win98 compatibility shim to WEWB32.EXE, and
    runs the doctor report.

.PARAMETER EwbDir
    Path to the EWB512 folder that contains WEWB32.EXE.  When omitted the
    auto-detected location or the EWB_DIR environment variable is used.

.PARAMETER NoCompat
    Skip the Win98 AppCompat registry flag.

.EXAMPLE
    .\scripts\setup-windows.ps1 -EwbDir 'C:\EWB512'
#>
param(
    [string] $EwbDir,
    [switch] $NoCompat
)

$ErrorActionPreference = 'Stop'
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$projectDir = Split-Path -Parent $scriptDir
$venvDir = Join-Path $projectDir '.venv'
$venvPy = Join-Path $venvDir 'Scripts\python.exe'

if ($EwbDir) {
    $env:EWB_DIR = (Resolve-Path $EwbDir).Path
}

Push-Location $projectDir
try {
    $pythonCmd = $null
    $pythonArgs = @()
    $pyCmd = Get-Command python -ErrorAction SilentlyContinue
    if ($pyCmd) {
        $pythonCmd = $pyCmd.Source
    } else {
        $pyCmd = Get-Command py -ErrorAction SilentlyContinue
        if (-not $pyCmd) {
            throw "Python 3.10+ not found. Install it from https://www.python.org/downloads/windows/ and tick 'Add python.exe to PATH'."
        }
        $pythonCmd = $pyCmd.Source
        $pythonArgs = @('-3')
    }

    if (-not (Test-Path $venvPy)) {
        Write-Host "Creating virtual environment in $venvDir"
        & $pythonCmd @pythonArgs -m venv $venvDir
    }

    & $venvPy -m pip install --upgrade pip
    & $venvPy -m pip install -e '.[dev,windows]'

    $launch = Join-Path $venvDir 'Scripts\ewb-launch.exe'
    $setupArgs = @('setup')
    if ($NoCompat) { $setupArgs += '--no-compat' }
    & $launch @setupArgs
    & $launch doctor
}
finally {
    Pop-Location
}

Write-Host ''
Write-Host 'Done. Point your MCP client at:' -ForegroundColor Green
Write-Host "  $(Join-Path $venvDir 'Scripts\ewb-mcp.exe')"
