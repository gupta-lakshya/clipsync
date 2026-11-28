# iPhone setup (≈10 minutes, once)

You need two values from the PC. Right-click the ClipSync tray icon → **Show pairing QR**, scan it with
the iPhone Camera, and the page that opens has **Copy URL** and **Copy token** buttons.

- `URL`: e.g. `http://ideapad-clip.local:8765` (use the fallback IP URL if `.local` doesn't work)
- `TOKEN`: the secret from the page

In every shortcut below, the **Get Contents of URL** action needs:
**Show More → Headers → Add new header**: Key `X-Token`, Value `TOKEN`.

---

## 1. "Get from PC" (double tap)
Shortcuts app → **+** → name it `Get from PC`.

1. **Get Contents of URL**: `URL/clip`, Method **GET**, header `X-Token`
2. **Copy to Clipboard**: input *Contents of URL*
3. **Show Notification**: `Pasted from PC` *(optional; turn off "Play Sound")*

## 2. "Send to PC" (triple tap + Share Sheet)
1. **Receive** *Text, Images* input from **Share Sheet**; tap "If there's no input" → **Get Clipboard**
2. **Get Contents of URL**: `URL/clip`, Method **POST**, header `X-Token`,
   Request Body **File**, File = *Shortcut Input*
3. **Show Notification**: `Sent to PC`

HEIC photos, PNG, JPEG and text are all detected automatically on the PC. No conversion needed.

## 3. "PC History" (launch from the Home Screen)
1. **Get Contents of URL**: `URL/history.txt`, Method **GET**, header `X-Token`
2. **Split Text**: *Contents of URL* by **New Lines**
3. **Choose from List**: *Split Text*, prompt `Clipboard history`
4. **Match Text**: pattern `\d+` in *Chosen Item*
5. **Get Item from List**: **First Item** of *Matches*
6. **Get Contents of URL**: `URL/history/` + *Item from List* (type the URL, then insert the variable), Method **GET**, header `X-Token`
7. **Copy to Clipboard**: *Contents of URL*
8. **Show Notification**: `Copied from history`

Tip: tap the shortcut's ⓘ → **Add to Home Screen**.

---

## Back Tap
Settings → Accessibility → Touch → **Back Tap**
- **Double Tap** → `Get from PC`
- **Triple Tap** → `Send to PC`

## First-run prompts (allow them once)
- **"Shortcuts would like to find devices on your local network"** → Allow
- **"Allow Send to PC to paste from …"** → **Always Allow**
  (or Settings → Apps → Shortcuts → Paste from Other Apps → **Allow**)
- **"Allow Get from PC to connect to …"** → **Always Allow**

## Using Tailscale
With Tailscale on both devices (see the README), sync works on any network, encrypted.

**Simple: always use Tailscale.** In each shortcut, replace `http://ideapad-clip.local:8765` with the
**Tailscale URL** from the PC's Pair tab, e.g. `http://ideapad.tail1234.ts.net:8765`. Keep the paths
(`/clip`, `/history.txt`, `/history/…`) the same. Leave the Tailscale VPN switched on in the iPhone's
Tailscale app. On the same Wi-Fi it still connects directly; elsewhere it goes through the internet.

**Offline-proof: pick the URL by Wi-Fi name.** Tailscale needs internet to connect the devices, so on a
hotspot with mobile data off, the local URL is safer. Add this at the top of each shortcut, and use the
**URL** variable in place of the address:
1. **Get Network Details:** **Network Name** of **Wi-Fi**
2. **If** *Network Details* **is** `Hellowir` (your hotspot; add **Otherwise If** for home Wi-Fi etc.)
   - **Text:** `http://ideapad-clip.local:8765` → **Set Variable** `URL`
3. **Otherwise**
   - **Text:** `http://ideapad.tail1234.ts.net:8765` → **Set Variable** `URL`
4. **End If**

Then build each request URL as *URL* + `/clip` (or `/history.txt`, …).
The phone can't see whether the PC's network is Private. If the local route fails on your hotspot,
the PC's ClipSync banner tells you why.

## Troubleshooting
| Symptom | Fix |
|---|---|
| "Could not connect to the server" | Phone and PC on the same Wi-Fi? Run `scripts\install.ps1` on the PC. Try the IP URL instead of `.local`. |
| Tailscale URL doesn't connect | Is the Tailscale VPN on in the iPhone's Tailscale app, and connected on the PC? Is there internet? Did you re-run `scripts\install.ps1`? |
| `403 … only accepts connections through Tailscale` | **Tailscale only** is on in Settings. Use the Tailscale URL, or switch the setting off. |
| Works on home Wi-Fi but not on college/office Wi-Fi | That network isolates devices. Turn on the iPhone's **Personal Hotspot** and join it from the laptop. Re-open **Show pairing QR** for the new IP. |
| `401` | Token typo. Copy it again from the setup page. |
| `423` | Sync is paused in the tray menu. |
