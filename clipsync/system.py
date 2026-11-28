"""Windows integration: network/firewall status, start-at-login, theme colors."""
import json
import os
import subprocess
import sys
import threading
import time
import winreg
from pathlib import Path

from . import config

STARTUP_LNK = Path(os.environ.get("APPDATA", "")) /r"Microsoft\Windows\Start Menu\Programs\Startup\ClipSync.lnk"
REPO_ROOT = Path(__file__).resolve().parent.parent

# PowerShell: profile of the interface holding our IP + whether the ClipSync firewall rule covers it.
_STATUS_PS = r"""
$ip = '{ip}'
$idx = (Get-NetIPAddress -IPAddress $ip -ErrorAction SilentlyContinue | Select-Object -First 1).InterfaceIndex
$p = if ($idx) {{ Get-NetConnectionProfile -InterfaceIndex $idx -ErrorAction SilentlyContinue | Select-Object -First 1 }}
$r = Get-NetFirewallRule -DisplayName 'ClipSync' -ErrorAction SilentlyContinue | Where-Object {{ $_.Enabled -eq 'True' }}
[pscustomobject]@{{
  name     = if ($p) {{ [string]$p.Name }} else {{ $null }}
  category = if ($p) {{ [string]$p.NetworkCategory }} else {{ $null }}
  rule     = if ($r) {{ [string]($r | Select-Object -First 1).Profile }} else {{ $null }}
}} | ConvertTo-Json -Compress
"""


class NetworkStatus:
    """Cached network + firewall status (PowerShell is slow, so refresh in the background)."""

    def __init__(self, ttl: float = 20):
        self.ttl = ttl
        self.data = {"ip": None, "name": None, "category": None, "rule": None}
        self.updated = 0.0
        self.lock = threading.Lock()
        self.listeners = []

    def get(self) -> dict:
        if time.time() - self.updated > self.ttl:
            threading.Thread(target=self.refresh, daemon=True).start()
        return dict(self.data)

    def refresh(self) -> dict:
        if not self.lock.acquire(blocking=False):
            return dict(self.data)
        try:
            ip = config.lan_ip()
            data = {"ip": None if ip == "127.0.0.1" else ip, "name": None, "category": None, "rule": None}
            if data["ip"]:
                try:
                    out = subprocess.run(
                        ["powershell", "-NoProfile", "-NonInteractive", "-Command", _STATUS_PS.format(ip=ip)],
                        capture_output=True, text=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW,
                    ).stdout.strip()
                    data.update(json.loads(out or "{}"))
                except Exception:
                    pass
            changed = data != self.data
            self.data, self.updated = data, time.time()
        finally:
            self.lock.release()
        if changed:
            for fn in self.listeners:
                try:
                    fn()
                except Exception:
                    pass
        return dict(self.data)


def problem(net: dict, ts: dict | None = None) -> str | None:
    """Human-readable reason the iPhone can't connect, or None. `ts` is the Tailscale status."""
    if not net.get("ip"):
        return "No network connection"
    lan = _lan_problem(net)
    if not lan or not ts or not ts.get("running"):
        return lan
    # The local Wi-Fi is blocked, but the iPhone can still come in through Tailscale.
    if ts.get("rule"):
        return None
    return "Tailscale is on, but its firewall rule is missing. Run scripts\\install.ps1"


def _lan_problem(net: dict) -> str | None:
    category, rule = net.get("category"), net.get("rule")
    if rule is None and category is not None:
        return "Firewall rule missing. Run scripts\\install.ps1"
    if category == "Public" and rule and "Public" not in rule and rule != "Any":
        return "Network is Public, so the iPhone can't connect"
    return None


# ---- start at login ----

def autostart_enabled() -> bool:
    return STARTUP_LNK.exists()


def set_autostart(enabled: bool) -> None:
    if not enabled:
        STARTUP_LNK.unlink(missing_ok=True)
        return
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    try:
        pythonw = Path(sys.executable).with_name("pythonw.exe")
        lnk = win32com.client.Dispatch("WScript.Shell").CreateShortcut(str(STARTUP_LNK))
        lnk.TargetPath = str(pythonw if pythonw.exists() else sys.executable)
        lnk.Arguments = "-m clipsync"
        lnk.WorkingDirectory = str(REPO_ROOT)
        lnk.Save()
    finally:
        pythoncom.CoUninitialize()


# ---- theme ----

def _reg(path: str, name: str):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            return winreg.QueryValueEx(key, name)[0]
    except OSError:
        return None


def accent_color() -> str:
    """Windows accent color as #rrggbb (registry stores 0xAABBGGRR)."""
    value = _reg(r"Software\Microsoft\Windows\DWM", "AccentColor")
    if value is None:
        return "#0078d4"
    r, g, b = value & 0xFF, (value >> 8) & 0xFF, (value >> 16) & 0xFF
    return f"#{r:02x}{g:02x}{b:02x}"


def dark_mode() -> bool:
    return _reg(r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize", "AppsUseLightTheme") == 0
