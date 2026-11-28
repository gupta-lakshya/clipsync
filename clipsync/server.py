"""HTTP API the iPhone Shortcuts talk to."""
import html
import io
import re
import secrets
from html.parser import HTMLParser

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, Response
from PIL import Image
from striprtf.striprtf import rtf_to_text

from . import clipboard, tailscale
from .history import age

try:  # iPhone photos are often HEIC
    from pillow_heif import register_heif_opener

    register_heif_opener()
except Exception:
    pass


def _clip_response(clip) -> Response:
    if clip is None:
        return Response(status_code=204)
    kind, data = clip
    if kind == "image":
        return Response(data, media_type="image/png")
    return PlainTextResponse(data)


class _HTMLText(HTMLParser):
    BLOCKS = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6"}

    def __init__(self):
        super().__init__()
        self.parts, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        elif tag in self.BLOCKS and self.parts:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def _html_to_text(markup: str) -> str:
    parser = _HTMLText()
    parser.feed(markup)
    return re.sub(r"\n{3,}", "\n\n", "".join(parser.parts)).strip()


def _classify(raw: bytes, ctype: str):
    """Return (kind, data, rtf) for an upload, regardless of headers.

    iOS sends copied rich text (Notes, Mail…) as RTF and Safari copies as HTML: convert those to
    plain text, keeping the original RTF so Word and friends still paste it formatted.
    """
    if not ctype.startswith("text/"):
        try:
            img = Image.open(io.BytesIO(raw))
            img.load()
            return ("image", clipboard.to_png(img), None)
        except Exception:
            pass
    text = raw.decode("utf-8", errors="replace")
    head = text.lstrip()[:200].lower()
    if head.startswith("{\\rtf") or "rtf" in ctype:
        return ("text", rtf_to_text(text).strip("\r\n"), raw)
    if "html" in ctype or head.startswith(("<!doctype html", "<html", "<meta")):
        return ("text", _html_to_text(text), None)
    return ("text", text, None)


MAX_UPLOAD_BYTES = 30 * 1024 * 1024


async def _read_upload(request: Request):
    ctype = request.headers.get("content-type", "")
    if int(request.headers.get("content-length") or 0) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Too large (30 MB max)")
    if ctype.startswith(("multipart/form-data", "application/x-www-form-urlencoded")):
        form = await request.form()
        for value in form.values():
            if hasattr(value, "read"):
                return _classify(await value.read(), value.content_type or "")
            return _classify(str(value).encode("utf-8"), "")
        return None
    raw = bytearray()
    async for chunk in request.stream():  # enforce the limit even without Content-Length
        raw += chunk
        if len(raw) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "Too large (30 MB max)")
    return _classify(bytes(raw), ctype) if raw else None


def create_app(cfg: dict, history, state, notify, tailscale_url=lambda: None) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    def network_gate(request: Request):
        # "Tailscale only": refuse anything that didn't arrive through the tailnet (localhost is fine).
        if not cfg.get("tailscale_only"):
            return
        host = request.client.host if request.client else ""
        if host in ("127.0.0.1", "::1", "localhost") or tailscale.is_tailnet_address(host):
            return
        raise HTTPException(403, "ClipSync only accepts connections through Tailscale")

    def auth(x_token: str | None = Header(None), token: str | None = Query(None)):
        given = (x_token or token or "").encode()
        if not secrets.compare_digest(given, cfg["token"].encode()):
            raise HTTPException(401, "Invalid token")

    def active():
        if state.paused:
            raise HTTPException(423, "ClipSync is paused on the PC")

    guarded = [Depends(network_gate), Depends(auth), Depends(active)]

    @app.get("/ping")
    def ping():
        return {"app": "clipsync", "ok": True}

    @app.get("/clip", dependencies=guarded)
    def get_clip():
        clip = clipboard.get_clip()
        state.phone_activity("Got the PC clipboard" if clip else "Got the PC clipboard (empty)")
        return _clip_response(clip)

    @app.post("/clip", dependencies=guarded)
    async def post_clip(request: Request):
        upload = await _read_upload(request)
        if upload is None or (upload[0] == "text" and not upload[1].strip()):
            raise HTTPException(400, "Empty clipboard")
        kind, data, rtf = upload
        clipboard.set_clip(kind, data, rtf=rtf)
        item = history.add(kind, data, source="iphone")
        state.phone_activity("Sent an image" if kind == "image" else "Sent text")
        notify("📱 From iPhone", item["preview"])
        return {"ok": True, "type": kind, "id": item["id"]}

    @app.get("/history", dependencies=guarded)
    def get_history():
        return [
            {k: i[k] for k in ("id", "type", "source", "preview")} | {"age": age(i["ts"])}
            for i in history.list()
        ]

    @app.get("/history.txt", dependencies=guarded)
    def get_history_text():
        # One line per item, "#<id> · <age> · <preview>", for Shortcuts' Choose from List.
        icon = {"pc": "💻", "iphone": "📱"}
        lines = [
            f"#{i['id']} · {icon.get(i['source'], '')} {age(i['ts'])} · {i['preview']}"
            for i in history.list()
        ]
        return PlainTextResponse("\n".join(lines) or "History is empty")

    @app.get("/history/{item_id}", dependencies=guarded)
    def get_history_item(item_id: int):
        clip = history.get(item_id)
        if clip is None:
            raise HTTPException(404, "Not in history")
        state.phone_activity("Copied from history")
        return _clip_response(clip)

    @app.get("/setup", response_class=HTMLResponse, dependencies=[Depends(network_gate)])
    def setup(code: str = ""):
        # The pairing QR carries a one-time code, never the token itself.
        if not state.redeem_pairing_code(code):
            raise HTTPException(403, "Pairing code expired. Open the Pair tab on the PC again.")
        state.phone_activity("Opened the pairing page")
        ts_url = tailscale_url()
        ts_card = (
            '<div class="card ts"><label>🔒 Tailscale URL (works on any network)</label>'
            f'<input id="s" readonly value="{html.escape(ts_url)}">'
            "<button onclick=\"cp('s',this)\">Copy</button>"
            '<p class="hint">Use this in your Shortcuts if Tailscale is on the iPhone too.</p></div>'
        ) if ts_url else ""
        return SETUP_PAGE.format(
            host_url=html.escape(state.host_url),
            ip_url=html.escape(state.ip_url),
            token=html.escape(cfg["token"]),
            tailscale=ts_card,
        )

    return app


SETUP_PAGE = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ClipSync setup</title>
<style>
body{{font:17px -apple-system,system-ui,sans-serif;margin:0;padding:24px 16px;background:#f2f2f7;color:#111}}
@media (prefers-color-scheme:dark){{body{{background:#000;color:#eee}}.card{{background:#1c1c1e!important}}}}
h1{{font-size:26px;margin:0 0 4px}} p{{color:#888;margin:0 0 20px}}
.card{{background:#fff;border-radius:14px;padding:14px 16px;margin-bottom:14px}}
label{{font-size:13px;color:#888;text-transform:uppercase;letter-spacing:.04em}}
input{{width:100%;box-sizing:border-box;font:16px ui-monospace,monospace;border:0;background:transparent;color:inherit;padding:6px 0}}
button{{font:600 16px system-ui;border:0;border-radius:10px;padding:10px 14px;background:#0a84ff;color:#fff}}
.hint{{margin:10px 0 0;font-size:15px}}
</style></head><body>
<h1>✅ ClipSync is reachable</h1><p>Copy these values into your Shortcuts.</p>
{tailscale}
<div class="card"><label>Server URL</label><input id="u" readonly value="{host_url}">
<button onclick="cp('u',this)">Copy URL</button></div>
<div class="card"><label>Fallback URL (if .local fails)</label><input id="i" readonly value="{ip_url}">
<button onclick="cp('i',this)">Copy</button></div>
<div class="card"><label>Token</label><input id="t" readonly value="{token}">
<button onclick="cp('t',this)">Copy token</button></div>
<script>
function cp(id,b){{var e=document.getElementById(id);e.focus();e.setSelectionRange(0,999);
document.execCommand('copy');b.textContent='Copied ✓';setTimeout(function(){{b.textContent='Copy'}},1500)}}
</script></body></html>"""
