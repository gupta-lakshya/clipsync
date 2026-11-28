"""Tray agent: wires the clipboard watcher, HTTP server, mDNS, tray icon and flyout together."""
import os
import secrets
import socket
import sys
import threading
import time

import pystray
import uvicorn
import webview
import win32api
import win32event
import winerror
from PIL import Image, ImageDraw
from winotify import Notification

from . import clipboard, config, system, tailscale
from .discovery import Advertiser
from .flyout import Flyout
from .history import History
from .server import create_app
from .ui_api import Api

PAIRING_CODE_TTL = 10 * 60


class State:
    paused = False
    host_url = ""
    ip_url = ""
    pairing_code = ""
    pairing_expires = 0.0
    pairing_opened = 0.0
    phone_seen = 0.0
    phone_action = ""

    def __init__(self):
        self.listeners = []

    def new_pairing_code(self) -> str:
        self.pairing_code = secrets.token_urlsafe(12)
        self.pairing_expires = time.time() + PAIRING_CODE_TTL
        return self.pairing_code

    def redeem_pairing_code(self, code: str) -> bool:
        return bool(self.pairing_code) and time.time() < self.pairing_expires and \
            secrets.compare_digest(code.encode(), self.pairing_code.encode())

    def phone_activity(self, action: str) -> None:
        self.phone_seen, self.phone_action = time.time(), action
        self.changed()

    def changed(self) -> None:
        for fn in self.listeners:
            try:
                fn()
            except Exception:
                pass


def watch_clipboard(history: History, state: State, stop: threading.Event) -> None:
    """Record every PC copy into history (polls the cheap sequence counter)."""
    last = clipboard.sequence()
    while not stop.wait(0.4):
        seq = clipboard.sequence()
        if seq == last:
            continue
        last = seq
        if state.paused or seq == clipboard.last_written_seq:
            continue
        time.sleep(0.1)  # let the source app finish writing all formats
        try:
            clip = clipboard.get_clip()
        except Exception:
            continue
        if clip:
            history.add(*clip, source="pc")


def watch_network(cfg: dict, state: State, net, get_advertiser, stop: threading.Event, ts=None) -> None:
    """Follow the laptop to new networks (hotspot ↔ home Wi-Fi) without a restart."""
    current = config.lan_ip()
    while not stop.wait(10):
        if ts:
            ts.get()  # refreshes in the background when stale; listeners update the tray/flyout
        ip = config.lan_ip()
        if ip == current:
            continue
        current = ip
        net.refresh()
        if ip == "127.0.0.1":
            continue
        state.ip_url = f"http://{ip}:{cfg['port']}"
        print(f"Network changed, now at {state.ip_url}")
        advertiser = get_advertiser()
        if advertiser:
            try:
                advertiser.update(ip)
            except Exception as e:
                print(f"mDNS update failed: {e}")


def make_icon(level: str) -> Image.Image:
    """Clipboard glyph on a rounded tile; grey when paused, with a red dot when there's a problem."""
    s = 64
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    tile = (120, 120, 120, 255) if level == "paused" else (0, 103, 192, 255)
    d.rounded_rectangle((2, 2, 62, 62), radius=16, fill=tile)
    d.rounded_rectangle((17, 14, 47, 52), radius=5, outline="white", width=4)  # board
    d.rounded_rectangle((24, 9, 40, 19), radius=3, fill="white")  # clip
    d.line((24, 32, 40, 32), fill="white", width=4)
    d.line((24, 41, 35, 41), fill="white", width=4)
    if level == "problem":
        d.ellipse((40, 40, 62, 62), fill=(196, 43, 28, 255), outline=(255, 255, 255, 255), width=3)
    return img


def listen_sockets(port: int) -> list:
    """IPv4 and IPv6 listeners: Tailscale names resolve to both, and iOS often tries IPv6 first."""
    socks = []
    for family, host in ((socket.AF_INET, "0.0.0.0"), (socket.AF_INET6, "::")):
        try:
            s = socket.socket(family, socket.SOCK_STREAM)
            if family == socket.AF_INET6:
                s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            s.bind((host, port))
            socks.append(s)
        except OSError as e:
            print(f"Can't listen on {host}:{port}: {e}")
    return socks


def single_instance_or_exit() -> None:
    global _mutex
    _mutex = win32event.CreateMutex(None, False, "Global\\ClipSyncAgent")
    if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
        sys.exit("ClipSync is already running")


def main() -> None:
    config.APP_DIR.mkdir(parents=True, exist_ok=True)
    if sys.stdout is None:  # started with pythonw: send output to a log file
        sys.stdout = sys.stderr = open(config.LOG_PATH, "a", buffering=1, encoding="utf-8")
    single_instance_or_exit()

    cfg = config.load()
    state = State()
    ip = config.lan_ip()
    state.host_url = f"http://{cfg['hostname']}.local:{cfg['port']}"
    state.ip_url = f"http://{ip}:{cfg['port']}"
    net = system.NetworkStatus()
    threading.Thread(target=net.refresh, daemon=True).start()
    ts = tailscale.TailscaleStatus(cfg["port"])
    threading.Thread(target=ts.refresh, daemon=True).start()

    def notify(title: str, message: str) -> None:
        if not cfg.get("notifications", True):
            return

        def show():
            try:
                Notification(app_id="ClipSync", title=title, msg=message[:200]).show()
            except Exception:
                pass

        threading.Thread(target=show, daemon=True).start()

    history = History(config.HISTORY_DIR, cfg["history_max_items"], cfg["history_ttl_hours"])
    stop = threading.Event()
    threading.Thread(target=watch_clipboard, args=(history, state, stop), daemon=True).start()

    server = uvicorn.Server(
        uvicorn.Config(create_app(cfg, history, state, notify, tailscale_url=ts.url),
                       port=cfg["port"], log_level="warning")
    )
    threading.Thread(target=server.run, kwargs={"sockets": listen_sockets(cfg["port"])}, daemon=True).start()

    advertiser = None
    try:
        advertiser = Advertiser(cfg["hostname"], ip, cfg["port"])
        advertiser.start()
    except Exception as e:
        print(f"mDNS unavailable, use {state.ip_url}: {e}")

    threading.Thread(target=watch_network, args=(cfg, state, net, lambda: advertiser, stop, ts), daemon=True).start()
    print(f"ClipSync running at {state.host_url} ({state.ip_url})")

    # ---- actions shared by the tray menu and the flyout ----
    def level() -> str:
        return "paused" if state.paused else ("problem" if system.problem(net.data, ts.data) else "ok")

    def update_tray() -> None:
        icon.icon = make_icon(level())
        ready = "ClipSync: ready" + (" (Tailscale on)" if ts.data.get("running") else "")
        icon.title = {"ok": ready, "paused": "ClipSync: paused"}.get(
            level(), f"ClipSync: {system.problem(net.data, ts.data)}")

    def set_paused(paused: bool) -> None:
        state.paused = paused
        state.changed()

    def rotate_token() -> None:
        cfg["token"] = secrets.token_urlsafe(16)
        config.save(cfg)
        state.pairing_code = ""
        notify("ClipSync token rotated", "Old token no longer works. Open Pair to update your Shortcuts.")

    def quit_app(*_args) -> None:
        stop.set()
        server.should_exit = True
        if advertiser:
            try:
                advertiser.stop()
            except Exception:
                pass
        icon.stop()
        flyout.window.destroy()

    api = Api(cfg, state, history, net, {
        "hide": lambda: flyout.hide(),
        "quit": quit_app,
        "set_paused": set_paused,
        "rotate_token": rotate_token,
        "hotkey_label": lambda: flyout.hotkey_label(),
    }, ts=ts)
    flyout = Flyout(api)

    icon = pystray.Icon(
        "ClipSync",
        make_icon("ok"),
        "ClipSync",
        menu=pystray.Menu(
            pystray.MenuItem("Open ClipSync", lambda: flyout.toggle(), default=True),
            pystray.MenuItem("Pair iPhone…", lambda: flyout.show("pair")),
            pystray.MenuItem("Pause sync", lambda: set_paused(not state.paused), checked=lambda _i: state.paused),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit ClipSync", quit_app),
        ),
    )

    def on_change() -> None:
        update_tray()
        flyout.refresh()

    history.listeners.append(flyout.refresh)
    state.listeners.append(on_change)
    net.listeners.append(on_change)
    ts.listeners.append(on_change)

    icon.run_detached()  # tray on its own thread; the GUI loop needs the main thread
    webview.start(flyout.started, private_mode=True)
