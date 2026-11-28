# Known issues: network / IP changes

Found while reviewing how the agent behaves when the laptop's IP changes (PC restart, hotspot
restart, switching networks). Deferred until the POC is complete.

The HTTP server itself is not affected: it binds `0.0.0.0`, so it keeps answering on any new IP.
The token, history and firewall rule don't depend on the IP. Everything below concerns the
`ideapad-clip.local` name and reachability.

> **Tailscale sidesteps all five.** Shortcuts that use the Tailscale URL don't rely on mDNS, the
> laptop's LAN IP, or the Wi-Fi being Private: the tailnet name and `100.x` address never change, and
> the `ClipSync (Tailscale)` firewall rule works on any network type. Hotspots also turn Public again
> after every restart (Windows sees a "new" network: Hellowir 280 → 281), which makes #5 frequent
> on the local URL. The issues still apply to the local `.local` URL, e.g. offline on a hotspot.

| # | Issue | Likelihood | Symptom on the iPhone |
|---|---|---|---|
| 1 | Agent starts before Wi-Fi connects | High (after reboot) | `.local` URL never works until ClipSync is restarted |
| 2 | mDNS re-announce aborts on network switch | Medium | Same as #1, after a hotspot restart |
| 3 | iPhone caches the old `.local` address | Medium | Shortcut stays "green" up to ~2 min, then fails |
| 4 | Wrong network adapter chosen | Low (VPN / Ethernet + Wi-Fi) | Announces an IP the phone can't reach |
| 5 | New networks default to Public | Every new network | Phone can't connect (firewall) |

## 1. Agent starts before Wi-Fi connects
**Cause:** ClipSync autostarts at login, which often happens a few seconds before Wi-Fi connects.
`config.lan_ip()` returns `127.0.0.1` and `Advertiser(...)` creation may fail. In `app.main()`,
`advertiser` is then `None`, and `watch_network()` only *updates* an existing advertiser, so mDNS
is never started.
**Fix:** in `watch_network()`, create the advertiser when it is missing and the IP is real (retry
every few seconds).

## 2. mDNS re-announce aborts on network switch
**Cause:** `Advertiser.update()` calls `unregister_service()` on the old `Zeroconf` first. If the old
network is gone, that can raise, so the new `Zeroconf` is never created.
**Fix:** wrap the unregister/close in `try/except` and always recreate and re-register.

## 3. iPhone caches the old `.local` address
**Cause:** python-zeroconf's default host record TTL is 120 s. The "goodbye" packet for the old
IP can't reach the phone once the old network is gone.
**Fix:** pass a short `host_ttl` (~10 s) to `ServiceInfo`. The fallback IP URL from the pairing
page always works in the meantime.

## 4. Wrong network adapter chosen
**Cause:** `config.lan_ip()` uses the default-route interface. With a VPN or Ethernet + Wi-Fi,
that may not be the network the phone is on.
**Fix:** advertise all real private IPv4 addresses (skip `169.254.*`, `127.*`, and virtual adapters
like `vEthernet (WSL…)`/Hyper-V) as multiple A records.

## 5. New networks default to Public
**Cause:** Windows stores Private/Public per network, and new networks start Public. The firewall
rule only covers Private.
**Fix:** detect the current profile (`Get-NetConnectionProfile`) and show a tray warning
"Network is Public: phone can't connect" with a link to `ms-settings:network-wifi`.

## Smaller improvements
- Check for IP changes every 3 s instead of 10 s (`watch_network`).
- Show the current IP in the tray menu, and log network changes to `%APPDATA%\ClipSync\clipsync.log`.

## Workarounds until fixed
- **If `.local` stops working:** tray → Quit, then start ClipSync again (or log out and back in).
- **If a Shortcut hangs:** temporarily switch its URL to the fallback IP URL from **Show pairing QR**.
- **If the laptop is on a new network:** set it to Private (Settings → Network & internet → Wi-Fi).
