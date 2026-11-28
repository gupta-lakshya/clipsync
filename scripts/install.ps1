# One-time setup: firewall rule + start ClipSync at login.
#   powershell -ExecutionPolicy Bypass -File scripts\install.ps1               # Private networks only
#   powershell -ExecutionPolicy Bypass -File scripts\install.ps1 -AllowPublic  # also Public (shared Wi-Fi)
param([switch]$AllowPublic, [int]$Port = 8765)

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    $argList = "-ExecutionPolicy Bypass -File `"$PSCommandPath`" -Port $Port"
    if ($AllowPublic) { $argList += " -AllowPublic" }
    Start-Process powershell -Verb RunAs -ArgumentList $argList -Wait
    exit
}

$root = Split-Path -Parent $PSScriptRoot
$pythonw = Join-Path $root ".venv\Scripts\pythonw.exe"
$profiles = if ($AllowPublic) { "Private,Public" } else { "Private" }

# Firewall: inbound TCP on the ClipSync port only.
Get-NetFirewallRule -DisplayName "ClipSync" -ErrorAction SilentlyContinue | Remove-NetFirewallRule
New-NetFirewallRule -DisplayName "ClipSync" -Direction Inbound -Action Allow -Protocol TCP `
    -LocalPort $Port -Profile $profiles | Out-Null
Write-Host "Firewall rule added for TCP $Port ($profiles)"

# Tailscale: allow the port on any network type, but only from Tailscale addresses (your own devices).
# Harmless if Tailscale isn't installed: nothing on the network has these addresses.
Get-NetFirewallRule -DisplayName "ClipSync (Tailscale)" -ErrorAction SilentlyContinue | Remove-NetFirewallRule
New-NetFirewallRule -DisplayName "ClipSync (Tailscale)" -Direction Inbound -Action Allow -Protocol TCP `
    -LocalPort $Port -Profile Any -RemoteAddress "100.64.0.0/10", "fd7a:115c:a1e0::/48" | Out-Null
Write-Host "Firewall rule added for TCP $Port from Tailscale devices (any network)"

# Autostart: shortcut in the user's Startup folder (no console window).
$startup = [Environment]::GetFolderPath("Startup")
$lnk = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $startup "ClipSync.lnk"))
$lnk.TargetPath = $pythonw
$lnk.Arguments = "-m clipsync"
$lnk.WorkingDirectory = $root
$lnk.Save()
Write-Host "ClipSync will start at login ($startup\ClipSync.lnk)"

Write-Host "`nNetwork profiles:"
Get-NetConnectionProfile | Format-Table Name, InterfaceAlias, NetworkCategory -AutoSize
Read-Host "Done. Press Enter to close"
