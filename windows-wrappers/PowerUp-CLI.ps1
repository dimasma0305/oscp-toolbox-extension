$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'PowerUp.ps1')
if (Get-Command Invoke-AllChecks -ErrorAction SilentlyContinue) { Invoke-AllChecks }
