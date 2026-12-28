param([Parameter(Mandatory = $true)][string]$DllPath)
$ErrorActionPreference = 'Stop'

# Load only the fixture DLL produced by test_upload.py --keep-build.
$resolvedDll = (Resolve-Path -LiteralPath $DllPath).Path
$inventoryPath = Join-Path (Split-Path -Parent $resolvedDll) 'oscp-upload-inventory.json'
$inventory = Get-Content -LiteralPath $inventoryPath -Raw | ConvertFrom-Json
if ($inventory.windows.'sift.exe' -gt 1024) {
    throw 'This test requires harmless fixture files, not a real toolkit build.'
}
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Text;
public static class UploadFixture {
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern IntPtr LoadLibraryW(string path);
    [DllImport("kernel32.dll", CharSet=CharSet.Ansi, SetLastError=true)]
    static extern IntPtr GetProcAddress(IntPtr module, string name);
    [DllImport("kernel32.dll")]
    static extern bool FreeLibrary(IntPtr module);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)]
    delegate int Callback(IntPtr data, int size);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)]
    delegate int Entry(IntPtr data, uint size, Callback callback);
    public static string Invoke(string path, string argument) {
        IntPtr module = LoadLibraryW(path);
        if (module == IntPtr.Zero) throw new Exception("LoadLibrary failed: " + Marshal.GetLastWin32Error());
        IntPtr data = IntPtr.Zero;
        try {
            IntPtr address = GetProcAddress(module, "OsCpUpload");
            if (address == IntPtr.Zero) throw new Exception("OsCpUpload export missing");
            Entry entry = (Entry)Marshal.GetDelegateForFunctionPointer(address, typeof(Entry));
            var output = new StringBuilder();
            int calls = 0;
            Callback callback = delegate(IntPtr buffer, int size) {
                byte[] bytes = new byte[size];
                Marshal.Copy(buffer, bytes, 0, size);
                output.Append(Encoding.UTF8.GetString(bytes));
                calls++;
                return 0;
            };
            if (argument.Length > 0) data = Marshal.StringToHGlobalAnsi(argument);
            entry(data, (uint)argument.Length, callback);
            GC.KeepAlive(callback);
            if (calls != 1) throw new Exception("Expected one output callback, got " + calls);
            return output.ToString();
        } finally {
            if (data != IntPtr.Zero) Marshal.FreeHGlobal(data);
            FreeLibrary(module);
        }
    }
}
'@

function Assert-Upload([bool]$Condition, [string]$Message) {
    if (-not $Condition) { throw $Message }
}

$priorTemp = $env:TEMP
$priorTmp = $env:TMP
$originalTempRoot = [IO.Path]::GetFullPath([IO.Path]::GetTempPath()).TrimEnd('\') + '\'
$work = Join-Path $originalTempRoot ("oscp-upload-O'Brien-" + [guid]::NewGuid().ToString('N'))
$verifiedWork = [IO.Path]::GetFullPath($work)
New-Item -ItemType Directory -Path $verifiedWork | Out-Null
try {
    $env:TEMP = $verifiedWork
    $env:TMP = $verifiedWork
    $stage = Join-Path $verifiedWork 'oscp-upload-windows-1.1.0'
    $result = [UploadFixture]::Invoke($resolvedDll, 'unexpected')
    Assert-Upload ($result.StartsWith('ERROR:')) 'Arguments were not rejected.'
    Assert-Upload (-not (Test-Path -LiteralPath $stage)) 'Invalid call staged files.'
    $result = [UploadFixture]::Invoke($resolvedDll, '')
    Assert-Upload ($result.StartsWith('READY windows/amd64')) $result
    Assert-Upload ($result.Contains("Path: $stage")) 'Destination not reported.'
    $entries = @($inventory.windows.PSObject.Properties)
    Assert-Upload (@(Get-ChildItem -LiteralPath $stage -File).Count -eq $entries.Count) 'Inventory count mismatch.'
    foreach ($entry in $entries) {
        $file = Get-Item -LiteralPath (Join-Path $stage $entry.Name)
        Assert-Upload ($file.Length -eq $entry.Value) "Size mismatch: $($entry.Name)"
    }
    $probe = Join-Path $stage 'winPEASany.exe'
    $stamp = (Get-Item -LiteralPath $probe).LastWriteTimeUtc
    Assert-Upload ([UploadFixture]::Invoke($resolvedDll, '').StartsWith('READY ')) 'Idempotent call failed.'
    Assert-Upload ((Get-Item -LiteralPath $probe).LastWriteTimeUtc -eq $stamp) 'Complete files were rewritten.'
    Remove-Item -LiteralPath (Join-Path $stage 'Rubeus.exe')
    [IO.File]::WriteAllText($probe, 'partial')
    Assert-Upload ([UploadFixture]::Invoke($resolvedDll, '').StartsWith('READY ')) 'Repair failed.'
    Assert-Upload ((Get-Item -LiteralPath $probe).Length -eq $inventory.windows.'winPEASany.exe') 'Truncated file not repaired.'
    Assert-Upload (Test-Path -LiteralPath (Join-Path $stage 'Rubeus.exe')) 'Missing file not repaired.'
    Write-Output 'PASS: native Windows staging, apostrophe path, complete inventory, idempotence and repair; no tools launched.'
} finally {
    $env:TEMP = $priorTemp
    $env:TMP = $priorTmp
    # Only remove the exact test directory created above, under the original temp root.
    if ($verifiedWork.StartsWith($originalTempRoot, [StringComparison]::OrdinalIgnoreCase) -and
        [IO.Path]::GetFileName($verifiedWork).StartsWith("oscp-upload-O'Brien-")) {
        Remove-Item -LiteralPath $verifiedWork -Recurse -Force
    }
}
