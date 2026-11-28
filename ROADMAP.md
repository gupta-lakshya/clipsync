# ClipSync roadmap

The POC works: text and images sync both ways with Back Tap, plus a shared history. This file lists what
could come next, grouped by theme, with rough effort and dependencies. Reliability bugs are tracked
separately in [KNOWN_ISSUES.md](KNOWN_ISSUES.md).

Effort: **S** ≈ under 1 h · **M** ≈ half a day · **L** ≈ 1–3 days

---

## 1. Privacy: detect, mask and expire sensitive content

Today, only content that **password managers mark as secret** is excluded. OTPs, card numbers, IDs
and API keys copied from anywhere else are stored for 24 h and shown in plain text in history.

### 1a. PII / secret detector (M)
A local classifier, `clipsync/sensitive.py`, runs on every new item before it reaches history.
Nothing is sent to the cloud. Each detection returns a type and a span:

| Type | Detection |
|---|---|
| OTP / verification code | 4–8 digit codes, especially near "OTP", "code", "verification", or from SMS/email-style text |
| Payment card | 13–19 digits with spaces or dashes, **Luhn checksum** |
| Aadhaar | 12 digits, **Verhoeff checksum** |
| PAN (India) | `[A-Z]{5}[0-9]{4}[A-Z]` |
| IFSC / IBAN / bank account | Format plus checksum where one exists (IBAN mod-97) |
| API keys and tokens | Known prefixes (`sk-`, `ghp_`, `AKIA`, `xox`), JWTs (`eyJ…`), PEM blocks, high-entropy strings |
| Passwords | Short single-token strings with mixed classes and high entropy (heuristic, lower confidence) |
| Email / phone | Standard patterns (lowest severity) |

- **Start with:** regex plus checksums. This is fast, explainable and has few false positives.
- **Later, optionally:** [Microsoft Presidio](https://github.com/microsoft/presidio) (runs locally)
  for names and addresses.

### 1b. Masking (S, after 1a)
- **Hide sensitive items in lists:** history lists, the tray menu and toasts show them masked, e.g.
  `🔒 OTP ••••56`, `🔒 Card •••• 4242`.
- **The real value is used only when you deliberately pick that item** to copy.
- **The full value is never written to the log.**

### 1c. Short retention for sensitive items (S, after 1a)
- **Per-type time limits**, e.g. OTP 2 min, card / ID / API key 5 min, everything else 24 h.
- **Wipe them properly:** when the time is up, delete the item from history *and* clear it from the
  Windows clipboard if it's still there, as password managers do.
- **Configurable** in `config.json`, or via a settings UI (§2).

### 1d. Encrypt history at rest (S)
- Encrypt `history/*` with Windows **DPAPI** (`win32crypt.CryptProtectData`), so other Windows users
  and copied disk files can't read it.

### 1e. HTTPS (M)
- **Local CA** limited by name constraints to `ideapad-clip.local` and private IP ranges.
- **One-time install** of the CA profile on the iPhone.
- **Removes the "plain HTTP" risk**, so ClipSync is safe on shared or college Wi-Fi.

---

## 2. Windows UI revamp (M–L): ✅ first version shipped

The flyout (Win+Alt+V or a tray click) now has History, Pair and Settings tabs, live status, pinning
and image thumbnails. Still open: the acrylic/Mica backdrop, paste-into-the-previous-app on select (like Win+V),
a configurable hotkey, and a first-run wizard.

Original plan:

- **History flyout** (like Win+V), opened with a global hotkey (e.g. `Win+Shift+V`) or by clicking the tray icon:
  - search;
  - image thumbnails;
  - 💻/📱 source badges;
  - pin and favourite items;
  - delete one item;
  - masked sensitive items, with a click-to-reveal option.
- **Settings window:**
  - history size and time limits;
  - which sensitive types to mask or expire;
  - pause sync;
  - start at login;
  - hostname and port;
  - rotate token;
  - network status.
- **First-run wizard:**
  - checks the firewall and Private network;
  - shows the pairing QR;
  - waits for the phone's first request and shows "✅ iPhone connected".
- **Live status in the tray:**
  - icon states: connected (phone seen recently), paused, network problem (Public network, no Wi-Fi);
  - a tooltip with the last sync time.
- **Tech options:**
  - `pywebview` or a small local web UI: reuses Python, quickest.
  - **WinUI 3 / .NET**: most native look, but a rewrite of the shell.
  - Recommendation: **pywebview** plus a fluent-style web UI, so it can also be served to the phone (§4).

---

## 3. Shared history improvements (S–M)

History is already shared (one timeline across both devices). Next:
- **Pin items:** pinned items are exempt from the time and size limits (snippets, addresses, templates).
- **Delete from the phone:** a `DELETE /history/{id}` route and a "Delete" option in the PC History Shortcut.
- **Image thumbnails in the iPhone picker:** `Choose from List` can show images when given a list of
  files instead of text lines.
- **Search:** add `GET /history?q=` for both the flyout and Shortcuts.
- **Optional history sync to a second PC** or other devices (see §5).

---

## 4. Make it tangible: easier to install, show and use

| Idea | Effort | Why it matters |
|---|---|---|
| **One-tap iPhone setup** via iCloud Shortcut links with **Import Questions** (asks for URL and token on install) | S | Replaces about 10 minutes of manual Shortcut building with three taps. The biggest setup improvement. |
| **Windows installer** (PyInstaller `.exe` + Inno Setup): bundles Python, firewall rule, autostart, uninstaller | M | No venv or terminal. Installs like a normal app. |
| **Control Center / Lock Screen / Home Screen widget** buttons for Get, Send and History (iOS 18 supports Shortcuts in Control Center) | S | One-tap access besides Back Tap, and visible in demos. |
| **"Pasted from PC" preview** in the iPhone notification (first 60 characters, or the image) | S | Confirms *what* arrived, not just that something did. |
| **Web history page** at `/` (token or pairing protected), styled like an app and saved to the Home Screen as a web app | M | A real-looking iPhone "app" without a Mac: history, search, tap to copy. |
| **Push notification when the PC copies** (via ntfy.sh or a self-hosted server); tapping it runs Get from PC | M | Gets closer to automatic PC → phone. |
| **Files** (PDF, docs): `POST /file` → `Downloads\ClipSync`, with a toast that opens the folder | S | Covers the most common next request after text and images. |
| **Name, icon and landing page** with a 30-second demo GIF | S | Makes it shareable. |
| **Metrics in the tray:** syncs today, average latency | S | Shows it's working; useful in a demo. |
| **Proper test suite** in `tests/` (pytest, mocking the clipboard where possible) plus GitHub Actions on `windows-latest` | M | Lets the project change safely. |

---

## 5. Platform reach (L)
- **Android:** an HTTP-Shortcuts or Tasker profile hitting the same API. No server changes needed.
- **Second PC or Mac:** a peer agent; the hub becomes a "last writer wins" relay.
- **Away from the hotspot:** an optional relay (Cloudflare Tunnel or Tailscale) with end-to-end
  encryption, so sync works when the devices are on different networks.
- **Native iOS app** (needs a Mac): a keyboard extension with a "paste from PC" button, and widgets.

---

## Suggested order
1. **KNOWN_ISSUES fixes:** reliability after restarts or hotspot changes.
2. **PII detector, masking and short retention for sensitive items** (§1a–1c): the biggest privacy improvement.
3. **One-tap iPhone setup and a Windows installer** (§4): the biggest usability improvement.
4. **History flyout and settings UI** (§2).
5. **HTTPS** (§1e) before using it on any shared network.
