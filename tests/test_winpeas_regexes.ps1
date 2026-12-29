param([Parameter(Mandatory=$true)][string]$AssemblyPath, [switch]$ExpectOriginalFailure)
$ErrorActionPreference = 'Stop'
# Reflection invokes only resource deserialization and regex methods. Never call
# Main, Run, InitializeFileSearch, or any filesystem/credential enumeration.
$assembly = [Reflection.Assembly]::LoadFile((Resolve-Path -LiteralPath $AssemblyPath).Path)
$helper = $assembly.GetType('winPEAS.Helpers.YamlConfig.YamlConfigHelper', $true)
$config = $helper.GetMethod('GetRegexesSearchConfig', [Reflection.BindingFlags]'Public,Static').Invoke($null, @())
$analysis = $assembly.GetType('winPEAS.Checks.FileAnalysis', $true)
$compile = $analysis.GetMethod('CreateSearchRegexes', [Reflection.BindingFlags]'NonPublic,Static')
$search = @($analysis.GetMethods([Reflection.BindingFlags]'Public,Static') | Where-Object {$_.Name -eq 'SearchContent' -and $_.GetParameters().Count -eq 3})[0]
$failures = @(); $count = 0; $jwtChecked = $false
foreach ($group in $config.regular_expresions) {
    foreach ($rule in $group.regexes) {
        $count++
        $arguments = [object[]]@($rule.regex, [bool]$rule.caseinsensitive, $null, $null)
        try {
            $null = $compile.Invoke($null, $arguments)
            $null = $search.Invoke($null, [object[]]@('SYNTHETIC_TEXT_WITHOUT_CREDENTIALS', $rule.regex, [bool]$rule.caseinsensitive))
            if ($rule.name -eq 'JWT (Base64)') {
                $synthetic = 'ZXlKaGJHY2lPaU' + ('A' * 60)
                if (-not $arguments[2].IsMatch($synthetic) -or $arguments[2].IsMatch('ordinary synthetic prose')) {
                    throw 'JWT positive/negative synthetic regression failed'
                }
                $jwtChecked = $true
            }
        } catch { $failures += $rule.name }
    }
}
if ($ExpectOriginalFailure) {
    if ($failures.Count -ne 1 -or $failures[0] -ne 'JWT (Base64)') { throw 'Original failure did not match the reported JWT error' }
} else {
    if ($failures.Count -or -not $jwtChecked) { throw ('Regex regressions: ' + ($failures -join ', ')) }
}
[pscustomobject]@{Rules=$count;Failures=$failures.Count;JWTChecked=$jwtChecked;EntryPointExecuted=$false} | ConvertTo-Json
