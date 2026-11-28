# ClipSync architecture

ClipSync gives a Windows laptop and an iPhone a shared clipboard, similar to Apple's Universal Clipboard.
The **laptop is the hub**: it runs a small agent that owns the clipboard state and history.
The **iPhone is a client**: it has no app, only Shortcuts that make HTTP requests when you tap
the back of the phone.

```
┌──────────────────────── iPhone ────────────────────────┐            ┌──────────────────────── Windows laptop ─────────────────────────┐
│                                                         │            │  ClipSync agent  (pythonw -m clipsync, one process)            │
│  Back Tap ×2 ─► Shortcut "Get from PC"                  │            │                                                                 │
│                   GET /clip ───────────────────────────────┐        │  ┌──────────────┐   ┌───────────────┐   ┌───────────────────┐  │
│                   Copy to Clipboard                      │ │        │  │ Tray icon    │   │ HTTP server   │   │ Clipboard watcher │  │
│                                                         │ │  Wi-Fi │  │ (pystray,    │   │ (FastAPI +    │   │ (polls Windows    │  │
│  Back Tap ×3 ─► Shortcut "Send to PC"                   │ ├───────►│  │  main thread)│   │  uvicorn,     │   │  sequence number) │  │
│                   Get Clipboard                         │ │  HTTP  │  └──────┬───────┘   │  :8765)       │   └─────────┬─────────┘  │
│                   POST /clip  (file body) ─────────────────┤ + token│         │           └───────┬───────┘             │            │
│                                                         │ │        │         ▼                   ▼                     ▼            │
│  Home screen ──► Shortcut "PC History"                  │ │        │  ┌──────────────────────────────────────────────────────────┐  │
│                   GET /history.txt → pick → GET /history/{id} ─┘   │  │ clipboard.py (Win32 clipboard)   history.py (disk store) │  │
│                                                         │            │  └──────────────────────────────────────────────────────────┘  │
│  Bonjour resolves ideapad-clip.local ◄──────── mDNS ───────────────│  discovery.py (zeroconf)        Toasts (winotify)             │
└─────────────────────────────────────────────────────────┘            └─────────────────────────────────────────────────────────────────┘
```

## Why this shape
| Constraint | Consequence |
|---|---|
| No Mac, so no native iOS app can be built | The iPhone side is the **Shortcuts app**. It can make HTTP requests and read or write the clipboard. |
| iOS blocks third-party background clipboard access | The phone can't watch or push on its own. A user gesture (**Back Tap**) starts every sync. |
| Windows has no such limit | The laptop watches its clipboard continuously and is always ready to serve or receive. |
| Shortcuts can't use Bluetooth or raw sockets | Transport is **HTTP over the local network**: a phone hotspot or home Wi-Fi. |
| Phones can't reach a laptop behind its IP changing | **mDNS** announces a stable name, `ideapad-clip.local`. |

## Components (`clipsync/`)
| File | Responsibility |
|---|---|
| `__main__.py` | Entry point: `python -m clipsync` calls `app.main()`. |
| `app.py` | Wiring and lifecycle: single-instance lock, threads, tray icon and menu, toasts, token rotation, network watcher. |
| `flyout.py` | Win+V-style flyout window (pywebview on WebView2), positioning above the taskbar, Win+Alt+V hotkey. |
| `ui_api.py` | Python methods the flyout's JavaScript calls: history list, search, pin, delete, pairing, settings, status. |
| `ui/` | Flyout UI (`index.html`, `style.css`, `app.js`): Fluent styling with Segoe UI Variable and Segoe Fluent Icons. |
| `system.py` | Windows integration: network and firewall status (via PowerShell, cached), start-at-login shortcut, accent color, dark mode. |
| `server.py` | HTTP API (FastAPI): auth, upload parsing (image / RTF / HTML / text), pairing page. |
| `clipboard.py` | Win32 clipboard read/write for text and images, secret detection, echo suppression. |
| `history.py` | Persistent, de-duplicated, size- and time-limited history; notifies listeners on change. |
| `discovery.py` | mDNS service and hostname announcement (zeroconf), re-announcement on IP change. |
| `config.py` | `%APPDATA%\ClipSync\config.json` (port, hostname, token, history limits), LAN IP lookup. |

## Process and threads
One process, started at login by `ClipSync.lnk` in the Startup folder (`pythonw.exe -m clipsync`, no
console). A named mutex `Global\ClipSyncAgent` stops a second copy from starting. Without a console,
stdout and stderr go to `%APPDATA%\ClipSync\clipsync.log`.

| Thread | What it does |
|---|---|
| **Main** | pywebview GUI loop (WebView2) hosting the hidden flyout window. Quitting destroys the window and ends the process. |
| **Tray** | `pystray` icon message loop (`run_detached`). Left-click toggles the flyout; the icon shows ok, paused or problem. |
| **Hotkey** | `RegisterHotKey(Win+Alt+V)` plus a message loop that toggles the flyout. |
| **Network status** | Refreshes network name, category and firewall rule via PowerShell when the cached value is over 20 s old. |
| **HTTP server** | `uvicorn` serving the FastAPI app on `0.0.0.0:8765`, so every interface and any IP works. |
| **Clipboard watcher** | Every 0.4 s, compares `GetClipboardSequenceNumber()`. On change, reads the clipboard and adds it to history. |
| **Network watcher** | Every 10 s, checks the LAN IP. On change, updates the fallback URL and re-announces mDNS. |
| zeroconf (internal) | Answers mDNS queries for `ideapad-clip.local` and the `_http._tcp` service. |
| Toasts (short-lived) | Each notification runs on its own thread, because `winotify` shells out to PowerShell. |

## Data flows

### Laptop → iPhone ("Get from PC", double tap)
```mermaid
sequenceDiagram
    participant U as You
    participant PC as Laptop agent
    participant P as iPhone Shortcut
    U->>PC: Ctrl+C (any app)
    PC->>PC: watcher sees new sequence number → history.add(source="pc")
    U->>P: double-tap back
    P->>PC: GET /clip  (X-Token)
    PC->>PC: auth → not paused → read live clipboard
    alt text
        PC-->>P: 200 text/plain; charset=utf-8
    else image
        PC-->>P: 200 image/png
    else empty or password-manager secret
        PC-->>P: 204 No Content
    end
    P->>P: Copy to Clipboard → "Pasted from PC"
```
`GET /clip` reads the **live** Windows clipboard, not history, so it always returns the latest copy,
even one made a millisecond ago.

### iPhone → Laptop ("Send to PC", triple tap)
```mermaid
sequenceDiagram
    participant P as iPhone Shortcut
    participant PC as Laptop agent
    P->>P: Get Clipboard
    P->>PC: POST /clip  (X-Token, body = clipboard as file)
    PC->>PC: size check (≤ 30 MB, streamed)
    PC->>PC: classify body
    Note right of PC: image (PNG/JPEG/HEIC…) → PNG<br/>RTF (Notes, Mail) → plain text + keep RTF<br/>HTML (Safari) → plain text<br/>else → UTF-8 text
    PC->>PC: write Windows clipboard (records sequence number to ignore)
    PC->>PC: history.add(source="iphone")
    PC-->>P: 200 {"ok":true,"type":…,"id":…}
    PC->>PC: toast "📱 From iPhone: <preview>"
```

### Clipboard history ("PC History" shortcut)
1. `GET /history.txt` returns one line per item: `#<id> · <💻|📱> <age> · <preview>`.
2. The Shortcut splits the lines → **Choose from List** → extracts `<id>` with the regex `\d+`.
3. `GET /history/{id}` returns the item (text or PNG) → **Copy to Clipboard**.

`GET /history` returns the same list as JSON for other clients. The tray's **Recent** submenu reads
the same store. Clicking an item puts it back on the Windows clipboard and moves it to the top.

### Pairing
1. Tray → **Show pairing QR** creates a **one-time code** (valid 10 minutes) and opens a QR for
   `http://<lan-ip>:8765/setup?code=<code>`. The QR never contains the token.
2. The iPhone Camera opens it in Safari. `/setup` checks the code and shows the hostname URL, the
   fallback IP URL and the token, each with a copy button.
3. You paste the URL and token into the Shortcuts once.

The QR uses the IP rather than `.local` because the IP works on the very first request.

## Clipboard handling (`clipboard.py`)
| Topic | How |
|---|---|
| Reading | Prefers `CF_UNICODETEXT`, then a bitmap (via Pillow `ImageGrab.grabclipboard`) → PNG. Files copied in Explorer: the first image file (≤ 25 MB) is loaded. |
| Writing text | `CF_UNICODETEXT`, plus `Rich Text Format` when the iPhone sent RTF, so Word keeps formatting. |
| Writing images | `CF_DIB` (BMP with the 14-byte file header removed) for all apps, plus the registered `PNG` format to keep transparency. |
| Busy clipboard | `OpenClipboard` is retried for up to about 1 s, because other apps hold it briefly. |
| Echo suppression | After its own write, the agent stores the new sequence number. The watcher skips that number, so phone uploads aren't re-recorded as "PC" copies. |
| Secrets | If the copying app adds `ExcludeClipboardContentFromMonitorProcessing` or `Clipboard Viewer Ignore`, or sets `CanIncludeInClipboardHistory` / `CanUploadToCloudClipboard` to 0, the content is **never returned or stored**. This is what Bitwarden, 1Password, KeePass and similar apps do. |

## History store (`history.py`)
```
%APPDATA%\ClipSync\
├── config.json        port, hostname, token, history_max_items (25), history_ttl_hours (24)
├── clipsync.log       output when running without a console
├── pairing.png        last pairing QR
└── history\
    ├── index.json     [{id, type, ts, source, hash, preview, file}, …] newest first
    ├── 41.txt
    └── 42.png
```
- **De-duplication:** the SHA-1 of the content. Copying something again moves it to the top
  instead of adding a duplicate.
- **Limits:** items older than the time limit, or beyond the 25 newest, are removed together with their files.
  Pruning runs on every add and list.
- **Change listeners:** history notifies its listeners on every change. The tray uses this to refresh the Recent menu.
- **Thread safety:** a single lock guards the index, because the server, watcher and tray all write to it.

## HTTP API (`server.py`)
| Route | Auth | Purpose |
|---|---|---|
| `GET /ping` | none | Health check: `{"app":"clipsync","ok":true}`. |
| `GET /clip` | token, not paused | Current PC clipboard. 204 if empty or secret. |
| `POST /clip` | token, not paused | Set the PC clipboard. Accepts a raw body, multipart or form data. |
| `GET /history` | token, not paused | JSON list of history items. |
| `GET /history.txt` | token, not paused | Text list, one line per item, for Shortcuts. |
| `GET /history/{id}` | token, not paused | One history item. |
| `GET /setup?code=` | one-time code | Pairing page. |

Status codes: `401` bad or missing token, `403` expired pairing code, `404` unknown history ID, `413` upload too
large, `423` paused from the tray.

## Security model
| Threat | Mitigation | Status |
|---|---|---|
| Another device on the network reads or writes the clipboard | 128-bit token, checked in constant time, on every route except `/ping`. | ✅ |
| Token leaks (QR photo, Safari history) | QR carries a 10-minute one-time code, not the token. **Rotate token** in the tray invalidates the old one immediately. | ✅ |
| Password-manager secrets leaking to the phone or disk | Windows "exclude" formats are honoured: never served, never stored. | ✅ |
| Large-upload DoS | 30 MB cap, enforced while the upload is still arriving. | ✅ |
| Strangers on the network | Firewall rule allows TCP 8765 on **Private** networks only. Intended for a personal hotspot or home Wi-Fi. The Tailscale rule allows any network type, but only from Tailscale addresses (`100.64.0.0/10`, `fd7a:115c:a1e0::/48`). | ✅ |
| Eavesdropping on the Wi-Fi | **Over Tailscale:** encrypted end to end (WireGuard). **Over the local URL:** plain HTTP; acceptable on a personal hotspot, needs HTTPS for shared networks. | ✅ Tailscale / ⚠️ local |
| Local-network access when only Tailscale should be used | Optional **Tailscale only** setting: the server returns 403 to any client outside the tailnet (localhost excepted). | ✅ opt-in |
| Other confidential data (OTPs, card numbers) in history | Only covered when a password manager marks it. | ⚠️ see ROADMAP |

## Networking
- **Listening:** the server listens on `0.0.0.0:8765` and `[::]:8765` (dual stack: Tailscale names resolve to
  IPv4 and IPv6, and iOS often tries IPv6 first). A new IP doesn't need a server restart.
- **Tailscale:** `tailscale.py` reads the local `tailscale status --json` (no network calls) for the
  MagicDNS name and `100.x` address, and checks the `ClipSync (Tailscale)` firewall rule. When Tailscale is
  connected, a Public or blocked Wi-Fi is no longer reported as a problem, because the phone can still
  reach the PC through the tailnet. On the same network Tailscale connects directly over the LAN;
  otherwise it goes through the internet (direct where possible, otherwise via its relays), always encrypted.
- **Finding the LAN IP:** `config.lan_ip()` asks Windows which interface reaches the internet,
  without sending any packets. This skips WSL/Hyper-V adapters in the common case.
- **mDNS:** `discovery.py` announces the service `ClipSync._http._tcp.local.` and the address record
  `ideapad-clip.local → <lan-ip>` (IPv4). The iPhone resolves `.local` names natively.
- **Network changes:** the network watcher re-announces mDNS when the IP changes. Several edge
  cases are documented in [KNOWN_ISSUES.md](KNOWN_ISSUES.md).

## Install footprint (`scripts/install.ps1`)
- **Firewall:** an inbound rule `ClipSync`, TCP 8765, Private profile. `-AllowPublic` adds the Public profile.
  A second rule, `ClipSync (Tailscale)`, allows TCP 8765 on any profile, but only from Tailscale addresses.
- **Autostart:** `ClipSync.lnk` in `shell:startup` → `.venv\Scripts\pythonw.exe -m clipsync`, working
  directory set to the repo.

## iPhone side
The Shortcuts are documented step by step in [ios/SHORTCUTS.md](ios/SHORTCUTS.md).
| Shortcut | Trigger | Actions |
|---|---|---|
| Get from PC | Back Tap ×2 | Get Contents of URL (GET `/clip`, `X-Token`) → Copy to Clipboard → Show Notification |
| Send to PC | Back Tap ×3, Share Sheet | Get Clipboard → Get Contents of URL (POST `/clip`, body File) → Show Notification |
| PC History | Home Screen | GET `/history.txt` → Split Text → Choose from List → Match `\d+` → GET `/history/{id}` → Copy |

## Testing
The current tests are throwaway scripts outside the repo. They cover:
- clipboard round-trips for text, Unicode and images;
- every API route and status code;
- RTF from Notes and HTML from Safari;
- secret detection;
- echo suppression in the watcher;
- pairing-code expiry, upload limit and token rotation.

They write to the real Windows clipboard, saving and restoring it. Moving them into `tests/` is on the roadmap.
