"""Tray agent: wires the clipboard watcher, HTTP server, mDNS and tray icon together."""
import os
import secrets
import sys
import threading
import time

import pystray
import qrcode
import uvicorn
import win32api
import win32event
import winerror
from PIL import Image, ImageDraw
from winotify import Notification

from . import clipboard, config
from .discovery import Advertiser
from .history import History, age
from .server import create_app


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


def notify(title: str, message: str) -> None:
    def show():
        try:
            Notification(app_id="ClipSync", title=title, msg=message[:200]).show()
        except Exception:
            pass

    threading.Thread(target=show, daemon=True).start()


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


def make_icon(paused: bool) -> Image.Image:
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    color = (140, 140, 140, 255) if paused else (10, 132, 255, 255)
    d.rounded_rectangle((4, 4, 60, 60), radius=14, fill=color)
    d.rounded_rectangle((16, 14, 40, 44), radius=4, outline="white", width=4)
    d.rounded_rectangle((26, 22, 50, 52), radius=4, fill=color, outline="white", width=4)
    return img


def show_pairing(state: State) -> None:
    qr_path = config.APP_DIR / "pairing.png"
    qrcode.make(f"{state.ip_url}/setup?code={state.new_pairing_code()}").save(qr_path)
    os.startfile(qr_path)


def rotate_token(cfg: dict, state: State) -> None:
    cfg["token"] = secrets.token_urlsafe(16)
    config.save(cfg)
    state.pairing_code = ""
    notify("ClipSync token rotated", "Old token no longer works. Use Show pairing QR to update your Shortcuts.")


def watch_network(cfg: dict, state: State, get_advertiser, stop: threading.Event) -> None:
    """Follow the laptop to new networks (hotspot ↔ home Wi-Fi) without a restart."""
    current = config.lan_ip()
    while not stop.wait(10):
        ip = config.lan_ip()
        if ip == current or ip == "127.0.0.1":
            continue
        current = ip
        state.ip_url = f"http://{ip}:{cfg['port']}"
        print(f"Network changed, now at {state.ip_url}")
        advertiser = get_advertiser()
        if advertiser:
            try:
                advertiser.update(ip)
            except Exception as e:
                print(f"mDNS update failed: {e}")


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

    history = History(config.HISTORY_DIR, cfg["history_max_items"], cfg["history_ttl_hours"])
    stop = threading.Event()
    threading.Thread(target=watch_clipboard, args=(history, state, stop), daemon=True).start()

    server = uvicorn.Server(
        uvicorn.Config(create_app(cfg, history, state, notify), host="0.0.0.0",
                       port=cfg["port"], log_level="warning")
    )
    threading.Thread(target=server.run, daemon=True).start()

    advertiser = None
    try:
        advertiser = Advertiser(cfg["hostname"], ip, cfg["port"])
        advertiser.start()
    except Exception as e:
        print(f"mDNS unavailable, use {state.ip_url}: {e}")

    threading.Thread(target=watch_network, args=(cfg, state, lambda: advertiser, stop), daemon=True).start()
    print(f"ClipSync running at {state.host_url} ({state.ip_url})")

    # ---- tray ----
    def toggle_pause(icon, _item):
        state.paused = not state.paused
        icon.icon = make_icon(state.paused)

    def restore(item_id):
        def action(_icon, _item):
            clip = history.get(item_id)
            if clip:
                clipboard.set_clip(*clip)
                history.add(*clip, source="pc")
        return action

    def recent_items():
        items = history.list()[:15]
        if not items:
            yield pystray.MenuItem("(empty)", None, enabled=False)
        for i in items:
            label = f"{'📱' if i['source'] == 'iphone' else '💻'} {age(i['ts'])} · {i['preview'][:50]}"
            yield pystray.MenuItem(label, restore(i["id"]))

    def quit_app(icon, _item):
        stop.set()
        server.should_exit = True
        if advertiser:
            advertiser.stop()
        icon.stop()

    icon = pystray.Icon(
        "ClipSync",
        make_icon(False),
        "ClipSync",
        menu=pystray.Menu(
            pystray.MenuItem(f"ClipSync · {state.host_url}", None, enabled=False),
            pystray.MenuItem("Show pairing QR", lambda: show_pairing(state)),
            pystray.MenuItem("Recent", pystray.Menu(recent_items)),
            pystray.MenuItem("Pause sync", toggle_pause, checked=lambda _i: state.paused),
            pystray.MenuItem("Clear history", lambda: history.clear()),
            pystray.MenuItem("Rotate token", lambda: rotate_token(cfg, state)),
            pystray.MenuItem("Open data folder", lambda: os.startfile(config.APP_DIR)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", quit_app),
        ),
    )
    history.listeners.append(icon.update_menu)
    icon.run()
