from __future__ import annotations

import contextlib
import json
import os
import re
import tempfile
from typing import Any

Record = dict[str, Any]

SUMMARY_KEYS = (
    "id",
    "started",
    "duration_s",
    "outcome",
    "captured",
    "carts",
    "targets",
    "target_species",
    "players",
    "total_damage",
    "partial",
    "span",
)
TRASH_KEEP = 20
NOTE_MAX = 60
_ID = re.compile(r"^[A-Za-z0-9_.\-]+$")


class Store:
    def __init__(self, data_dir: str) -> None:
        self.root = data_dir
        self.dir = os.path.join(data_dir, "quests")
        self.trash = os.path.join(data_dir, "trash")
        self.meta_path = os.path.join(data_dir, "quest-meta.json")
        self._sum: dict[str, tuple[tuple[int, int], Record | None]] = {}

    def save(self, record: Record, replace: bool = False) -> str:
        os.makedirs(self.dir, exist_ok=True)
        base = rec_id = record["id"]
        n = 1
        while not replace and os.path.exists(os.path.join(self.dir, rec_id + ".json")):
            n += 1
            rec_id = f"{base}-{n}"
        record["id"] = rec_id
        fd, tmp = tempfile.mkstemp(dir=self.dir, prefix=".tmp-", suffix=".json")
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(record, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, os.path.join(self.dir, rec_id + ".json"))
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
        return rec_id

    def load(self, quest_id: str | None) -> Record | None:
        if quest_id is None or not _ID.match(quest_id):
            return None
        try:
            with open(os.path.join(self.dir, quest_id + ".json")) as f:
                d = json.load(f)
        except (OSError, ValueError, RecursionError):
            return None
        return d if isinstance(d, dict) and isinstance(d.get("id"), str) else None

    def list(self, limit: int = 20) -> list[Record]:
        meta = self._meta()
        try:
            names = sorted(
                (n for n in os.listdir(self.dir) if n.endswith(".json") and not n.startswith(".")), reverse=True
            )
        except OSError:
            return []
        out: list[Record] = []
        for n in names:
            try:
                st = os.stat(os.path.join(self.dir, n))
                sig = (st.st_mtime_ns, st.st_size)
            except OSError:
                continue
            c = self._sum.get(n)
            if c is not None and c[0] == sig:
                summ = c[1]
            else:
                d = self.load(n[:-5])
                summ = None if d is None else {k: d[k] for k in SUMMARY_KEYS if k in d}
                self._sum[n] = (sig, summ)
            if summ is None:
                continue
            row = dict(summ)
            m = meta.get(row["id"])
            row["pinned"] = bool(m and m.get("pinned"))
            row["note"] = (m or {}).get("note") or ""
            out.append(row)
            if limit and len(out) >= limit:
                break
        return out

    def _meta(self) -> dict[str, Record]:
        try:
            with open(self.meta_path) as f:
                d = json.load(f)
        except (OSError, ValueError, RecursionError):
            return {}
        if not isinstance(d, dict):
            return {}
        return {k: v for k, v in d.items() if isinstance(k, str) and isinstance(v, dict)}

    def _write_meta(self, meta: dict[str, Record]) -> None:
        os.makedirs(self.root, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.root, prefix=".tmp-", suffix=".json")
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(meta, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.meta_path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise

    def _exists(self, quest_id: str | None) -> bool:
        return (
            quest_id is not None
            and bool(_ID.match(quest_id))
            and os.path.isfile(os.path.join(self.dir, quest_id + ".json"))
        )

    def _set_meta(self, quest_id: str, **kw: Any) -> bool:
        if not self._exists(quest_id):
            return False
        meta = self._meta()
        m = dict(meta.get(quest_id) or {})
        m.update(kw)
        if m.get("pinned") or m.get("note"):
            meta[quest_id] = {k: v for k, v in m.items() if v}
        else:
            meta.pop(quest_id, None)
        self._write_meta(meta)
        return True

    def pin(self, quest_id: str, pinned: bool = True) -> bool:
        return self._set_meta(quest_id, pinned=bool(pinned))

    def set_note(self, quest_id: str, note: object) -> bool:
        note = " ".join(str(note or "").split())[:NOTE_MAX]
        return self._set_meta(quest_id, note=note)

    def is_pinned(self, quest_id: str) -> bool:
        return bool((self._meta().get(quest_id) or {}).get("pinned"))

    def delete(self, quest_id: str) -> bool:
        if not self._exists(quest_id):
            return False
        os.makedirs(self.trash, exist_ok=True)
        dst = os.path.join(self.trash, quest_id + ".json")
        n = 1
        while os.path.exists(dst):
            n += 1
            dst = os.path.join(self.trash, f"{quest_id}.{n}.json")
        os.replace(os.path.join(self.dir, quest_id + ".json"), dst)
        os.utime(dst)
        self._sum.pop(quest_id + ".json", None)
        meta = self._meta()
        if meta.pop(quest_id, None) is not None:
            self._write_meta(meta)
        self._trim_trash()
        return True

    def _trim_trash(self) -> None:
        try:
            files = [os.path.join(self.trash, n) for n in os.listdir(self.trash) if n.endswith(".json")]
            files.sort(key=lambda p: (os.stat(p).st_mtime_ns, p))
        except OSError:
            return
        for p in files[: max(0, len(files) - TRASH_KEEP)]:
            with contextlib.suppress(OSError):
                os.unlink(p)

    def delete_all(self, keep_pinned: bool = True) -> int:
        pinned = {k for k, v in self._meta().items() if v.get("pinned")} if keep_pinned else set()
        n = 0
        for row in self.list(0):
            if row["id"] not in pinned and self.delete(row["id"]):
                n += 1
        return n

    def prune(self, max_quests: int | None) -> int:
        if not max_quests or max_quests <= 0:
            return 0
        if self.count() <= max_quests:
            return 0
        rows = [r for r in self.list(0) if not r["pinned"]]
        n = 0
        for r in rows[max_quests:]:
            if self.delete(r["id"]):
                n += 1
        return n

    def count(self) -> int:
        try:
            side = os.path.basename(self.meta_path)
            return sum(1 for n in os.listdir(self.dir) if n.endswith(".json") and not n.startswith(".") and n != side)
        except OSError:
            return 0
