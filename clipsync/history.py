"""Persistent clipboard history shared by the PC and the iPhone."""
import hashlib
import io
import json
import threading
import time
from pathlib import Path

from PIL import Image


def _preview(kind: str, data) -> str:
    if kind == "text":
        flat = " ".join(data.split())
        return flat if len(flat) <= 80 else flat[:79] + "…"
    try:
        with Image.open(io.BytesIO(data)) as img:
            return f"🖼 Image {img.width}×{img.height}"
    except Exception:
        return "🖼 Image"


def age(ts: float) -> str:
    s = int(time.time() - ts)
    if s < 60:
        return "now"
    if s < 3600:
        return f"{s // 60}m"
    if s < 86400:
        return f"{s // 3600}h"
    return f"{s // 86400}d"


class History:
    def __init__(self, directory: Path, max_items: int = 25, ttl_hours: float = 24):
        self.dir = directory
        self.dir.mkdir(parents=True, exist_ok=True)
        self.index_path = self.dir / "index.json"
        self.max_items = max_items
        self.ttl = ttl_hours * 3600
        self.lock = threading.Lock()
        self.listeners = []  # called with no args after every change
        self.items = []
        if self.index_path.exists():
            try:
                self.items = json.loads(self.index_path.read_text(encoding="utf-8"))
            except Exception:
                self.items = []
        self.items = [i for i in self.items if (self.dir / i["file"]).exists()]
        self.next_id = max((i["id"] for i in self.items), default=0) + 1

    # -- internals (call with lock held) --
    def _save(self) -> None:
        self.index_path.write_text(json.dumps(self.items, ensure_ascii=False), encoding="utf-8")

    def _drop(self, item) -> None:
        self.items.remove(item)
        (self.dir / item["file"]).unlink(missing_ok=True)

    def _prune(self) -> None:
        # Pinned items are exempt from both the age and the count limit.
        if self.ttl:
            cutoff = time.time() - self.ttl
            for item in [i for i in self.items if i["ts"] < cutoff and not i.get("pinned")]:
                self._drop(item)
        unpinned = [i for i in self.items if not i.get("pinned")]
        for item in unpinned[self.max_items:]:
            self._drop(item)

    def _changed(self) -> None:
        for fn in self.listeners:
            try:
                fn()
            except Exception:
                pass

    # -- public API --
    def add(self, kind: str, data, source: str) -> dict:
        raw = data.encode("utf-8") if kind == "text" else data
        digest = hashlib.sha1(raw).hexdigest()
        with self.lock:
            dup = next((i for i in self.items if i["hash"] == digest), None)
            if dup:  # same content again: bump it to the top
                self.items.remove(dup)
                dup.update(ts=time.time(), source=source)
                self.items.insert(0, dup)
                item = dup
            else:
                item_id = self.next_id
                self.next_id += 1
                fname = f"{item_id}.{'txt' if kind == 'text' else 'png'}"
                (self.dir / fname).write_bytes(raw)
                item = {
                    "id": item_id,
                    "type": kind,
                    "ts": time.time(),
                    "source": source,
                    "hash": digest,
                    "preview": _preview(kind, data),
                    "file": fname,
                }
                self.items.insert(0, item)
            self._prune()
            self._save()
        self._changed()
        return item

    def list(self) -> list:
        with self.lock:
            self._prune()
            return [dict(i) for i in self.items]

    def get(self, item_id: int):
        with self.lock:
            item = next((i for i in self.items if i["id"] == item_id), None)
            if not item:
                return None
            raw = (self.dir / item["file"]).read_bytes()
        return (item["type"], raw.decode("utf-8") if item["type"] == "text" else raw)

    def clear(self, keep_pinned: bool = True) -> None:
        with self.lock:
            for item in [i for i in self.items if not (keep_pinned and i.get("pinned"))]:
                self._drop(item)
            self._save()
        self._changed()

    def delete(self, item_id: int) -> bool:
        with self.lock:
            item = next((i for i in self.items if i["id"] == item_id), None)
            if item:
                self._drop(item)
                self._save()
        if item:
            self._changed()
        return item is not None

    def set_pinned(self, item_id: int, pinned: bool) -> bool:
        with self.lock:
            item = next((i for i in self.items if i["id"] == item_id), None)
            if item:
                item["pinned"] = pinned
                self._prune()
                self._save()
        if item:
            self._changed()
        return item is not None

    def set_limits(self, max_items: int, ttl_hours: float) -> None:
        with self.lock:
            self.max_items, self.ttl = max_items, ttl_hours * 3600
            self._prune()
            self._save()
        self._changed()
