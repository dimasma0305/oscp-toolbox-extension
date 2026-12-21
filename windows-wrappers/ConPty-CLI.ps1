param(
    [Parameter(Mandatory = $true)][string]$RemoteIp,
    [Parameter(Mandatory = $true)][int]$RemotePort,
    [int]$Rows = 40,
    [int]$Cols = 120
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'Invoke-ConPtyShell.ps1')
Invoke-ConPtyShell -RemoteIp $RemoteIp -RemotePort $RemotePort -Rows $Rows -Cols $Cols
