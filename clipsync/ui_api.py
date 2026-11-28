"""Python methods the flyout's JavaScript calls (window.pywebview.api.*).

Only public methods are exposed to the page; everything else is underscore-prefixed.
"""
import base64
import io
import os
import time

import qrcode
from PIL import Image

from . import clipboard, config, system, tailscale
from .history import age

THUMB_PX = 320


def _ago(ts: float) -> str:
    a = age(ts)
    return "just now" if a == "now" else f"{a} ago"


class Api:
    def __init__(self, cfg, state, history, net, actions, ts=None):
        self._cfg = cfg
        self._state = state
        self._history = history
        self._net = net
        self._ts = ts  # TailscaleStatus, or None
        self._actions = actions  # dict of callables owned by app.py (hide, quit, rotate, notify…)
        self._thumbs = {}

    def _tailscale(self) -> dict:
        if not self._ts:
            return {"installed": False, "running": False}
        return self._ts.get() | {"url": self._ts.url()}

    # ---------- status ----------
    def get_state(self) -> dict:
        net = self._net.get()
        ts = self._tailscale()
        issue = system.problem(net, ts)
        st = self._state
        level = "paused" if st.paused else ("problem" if issue else "ok")
        return {
            "level": level,
            "issue": issue,
            "paused": st.paused,
            "network": net.get("name"),
            "category": net.get("category"),
            "ip": net.get("ip"),
            "tailscale": ts,
            "host_url": st.host_url,
            "phone_seen": _ago(st.phone_seen) if st.phone_seen else None,
            "phone_action": st.phone_action,
            "hotkey": self._actions["hotkey_label"](),
            "accent": system.accent_color(),
        }

    def set_paused(self, paused: bool) -> bool:
        self._actions["set_paused"](bool(paused))
        return self._state.paused

    # ---------- history ----------
    def list_items(self, query: str = "", source: str = "all") -> list:
        q = (query or "").strip().lower()
        out = []
        for item in self._history.list():
            if source == "pinned" and not item.get("pinned"):
                continue
            if source in ("pc", "iphone") and item["source"] != source:
                continue
            text = None
            if item["type"] == "text":
                clip = self._history.get(item["id"])
                text = clip[1][:600] if clip else item["preview"]
                if q and q not in text.lower():
                    continue
            elif q and q not in item["preview"].lower() and q not in ("image", "img", "photo", "screenshot"):
                continue
            out.append({
                "id": item["id"],
                "type": item["type"],
                "source": item["source"],
                "age": _ago(item["ts"]),
                "pinned": bool(item.get("pinned")),
                "text": text,
                "preview": item["preview"],
                "thumb": self._thumb(item) if item["type"] == "image" else None,
            })
        return out

    def _thumb(self, item) -> str | None:
        key = (item["id"], item["hash"])
        if key not in self._thumbs:
            clip = self._history.get(item["id"])
            if not clip:
                return None
            with Image.open(io.BytesIO(clip[1])) as img:
                img.thumbnail((THUMB_PX, THUMB_PX))
                buf = io.BytesIO()
                img.convert("RGB").save(buf, "JPEG", quality=82)
            self._thumbs[key] = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
        return self._thumbs[key]

    def copy_item(self, item_id: int) -> bool:
        clip = self._history.get(int(item_id))
        if not clip:
            return False
        clipboard.set_clip(*clip)
        self._history.add(*clip, source=next(
            (i["source"] for i in self._history.list() if i["id"] == int(item_id)), "pc"))
        return True

    def toggle_pin(self, item_id: int, pinned: bool) -> bool:
        return self._history.set_pinned(int(item_id), bool(pinned))

    def delete_item(self, item_id: int) -> bool:
        return self._history.delete(int(item_id))

    def clear_history(self) -> bool:
        self._history.clear(keep_pinned=True)
        return True

    # ---------- pairing ----------
    def get_pairing(self) -> dict:
        st = self._state
        if not st.pairing_code or time.time() > st.pairing_expires - 30:
            st.new_pairing_code()
        st.pairing_opened = time.time()
        ts_url = self._tailscale().get("url")
        # In "Tailscale only" mode the LAN address is refused, so the QR must use the tailnet one.
        base = ts_url if (self._cfg.get("tailscale_only") and ts_url) else st.ip_url
        img = qrcode.make(f"{base}/setup?code={st.pairing_code}", border=2, box_size=8)
        buf = io.BytesIO()
        img.save(buf, "PNG")
        return {
            "qr": "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode(),
            "expires_in": int(st.pairing_expires - time.time()),
            "host_url": st.host_url,
            "ip_url": st.ip_url,
            "tailscale_url": ts_url,
            "token": self._cfg["token"],
            "paired": bool(st.phone_seen and st.phone_seen >= st.pairing_opened),
        }

    def pairing_status(self) -> dict:
        st = self._state
        return {"paired": bool(st.phone_seen and st.pairing_opened and st.phone_seen >= st.pairing_opened),
                "expires_in": max(0, int(st.pairing_expires - time.time()))}

    def copy_text(self, text: str) -> bool:
        clipboard.set_text(str(text))  # marked as our own write, so it isn't added to history
        return True

    # ---------- settings ----------
    def get_settings(self) -> dict:
        c = self._cfg
        return {
            "history_max_items": c["history_max_items"],
            "history_ttl_hours": c["history_ttl_hours"],
            "notifications": c.get("notifications", True),
            "tailscale_only": c.get("tailscale_only", False),
            "autostart": system.autostart_enabled(),
            "port": c["port"],
            "hostname": c["hostname"],
            "data_dir": str(config.APP_DIR),
        }

    def set_setting(self, key: str, value) -> dict:
        c = self._cfg
        if key == "history_max_items":
            c[key] = max(5, min(500, int(value)))
        elif key == "history_ttl_hours":
            c[key] = max(0, float(value))
        elif key in ("notifications", "tailscale_only"):
            c[key] = bool(value)
        elif key == "autostart":
            system.set_autostart(bool(value))
        else:
            raise ValueError(f"Unknown setting {key}")
        if key.startswith("history_"):
            self._history.set_limits(c["history_max_items"], c["history_ttl_hours"])
        config.save(c)
        return self.get_settings()

    def rotate_token(self) -> bool:
        self._actions["rotate_token"]()
        return True

    def open_data_folder(self) -> None:
        os.startfile(config.APP_DIR)

    def open_tailscale_download(self) -> None:
        os.startfile(tailscale.DOWNLOAD_URL)

    def refresh_tailscale(self) -> dict:
        return self._tailscale() if not self._ts else (self._ts.refresh() | {"url": self._ts.url()})

    # ---------- window ----------
    def hide(self) -> None:
        self._actions["hide"]()

    def quit(self) -> None:
        self._actions["quit"]()
