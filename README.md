# ClipSync: Universal Clipboard for Windows ↔ iPhone

Copy on the PC, **double-tap the back of the iPhone** to paste it there.
Copy on the iPhone, **triple-tap** and it's on the PC clipboard. Text and images, plus a shared
25-item history. Everything stays on your local network.

```
iPhone (Shortcuts + Back Tap) ──HTTP + token, LAN──► Windows tray agent (Python)
                                                     clipboard watcher · history · mDNS · toasts
```

## PC setup
```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
powershell -ExecutionPolicy Bypass -File scripts\install.ps1   # firewall rule + start at login (asks for admin)
.venv\Scripts\pythonw -m clipsync                               # start now (tray icon appears)
```
Your Wi-Fi must be a **Private** network (Settings → Network & internet → Wi-Fi → your network), or run
`install.ps1 -AllowPublic`. On shared Wi-Fi, that exposes the port to everyone there. The token protects
it, but traffic isn't encrypted.

## iPhone setup
See [ios/SHORTCUTS.md](ios/SHORTCUTS.md).

## More docs
- [ARCHITECTURE.md](ARCHITECTURE.md): how it works (components, threads, data flows, security model)
- [KNOWN_ISSUES.md](KNOWN_ISSUES.md): network and IP-change edge cases
- [ROADMAP.md](ROADMAP.md): privacy (PII masking, short retention), UI revamp, shared history, ideas for making it a real product

## Windows app
Click the tray icon or press **Win + Alt + V** to open the ClipSync flyout (Windows 11 style, follows
light/dark mode and your accent color):
- **History:** search, filter by PC / iPhone / pinned, image thumbnails. Click or press Enter to copy, pin
  items so they never expire, and delete single items. Arrow keys navigate, Esc closes.
- **Pair:** QR code, URL and token with copy buttons. It switches to "iPhone connected" when the phone checks in.
- **Settings:** start with Windows, notifications, history retention and size, clear history, rotate token.
- **Status:** shows when the iPhone last synced, the current network, and a warning when the iPhone can't
  reach the PC (e.g. the network is Public or the firewall rule is missing).

Right-click the tray icon for Open, Pair iPhone, Pause sync and Quit.

## Privacy
- Copies that password managers mark as secret (Bitwarden, 1Password, KeePass, etc.) are never stored or sent to the phone.
- The pairing QR holds a one-time code valid for 10 minutes, not the token.
- Uploads are capped at 30 MB. Traffic is plain HTTP, so use it on your own Wi-Fi or hotspot, or use Tailscale (below).
- The agent follows network changes (home Wi-Fi ↔ hotspot) automatically.

## Tailscale (optional): secure sync on any network
[Tailscale](https://tailscale.com) puts your laptop and iPhone on a private, encrypted network.
Point your Shortcuts at the laptop's Tailscale name and Tailscale picks the route:

| Situation | Route |
|---|---|
| Same Wi-Fi or hotspot | Direct over the local network (as fast as before) |
| Different networks (e.g. phone on mobile data) | Through the internet, end-to-end encrypted |
| Laptop on a Public/college Wi-Fi | Still works. The Tailscale firewall rule doesn't depend on the network type. |

Setup:
1. Install Tailscale on the PC ([download](https://tailscale.com/download/windows)) and on the iPhone (App Store).
   Sign in to the **same account** on both, and leave the iPhone's Tailscale VPN on.
2. Run `scripts\install.ps1` again. It adds a firewall rule that allows ClipSync **only from Tailscale
   addresses**, on any network.
3. Open ClipSync → **Pair**. Copy the **Tailscale URL** (e.g. `http://ideapad.tail1234.ts.net:8765`) into
   your Shortcuts instead of `ideapad-clip.local`. See [ios/SHORTCUTS.md](ios/SHORTCUTS.md#using-tailscale).
4. Optional: Settings → **Tailscale only** makes ClipSync refuse anything that doesn't come through Tailscale.

**Catch:** Tailscale needs internet to connect the devices (the data itself stays local on the same network).
On a hotspot with mobile data off, use the `.local` URL, or the "pick by Wi-Fi name" shortcut variant.

## API (all routes except `/ping` need header `X-Token` or `?token=`)
| Route | |
|---|---|
| `GET /ping` | health check |
| `GET /clip` | current PC clipboard (`text/plain` or `image/png`; 204 if empty) |
| `POST /clip` | set PC clipboard; raw body or multipart, text/image auto-detected |
| `GET /history` · `/history.txt` | recent items (JSON / one line per item) |
| `GET /history/{id}` | one history item |
| `GET /setup?code=` | pairing page for the phone (no token; one-time code from the tray QR) |

Data lives in `%APPDATA%\ClipSync` (`config.json` holds the port, hostname, token and history limits).
Delete `token` from it and restart to rotate the token.

## Uninstall
Quit from the tray, delete `ClipSync.lnk` from `shell:startup`, run
`Remove-NetFirewallRule -DisplayName ClipSync` as admin, and delete `%APPDATA%\ClipSync`.
