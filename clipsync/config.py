"""Settings stored in %APPDATA%\\ClipSync\\config.json (created on first run)."""
import json
import os
import secrets
import socket
from pathlib import Path

APP_DIR = Path(os.environ.get("APPDATA", Path.home())) / "ClipSync"
CONFIG_PATH = APP_DIR / "config.json"
HISTORY_DIR = APP_DIR / "history"
LOG_PATH = APP_DIR / "clipsync.log"

DEFAULTS = {
    "port": 8765,
    "hostname": "ideapad-clip",  # advertised as <hostname>.local over mDNS
    "history_max_items": 25,
    "history_ttl_hours": 24,  # 0 = keep forever
    "notifications": True,
    "tailscale_only": False,  # refuse connections that don't come through Tailscale
}


def load() -> dict:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    cfg = dict(DEFAULTS)
    if CONFIG_PATH.exists():
        cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
    if not cfg.get("token"):
        cfg["token"] = secrets.token_urlsafe(16)
    save(cfg)
    return cfg


def save(cfg: dict) -> None:
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def lan_ip() -> str:
    """IP of the interface holding the default route (skips WSL/Hyper-V adapters)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))  # no packets are sent for UDP connect
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()
