param(
    [string]$c,
    [string]$p,
    [string]$e,
    [switch]$l,
    [switch]$ep,
    [string]$r,
    [switch]$u,
    [string]$dns,
    [int]$dnsft,
    [int]$t,
    [ValidateSet('Host', 'Bytes', 'String')][string]$o,
    [string]$of,
    [switch]$d,
    [switch]$rep,
    [switch]$g,
    [switch]$ge,
    [switch]$h
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'powercat.ps1')
powercat @PSBoundParameters
