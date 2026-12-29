param([Parameter(Mandatory = $true)][string]$DllPath)
$ErrorActionPreference = 'Stop'
$dll = (Resolve-Path -LiteralPath $DllPath).Path
if (-not (Test-Path -LiteralPath (Join-Path (Split-Path -Parent $dll) 'oscp-tool.json'))) {
    throw 'Use the harmless fixture DLL from test_tool_ui.py --keep-build.'
}
Add-Type -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;
public static class ToolUIFixture {
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)] static extern IntPtr LoadLibraryW(string path);
    [DllImport("kernel32.dll", CharSet=CharSet.Ansi, SetLastError=true)] static extern IntPtr GetProcAddress(IntPtr module, string name);
    [DllImport("kernel32.dll")] static extern bool FreeLibrary(IntPtr module);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate int Callback(IntPtr data, int size);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate int Entry(IntPtr data, uint size, Callback callback);
    static Dictionary<string, IntPtr> modules = new Dictionary<string, IntPtr>();
    public static string Invoke(string path, string symbol, string argument) {
        IntPtr module;
        if (!modules.TryGetValue(path, out module)) {
            module = LoadLibraryW(path);
            if (module == IntPtr.Zero) throw new Exception("LoadLibrary failed: " + Marshal.GetLastWin32Error());
            modules.Add(path, module);
        }
        IntPtr address = GetProcAddress(module, symbol);
        if (address == IntPtr.Zero) throw new Exception("Missing export: " + symbol);
        Entry entry = (Entry)Marshal.GetDelegateForFunctionPointer(address, typeof(Entry));
        int calls = 0; string output = "", error = "";
        Callback callback = delegate(IntPtr buffer, int size) {
            calls++;
            byte[] bytes = new byte[size]; Marshal.Copy(buffer, bytes, 0, size);
            if (Array.IndexOf(bytes, (byte)0) >= 0 || Marshal.ReadByte(buffer, size) != 0)
                error = "Callback is not a complete NUL-terminated text buffer";
            try { output = new UTF8Encoding(false, true).GetString(bytes); }
            catch (Exception ex) { error = ex.Message; }
            return 0;
        };
        byte[] input = Encoding.UTF8.GetBytes(argument);
        IntPtr data = input.Length == 0 ? IntPtr.Zero : Marshal.AllocHGlobal(input.Length);
        try {
            if (input.Length > 0) Marshal.Copy(input, 0, data, input.Length);
            entry(data, (uint)input.Length, callback); GC.KeepAlive(callback);
        } finally { if (data != IntPtr.Zero) Marshal.FreeHGlobal(data); }
        if (calls != 1 || error.Length > 0) throw new Exception("Output callback failure: " + calls + ": " + error);
        return output;
    }
    public static void Release() { foreach (IntPtr module in modules.Values) FreeLibrary(module); modules.Clear(); }
}
'@
function Assert-UI([bool]$Condition, [string]$Message) { if (-not $Condition) { throw $Message } }
function Read-UI([string]$Options = '', [string]$Symbol = 'OsCpTools') {
    return [ToolUIFixture]::Invoke($dll, $Symbol, $Options)
}
$priorTemp = $env:TEMP; $priorTmp = $env:TMP
$tempRoot = [IO.Path]::GetFullPath([IO.Path]::GetTempPath()).TrimEnd('\') + '\'
$work = [IO.Path]::GetFullPath((Join-Path $tempRoot ("oscp-ui-O'Brien-" + [guid]::NewGuid().ToString('N'))))
New-Item -ItemType Directory -Path $work | Out-Null
try {
    $env:TEMP = $work; $env:TMP = $work
    $stage = Join-Path $work 'oscp-win-tools-1.0.1'
    New-Item -ItemType Directory -Path $stage | Out-Null
    Assert-UI ((Read-UI).Contains('No recorded runs')) 'Empty state is unclear.'
    Assert-UI ((Read-UI 'list --all').Contains('godpotato')) 'Full catalog missing.'
    $primary = Join-Path $stage 'oscp-winpeas.log'
    $body = "╔ Finding`nfirst line`nsecond line`nlast line`n"
    [byte[]]$raw = [Text.Encoding]::Unicode.GetPreamble() + [Text.Encoding]::Unicode.GetBytes($body)
    [IO.File]::WriteAllBytes($primary, $raw)
    $sharing = [IO.File]::Open($primary, [IO.FileMode]::Open, [IO.FileAccess]::ReadWrite, [IO.FileShare]::ReadWrite)
    try { $result = Read-UI '' 'OsCpToolOutput' } finally { $sharing.Dispose() }
    Assert-UI ($result.Contains($body)) 'Header-only regression: UTF-16 body missing.'
    Assert-UI ($result.Contains('winpeas | UNTRACKED')) 'Default latest run was not selected.'
    Assert-UI ((Read-UI 'output').Contains('No new output')) 'Caught-up state is unclear.'
    Assert-UI ((Read-UI 'output --all').Contains($body)) 'Replay lost body.'
    Assert-UI ((Read-UI 'winpeas').Contains($body)) 'Short direct selection failed.'
    Assert-UI ((Read-UI '--tail 1').Contains('last line')) 'Output option shorthand failed.'
    Assert-UI (-not (Read-UI 'list').Contains('godpotato')) 'Unused tools were not hidden.'
    Assert-UI ((Read-UI 'use 10 --head 2').Contains('first line')) 'Number selection failed.'
    Assert-UI (-not (Read-UI 'output --head 2').Contains('last line')) 'Head did not limit lines.'
    $tail = Read-UI 'output --tail 2'
    Assert-UI ($tail.Contains("second line`nlast line`n") -and -not $tail.Contains('first line')) 'Tail did not select last lines.'
    Assert-UI ((Read-UI 'winpeas --reset' 'OsCpToolOutput').Contains($body)) 'Legacy command/short name/reset failed.'
    Assert-UI ((Read-UI 'path').Contains($primary)) 'Log path missing.'
    Write-Output 'PASS: native Windows reader, shared growing log access, single callback, UTF-16 text, short names/IDs, head/tail/replay.'

    [IO.File]::WriteAllBytes($primary, [Text.Encoding]::UTF8.GetBytes(('A' * 65535) + "€DONE`n"))
    $first = Read-UI 'output --reset'; $second = Read-UI 'output'
    Assert-UI (-not $first.Contains('€') -and $second.Contains('€DONE') -and -not ($first + $second).Contains('�')) 'Split UTF-8 character was lost.'
    [byte[]]$raw = [Text.Encoding]::Unicode.GetPreamble() + [Text.Encoding]::Unicode.GetBytes(('A' * 32766) + "😀DONE`n")
    [IO.File]::WriteAllBytes($primary, $raw)
    $first = Read-UI 'output --reset'; $second = Read-UI 'output'
    Assert-UI (-not $first.Contains('😀') -and $second.Contains('😀DONE') -and -not ($first + $second).Contains('�')) 'Split surrogate pair was lost.'
    [IO.File]::WriteAllBytes($primary, [Text.Encoding]::UTF8.GetBytes("first`0second`n"))
    Assert-UI ((Read-UI 'output --reset').Contains('firstsecond')) 'WinPEAS NUL gap was not removed.'
    $generic = Join-Path $stage 'oscp-godpotato.log'
    [IO.File]::WriteAllBytes($generic, [Text.Encoding]::UTF8.GetBytes("first`0second`n"))
    Assert-UI ((Read-UI 'use godpotato').Contains('first\0second')) 'Embedded NUL hid a non-WinPEAS body.'
    Read-UI 'use winpeas' | Out-Null
    [IO.File]::WriteAllBytes($primary, [byte[]](0xC9,0xCD,0xBB,10,65,0,0,66,10,91,45,45,93,32,124,8,47,10))
    $winpeas = Read-UI 'output --reset'
    Assert-UI ($winpeas.Contains("╔═╗`nAB`n[--] /`n")) ("WinPEAS CP437, NUL gaps, or progress backspaces were not decoded: " + $winpeas)
    Assert-UI (-not $winpeas.Contains('\0') -and -not $winpeas.Contains('�') -and -not $winpeas.Contains("`b")) 'WinPEAS display still contains binary/control noise.'
    [IO.File]::WriteAllText($primary, "new run`n", (New-Object Text.UTF8Encoding($false)))
    Assert-UI ((Read-UI 'output').Contains("new run`n")) 'Truncation/replacement was not detected.'
    Assert-UI ((Read-UI 'output --wait 0').Contains('No new output')) 'Empty output state missing.'
    Assert-UI ((Read-UI 'output --wait 46').StartsWith('ERROR:')) 'Unbounded wait accepted.'
    Assert-UI ((Read-UI 'use unknown').StartsWith('ERROR:')) 'Invalid selection accepted.'
    [IO.File]::WriteAllText($primary, ('L' * 300000) + "COMPLETE_LOG_TAIL`n", (New-Object Text.UTF8Encoding($false)))
    $result = Read-UI 'output --all'
    Assert-UI ($result.Contains('COMPLETE_LOG_TAIL') -and $result.Length -gt 300000) 'Full output truncated at old 256 KiB limit.'
    Assert-UI ((Read-UI 'use winpeas').Contains('COMPLETE_LOG_TAIL')) 'Selecting a run did not display the complete output.'
    Assert-UI ((Read-UI 'output').Contains('No new output')) 'Selecting a run did not advance its reader.'
    Assert-UI ((Read-UI 'help').Contains('--tail 40')) 'Detailed native help missing.'
    $siftStage = Join-Path $work 'oscp-sift-1.0.1'
    New-Item -ItemType Directory -Path $siftStage | Out-Null
    [IO.File]::WriteAllText((Join-Path $siftStage 'oscp-sift.log'), 'SIFT OUTPUT IN ITS OWN STAGE', (New-Object Text.UTF8Encoding($false)))
    Assert-UI ((Read-UI 'use sift').Contains('SIFT OUTPUT IN ITS OWN STAGE')) 'Sift separate staging log is missing from the main UI.'
    Write-Output 'PASS: Unicode page boundaries, binary NUL handling, log truncation, full output over 256 KiB, validated options/help.'
    # Exercise the real launch/wait/read flow with a harmless local executable.
    $childFixture = Join-Path (Split-Path -Parent $dll) 'completion-fixture.exe'
    Copy-Item -LiteralPath $childFixture -Destination (Join-Path $stage 'winPEASany.exe')
    [IO.File]::WriteAllText((Join-Path $stage '.complete'), '')
    $timer = [Diagnostics.Stopwatch]::StartNew()
    $result = Read-UI '' 'OsCpWinPEAS'
    Assert-UI ($timer.ElapsedMilliseconds -ge 250) 'WinPEAS returned before its child completed.'
    Assert-UI ($result.Contains('fixture-complete') -and $result.Contains('exited with code 0')) 'Completed output/status missing.'
    $result = Read-UI 'fail' 'OsCpWinPEAS'
    Assert-UI ($result.Contains('fixture-complete') -and $result.Contains('exited with code 7')) 'Nonzero exit status lost.'
    $timeoutDll = Join-Path (Split-Path -Parent $dll) 'timeout-toolbox.dll'
    $result = [ToolUIFixture]::Invoke($timeoutDll, 'OsCpWinPEAS', 'slow')
    Assert-UI ($result.Contains('Scan still running') -and $result.Contains('fixture-start')) 'Timeout did not return partial output clearly.'
    Start-Sleep -Seconds 2
    $result = Read-UI 'winpeas all' 'OsCpToolOutput'
    Assert-UI ($result.Contains('fixture-complete')) 'Timed-out scan log was lost.'
    Write-Output 'PASS: direct WinPEAS output waits for child completion, reports exit code, and preserves logs after wait expiry.'
    # Every normal tool export uses the same completion reader. Never run a real tool.
    $exeFixtures = @{
        OsCpGodPotato='GodPotato-NET4.exe'; OsCpMimikatz='mimikatz.exe'; OsCpNcat='ncat.exe';
        OsCpPrintSpoofer='PrintSpoofer64.exe'; OsCpRubeus='Rubeus.exe'; OsCpSharpDPAPI='SharpDPAPI.exe';
        OsCpSharpGPOAbuse='SharpGPOAbuse.exe'; OsCpSharpHound='SharpHound.exe'; OsCpSnaffler='Snaffler.exe'
    }
    foreach ($pair in $exeFixtures.GetEnumerator()) {
        Copy-Item -LiteralPath $childFixture -Destination (Join-Path $stage $pair.Value)
        $result = Read-UI '"hello world"' $pair.Key
        Assert-UI ($result.Contains('fixture-complete') -and $result.Contains('fixture-stderr') -and $result.Contains('argument=hello world') -and $result.Contains('exited with code 0')) ("Missing direct output/arguments: " + $pair.Key)
    }
    $result = Read-UI 'fail' 'OsCpSharpDPAPI'
    Assert-UI ($result.Contains('exited with code 7') -and $result.Contains('fixture-complete')) 'Non-WinPEAS exit code lost.'
    $result = Read-UI 'empty' 'OsCpSharpDPAPI'
    Assert-UI ($result.Contains('[No output was produced.]') -and $result.Contains('Log:')) 'Empty output was not explained.'
    $result = [ToolUIFixture]::Invoke($timeoutDll, 'OsCpSharpDPAPI', 'slow')
    Assert-UI ($result.Contains('Scan still running') -and $result.Contains('Log:')) 'Non-WinPEAS wait-limit status missing.'
    Start-Sleep -Seconds 2
    Assert-UI ((Read-UI 'sharpdpapi all' 'OsCpToolOutput').Contains('fixture-complete')) 'Non-WinPEAS timeout lost output.'
    foreach ($pair in @{
        OsCpPowerUp='PowerUp-CLI.ps1'; OsCpPrivescCheck='PrivescCheck-CLI.ps1';
        OsCpConPty='ConPty-CLI.ps1'; OsCpPowercat='Powercat-CLI.ps1'; OsCpSnafflerColor='SnafflerColor-CLI.ps1'
    }.GetEnumerator()) {
        [IO.File]::WriteAllText((Join-Path $stage $pair.Value), 'Write-Output "fixture-script"; [Console]::Error.WriteLine("fixture-script-stderr")', (New-Object Text.UTF8Encoding($false)))
        $result = Read-UI '' $pair.Key
        Assert-UI ($result.Contains('fixture-script') -and $result.Contains('exited with code 0')) ("Script output missing: " + $pair.Key)
    }
    [IO.File]::WriteAllText((Join-Path $stage 'winPEAS.bat'), "@echo fixture-batch`r`n@exit /b 7`r`n", (New-Object Text.UTF8Encoding($false)))
    $result = Read-UI '' 'OsCpWinPEASBat'
    Assert-UI ($result.Contains('fixture-batch') -and $result.Contains('exited with code 7')) 'Batch output/status missing.'
    Write-Output 'PASS: all 16 Windows core tool exports return output directly; arguments, stderr, zero/nonzero exits, empty output and wait-limit recovery.'
    Copy-Item -LiteralPath $childFixture -Destination (Join-Path $siftStage 'sift.exe')
    [IO.File]::WriteAllText((Join-Path $siftStage '.complete'), '')
    $result = [ToolUIFixture]::Invoke((Join-Path (Split-Path -Parent $dll) 'sift-toolbox.dll'), 'OsCpSift', '')
    Assert-UI ($result.Contains('fixture-complete') -and $result.Contains('exited with code 0')) 'Sift direct output missing.'
    Write-Output 'PASS: separate Sift package also returns completion output directly.'

} finally {
    [ToolUIFixture]::Release()
    $env:TEMP = $priorTemp; $env:TMP = $priorTmp
    if ($work.StartsWith($tempRoot, [StringComparison]::OrdinalIgnoreCase) -and
        [IO.Path]::GetFileName($work).StartsWith("oscp-ui-O'Brien-")) {
        Remove-Item -LiteralPath $work -Recurse -Force
    }
}
