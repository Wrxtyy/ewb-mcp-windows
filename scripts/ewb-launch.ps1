#requires -Version 5.1
<#
.SYNOPSIS
    Windows launcher shim for the ewb-mcp virtual environment.

.DESCRIPTION
    Mirrors scripts/ewb-launch.sh.  Run `.\scripts\ewb-launch.ps1 setup` once,
    then `.\scripts\ewb-launch.ps1 open C:\path\to\circuit.ewb`.

.EXAMPLE
    .\scripts\ewb-launch.ps1 doctor
.EXAMPLE
    .\scripts\ewb-launch.ps1 open .\CIRCUITS\toe1.ewb
#>
param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]] $RemainingArgs
)

$ErrorActionPreference = 'Stop'
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$projectDir = Split-Path -Parent $scriptDir
$venvExe = Join-Path $projectDir '.venv\Scripts\ewb-launch.exe'

if (-not (Test-Path $venvExe)) {
    Write-Error "ewb-mcp venv not initialized. Run: .\scripts\setup-windows.ps1"
    exit 1
}

if ($RemainingArgs.Count -eq 0) {
    & $venvExe open
} elseif ($RemainingArgs[0] -in @('setup', 'doctor', 'open') -or $RemainingArgs[0].StartsWith('-')) {
    & $venvExe @RemainingArgs
} else {
    & $venvExe open @RemainingArgs
}
exit $LASTEXITCODE
