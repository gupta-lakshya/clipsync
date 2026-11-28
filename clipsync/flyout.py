"""The Win+V-style flyout window (pywebview / WebView2) and its global hotkey."""
import ctypes
import json
import threading
import time
from ctypes import wintypes
from pathlib import Path

import webview
import win32api
import win32con
import win32gui

from . import system

UI_DIR = Path(__file__).resolve().parent / "ui"
WIDTH, HEIGHT = 380, 620  # logical pixels
MARGIN = 12

# Win+Alt+V: Win+V is Windows' own clipboard, Ctrl+Shift+V is "paste as plain text" in many apps.
HOTKEY_MODS = win32con.MOD_WIN | win32con.MOD_ALT | 0x4000  # MOD_NOREPEAT
HOTKEY_VK = ord("V")
HOTKEY_LABEL = "Win + Alt + V"

DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWCP_ROUND = 2


class Flyout:
    def __init__(self, api):
        dark = system.dark_mode()
        self.window = webview.create_window(
            "ClipSync",
            url=str(UI_DIR / "index.html"),
            js_api=api,
            width=WIDTH,
            height=HEIGHT,
            frameless=True,
            easy_drag=False,
            on_top=True,
            hidden=True,
            resizable=False,
            background_color="#202020" if dark else "#f3f3f3",
        )
        self.visible = False
        self.hidden_at = 0.0
        self.hotkey_ok = False
        self.ready = threading.Event()

    # Called by webview.start() on a worker thread once the GUI loop is running.
    def started(self) -> None:
        self.window.events.loaded.wait(15)
        try:
            pref = ctypes.c_int(DWMWCP_ROUND)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                self._hwnd(), DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(pref), 4)
        except Exception:
            pass
        threading.Thread(target=self._hotkey_loop, daemon=True).start()
        self.ready.set()

    def _hwnd(self) -> int:
        return self.window.native.Handle.ToInt32()

    # ---- show / hide ----
    def toggle(self, tab: str | None = None) -> None:
        if self.visible:
            self.hide()
        elif time.time() - self.hidden_at > 0.4:  # a click on the tray icon blurs us first
            self.show(tab)

    def show(self, tab: str | None = None) -> None:
        if not self.ready.wait(10):
            return
        hwnd = self._hwnd()
        self._position(hwnd)
        self.window.show()
        self.visible = True
        try:
            win32gui.SetForegroundWindow(hwnd)
        except Exception:
            pass
        self.js(f"onShow({json.dumps(tab)})")

    def hide(self) -> None:
        if self.visible:
            self.visible = False
            self.hidden_at = time.time()
            self.window.hide()

    def js(self, code: str) -> None:
        try:
            self.window.evaluate_js(code)
        except Exception:
            pass

    def refresh(self) -> None:
        if self.visible:
            self.js("refresh()")

    def _position(self, hwnd: int) -> None:
        """Bottom-right of the work area (above the taskbar) on the monitor with the cursor."""
        monitor = win32api.MonitorFromPoint(win32api.GetCursorPos(), win32con.MONITOR_DEFAULTTONEAREST)
        left, top, right, bottom = win32api.GetMonitorInfo(monitor)["Work"]
        scale = ctypes.windll.user32.GetDpiForWindow(hwnd) / 96 or 1
        wl, wt, wr, wb = win32gui.GetWindowRect(hwnd)
        w, h = wr - wl, wb - wt
        m = int(MARGIN * scale)
        win32gui.SetWindowPos(hwnd, win32con.HWND_TOPMOST, right - w - m, bottom - h - m, 0, 0,
                              win32con.SWP_NOSIZE)

    # ---- global hotkey ----
    def _hotkey_loop(self) -> None:
        user32 = ctypes.windll.user32
        self.hotkey_ok = bool(user32.RegisterHotKey(None, 1, HOTKEY_MODS, HOTKEY_VK))
        if not self.hotkey_ok:
            print(f"Hotkey {HOTKEY_LABEL} is taken by another app")
            return
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == win32con.WM_HOTKEY:
                self.toggle()

    def hotkey_label(self) -> str:
        return HOTKEY_LABEL if self.hotkey_ok else f"{HOTKEY_LABEL} (unavailable)"
