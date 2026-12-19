# Run in elevated PowerShell:
#   powershell -ExecutionPolicy Bypass -File restore-boot0-1800m.ps1
$ErrorActionPreference = "Stop"
# 1GB Zero 3W is LPDDR4 (type 8). Not the LPDDR5 1800/2400 blobs.
$boot0 = Join-Path $PSScriptRoot "boot0_sdcard_orangepizero3w_1g_lpddr4.fex"

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    $ps = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
    Start-Process -FilePath $ps -Verb RunAs -ArgumentList @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $PSCommandPath)
    exit 0
}
if (-not (Test-Path $boot0)) {
    Write-Host "Missing file:" $boot0
    exit 1
}

$sd = Get-Disk | Where-Object {
    $_.BusType -eq "USB" -and $_.Size -gt 40GB -and $_.Size -lt 80GB -and $_.FriendlyName -match "SD|Card"
}
if (-not $sd) {
    Write-Host "No ~58GB USB SD reader found. Disks:"
    Get-Disk | Format-Table Number, FriendlyName, BusType, Size
    exit 1
}
if (@($sd).Count -ne 1) {
    Write-Host "More than one USB disk matched. Leave only the TF reader plugged in:"
    $sd | Format-Table Number, FriendlyName, Size
    exit 1
}

$n = [int]$sd.Number
$gb = [math]::Round($sd.Size / 1GB, 1)
$bytes = [System.IO.File]::ReadAllBytes($boot0)
if ($bytes.Length -lt 100000) {
    throw "boot0 file too small: $($bytes.Length)"
}

Write-Host ("Will write {0} bytes of 1GB LPDDR4 boot0 at offset 8192 on Disk {1} ({2}, {3} GB)" -f $bytes.Length, $n, $sd.FriendlyName, $gb)
Write-Host "Starting in 5 seconds. Ctrl-C to abort."
Start-Sleep -Seconds 5

Add-Type -TypeDefinition @"
using System;
using System.ComponentModel;
using System.Runtime.InteropServices;

public static class RawDisk {
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern IntPtr CreateFile(string lpFileName, uint dwDesiredAccess, uint dwShareMode,
        IntPtr lpSecurityAttributes, uint dwCreationDisposition, uint dwFlagsAndAttributes, IntPtr hTemplateFile);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool SetFilePointerEx(IntPtr hFile, long liDistanceToMove, out long lpNewFilePointer, uint dwMoveMethod);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool WriteFile(IntPtr hFile, byte[] lpBuffer, uint nNumberOfBytesToWrite, out uint lpNumberOfBytesWritten, IntPtr lpOverlapped);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool FlushFileBuffers(IntPtr hFile);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool CloseHandle(IntPtr hObject);

    const uint GENERIC_READ = 0x80000000;
    const uint GENERIC_WRITE = 0x40000000;
    const uint FILE_SHARE_READ = 1;
    const uint FILE_SHARE_WRITE = 2;
    const uint OPEN_EXISTING = 3;
    const uint FILE_FLAG_WRITE_THROUGH = 0x80000000;
    static readonly IntPtr INVALID = new IntPtr(-1);

    public static void WriteAt(string path, long offset, byte[] data) {
        IntPtr h = CreateFile(path, GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE,
            IntPtr.Zero, OPEN_EXISTING, FILE_FLAG_WRITE_THROUGH, IntPtr.Zero);
        if (h == INVALID) throw new Win32Exception(Marshal.GetLastWin32Error(), "CreateFile " + path);
        try {
            long pos;
            if (!SetFilePointerEx(h, offset, out pos, 0)) throw new Win32Exception(Marshal.GetLastWin32Error(), "Seek");
            uint written;
            if (!WriteFile(h, data, (uint)data.Length, out written, IntPtr.Zero))
                throw new Win32Exception(Marshal.GetLastWin32Error(), "WriteFile");
            if (written != data.Length) throw new Exception("short write " + written);
            FlushFileBuffers(h);
        } finally {
            CloseHandle(h);
        }
    }
}
"@

$part = Get-Partition -DiskNumber $n -ErrorAction SilentlyContinue | Select-Object -First 1
if ($part) {
    try { $part | Remove-PartitionAccessPath -AccessPath ($part.AccessPaths | Select-Object -First 1) -ErrorAction SilentlyContinue } catch {}
}

[RawDisk]::WriteAt("\\.\PhysicalDrive$n", 8192, $bytes)
Write-Host "Done. Eject the TF, put it back in the board, power on."
