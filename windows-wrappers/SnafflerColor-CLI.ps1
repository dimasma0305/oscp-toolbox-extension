$ErrorActionPreference = 'Stop'
& (Join-Path $PSScriptRoot 'Snaffler.exe') -s | & (Join-Path $PSScriptRoot 'Show-SnafflerColor.ps1')
