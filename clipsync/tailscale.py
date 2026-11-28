"""Tailscale integration: is it running, what's this PC called on the tailnet, can phones get in?

ClipSync doesn't talk to Tailscale's servers. It only reads the local `tailscale status --json`.
When the iPhone uses the Tailscale URL, Tailscale itself picks the route: direct over the local
Wi-Fi when both devices share a network, otherwise through the internet (always encrypted).
"""
import ipaddress
import json
import os
import shutil
import subprocess
import threading
import time

FIREWALL_RULE = "ClipSync (Tailscale)"
TAILNET_V4 = ipaddress.ip_network("100.64.0.0/10")
TAILNET_V6 = ipaddress.ip_network("fd7a:115c:a1e0::/48")
DOWNLOAD_URL = "https://tailscale.com/download/windows"


def is_tailnet_address(host: str | None) -> bool:
    """True for addresses Tailscale hands out (CGNAT range / Tailscale's IPv6 prefix)."""
    try:
        addr = ipaddress.ip_address((host or "").split("%")[0])
    except ValueError:
        return False
    if addr.version == 6 and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    return addr in (TAILNET_V4 if addr.version == 4 else TAILNET_V6)


def find_cli() -> str | None:
    found = shutil.which("tailscale")
    if found:
        return found
    default = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Tailscale", "tailscale.exe")
    return default if os.path.exists(default) else None


def parse_status(raw: dict) -> dict:
    """Pick out what ClipSync needs from `tailscale status --json`."""
    me = raw.get("Self") or {}
    ips = me.get("TailscaleIPs") or []
    ipv4 = next((ip for ip in ips if ":" not in ip), None)
    dns_name = (me.get("DNSName") or "").rstrip(".") or None
    magic_dns = (raw.get("CurrentTailnet") or {}).get("MagicDNSEnabled", bool(raw.get("MagicDNSSuffix")))
    return {
        "running": raw.get("BackendState") == "Running",
        "state": raw.get("BackendState"),  # Running / Stopped / NeedsLogin / Starting
        "dns_name": dns_name if magic_dns else None,
        "ip": ipv4,
    }


class TailscaleStatus:
    """Cached Tailscale status (the CLI takes a moment, so refresh in the background)."""

    EMPTY = {"installed": False, "running": False, "state": None, "dns_name": None, "ip": None, "rule": False}

    def __init__(self, port: int, ttl: float = 20):
        self.port = port
        self.ttl = ttl
        self.data = dict(self.EMPTY)
        self.updated = 0.0
        self.lock = threading.Lock()
        self.listeners = []

    def get(self) -> dict:
        if time.time() - self.updated > self.ttl:
            threading.Thread(target=self.refresh, daemon=True).start()
        return dict(self.data)

    def url(self) -> str | None:
        host = self.data.get("dns_name") or self.data.get("ip")
        return f"http://{host}:{self.port}" if self.data.get("running") and host else None

    def refresh(self) -> dict:
        if not self.lock.acquire(blocking=False):
            return dict(self.data)
        try:
            data = dict(self.EMPTY)
            cli = find_cli()
            if cli:
                data["installed"] = True
                try:
                    out = subprocess.run([cli, "status", "--json"], capture_output=True, text=True, timeout=8,
                                         creationflags=subprocess.CREATE_NO_WINDOW).stdout
                    data.update(parse_status(json.loads(out or "{}")))
                except Exception:
                    pass
                data["rule"] = firewall_rule_present()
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


def firewall_rule_present() -> bool:
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             f"[bool](Get-NetFirewallRule -DisplayName '{FIREWALL_RULE}' -ErrorAction SilentlyContinue | "
             f"Where-Object {{ $_.Enabled -eq 'True' }})"],
            capture_output=True, text=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW,
        ).stdout.strip()
        return out == "True"
    except Exception:
        return False
