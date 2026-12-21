$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'PrivescCheck.ps1')
if (Get-Command Invoke-PrivescCheck -ErrorAction SilentlyContinue) { Invoke-PrivescCheck }
