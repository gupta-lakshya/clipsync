"""HTTP API the iPhone Shortcuts talk to."""
import html
import io
import secrets

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, Response
from PIL import Image

from . import clipboard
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


def _classify(raw: bytes, ctype: str):
    """Decide whether an upload is an image or text, regardless of headers."""
    if not ctype.startswith("text/"):
        try:
            img = Image.open(io.BytesIO(raw))
            img.load()
            return ("image", clipboard.to_png(img))
        except Exception:
            pass
    return ("text", raw.decode("utf-8", errors="replace"))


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
            return ("text", str(value))
        return None
    raw = bytearray()
    async for chunk in request.stream():  # enforce the limit even without Content-Length
        raw += chunk
        if len(raw) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "Too large (30 MB max)")
    return _classify(bytes(raw), ctype) if raw else None


def create_app(cfg: dict, history, state, notify) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    def auth(x_token: str | None = Header(None), token: str | None = Query(None)):
        given = (x_token or token or "").encode()
        if not secrets.compare_digest(given, cfg["token"].encode()):
            raise HTTPException(401, "Invalid token")

    def active():
        if state.paused:
            raise HTTPException(423, "ClipSync is paused on the PC")

    guarded = [Depends(auth), Depends(active)]

    @app.get("/ping")
    def ping():
        return {"app": "clipsync", "ok": True}

    @app.get("/clip", dependencies=guarded)
    def get_clip():
        return _clip_response(clipboard.get_clip())

    @app.post("/clip", dependencies=guarded)
    async def post_clip(request: Request):
        clip = await _read_upload(request)
        if clip is None or (clip[0] == "text" and not clip[1].strip()):
            raise HTTPException(400, "Empty clipboard")
        clipboard.set_clip(*clip)
        item = history.add(*clip, source="iphone")
        notify("📱 From iPhone", item["preview"])
        return {"ok": True, "type": clip[0], "id": item["id"]}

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
        return _clip_response(clip)

    @app.get("/setup", response_class=HTMLResponse)
    def setup(code: str = ""):
        # The pairing QR carries a one-time code, never the token itself.
        if not state.redeem_pairing_code(code):
            raise HTTPException(403, "Pairing code expired. Open “Show pairing QR” on the PC again.")
        return SETUP_PAGE.format(
            host_url=html.escape(state.host_url),
            ip_url=html.escape(state.ip_url),
            token=html.escape(cfg["token"]),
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
</style></head><body>
<h1>✅ ClipSync is reachable</h1><p>Copy these values into your Shortcuts.</p>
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
