"""Read/write the Windows clipboard (text + images)."""
import io
import time
from pathlib import Path

import win32clipboard as wcb
from PIL import Image, ImageGrab

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".heic", ".tif", ".tiff"}
MAX_FILE_IMAGE_BYTES = 25 * 1024 * 1024

_PNG_FORMAT = wcb.RegisterClipboardFormat("PNG")  # keeps alpha for apps that read it
_RTF_FORMAT = wcb.RegisterClipboardFormat("Rich Text Format")

# Markers password managers (Bitwarden, 1Password, KeePass…) add to secrets they copy.
_EXCLUDE_FORMATS = [wcb.RegisterClipboardFormat(n) for n in (
    "ExcludeClipboardContentFromMonitorProcessing", "Clipboard Viewer Ignore")]
_OPT_IN_FORMATS = [wcb.RegisterClipboardFormat(n) for n in (
    "CanIncludeInClipboardHistory", "CanUploadToCloudClipboard")]

# Sequence number right after our own write, so the watcher can ignore it.
last_written_seq = -1


def sequence() -> int:
    return wcb.GetClipboardSequenceNumber()


def _open(retries: int = 40) -> None:
    # Another app can hold the clipboard for a moment; retry briefly.
    for _ in range(retries):
        try:
            wcb.OpenClipboard()
            return
        except Exception:
            time.sleep(0.025)
    raise RuntimeError("Clipboard is busy")


def to_png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGBA" if "A" in img.getbands() else "RGB")
    img.save(buf, "PNG")
    return buf.getvalue()


def _is_sensitive() -> bool:
    """True if the copying app asked clipboard tools to ignore this content (clipboard must be open)."""
    if any(wcb.IsClipboardFormatAvailable(f) for f in _EXCLUDE_FORMATS):
        return True
    for fmt in _OPT_IN_FORMATS:
        if wcb.IsClipboardFormatAvailable(fmt):
            try:
                if bytes(wcb.GetClipboardData(fmt))[:4] == b"\0\0\0\0":  # DWORD 0 = "don't"
                    return True
            except Exception:
                return True
    return False


def get_clip():
    """Return ("text", str), ("image", png_bytes) or None. Secrets from password managers are never returned."""
    _open()
    try:
        if _is_sensitive():
            return None
        if wcb.IsClipboardFormatAvailable(wcb.CF_UNICODETEXT):
            text = wcb.GetClipboardData(wcb.CF_UNICODETEXT)
            if text and text.strip():
                return ("text", text)
    finally:
        wcb.CloseClipboard()

    grabbed = ImageGrab.grabclipboard()
    if isinstance(grabbed, Image.Image):
        return ("image", to_png(grabbed))
    if isinstance(grabbed, list):  # files copied in Explorer: send the first image
        for name in grabbed:
            p = Path(name)
            if p.suffix.lower() in IMAGE_EXTS and p.is_file() and p.stat().st_size <= MAX_FILE_IMAGE_BYTES:
                try:
                    with Image.open(p) as img:
                        return ("image", to_png(img))
                except Exception:
                    continue
    return None


def _finish_write() -> None:
    global last_written_seq
    wcb.CloseClipboard()
    last_written_seq = sequence()


def set_text(text: str, rtf: bytes | None = None) -> None:
    _open()
    try:
        wcb.EmptyClipboard()
        wcb.SetClipboardData(wcb.CF_UNICODETEXT, text)
        if rtf:  # formatted paste in Word/Outlook; plain-text apps use CF_UNICODETEXT
            wcb.SetClipboardData(_RTF_FORMAT, rtf)
    finally:
        _finish_write()


def set_image(png_bytes: bytes) -> None:
    img = Image.open(io.BytesIO(png_bytes))
    bmp = io.BytesIO()
    img.convert("RGB").save(bmp, "BMP")
    dib = bmp.getvalue()[14:]  # strip BITMAPFILEHEADER -> CF_DIB
    _open()
    try:
        wcb.EmptyClipboard()
        wcb.SetClipboardData(wcb.CF_DIB, dib)
        wcb.SetClipboardData(_PNG_FORMAT, png_bytes)
    finally:
        _finish_write()


def set_clip(kind: str, data, rtf: bytes | None = None) -> None:
    if kind == "image":
        set_image(data)
    else:
        set_text(data, rtf)
