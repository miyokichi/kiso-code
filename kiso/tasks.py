"""Agent task lists with dependency validation and atomic updates."""

from __future__ import annotations

import json

from .util import KisoError, dumps

STATES = ("pending", "in_progress", "completed")


class Tasks:
    def __init__(self, store, sid):
        self.store, self.sid = store, sid

    def all(self):
        return [
            json.loads(x["data"])
            for x in self.store.rows("SELECT data FROM tasks WHERE sid=? ORDER BY number", self.sid)
        ]

    def get(self, task_id):
        for obj in self.all():
            if obj["id"] == str(task_id):
                return obj
        raise KisoError(f"Task #{task_id} not found")

    def _put(self, db, obj):
        db.execute(
            "INSERT OR REPLACE INTO tasks VALUES(?,?,?)", (self.sid, int(obj["id"]), dumps(obj))
        )

    @staticmethod
    def _new(number, data):
        return {
            "id": str(number),
            "subject": data["subject"],
            "description": data.get("description", ""),
            "activeForm": data.get("activeForm", ""),
            "status": data.get("status", "pending"),
            "metadata": data.get("metadata", {}),
            "owner": data.get("owner", ""),
            "blocks": [],
            "blockedBy": [],
        }

    def create(self, **data):
        with self.store.write() as db:
            number = db.execute(
                "SELECT COALESCE(max(number),0)+1 FROM tasks WHERE sid=?", (self.sid,)
            ).fetchone()[0]
            obj = self._new(number, data)
            self._put(db, obj)
        return obj

    def update(self, task_id, **data):
        with self.store.write() as db:
            items = {t["id"]: t for t in self.all()}
            key = str(task_id)
            if key not in items:
                raise KisoError(f"Task #{key} not found")
            t = items[key]
            if data.get("status") == "deleted":
                del items[key]
                db.execute("DELETE FROM tasks WHERE sid=? AND number=?", (self.sid, key))
                for obj in items.values():
                    for field in ("blockedBy", "blocks"):
                        if key in obj[field]:
                            obj[field].remove(key)
                            self._put(db, obj)
                return {"id": key, "status": "deleted"}
            for k in ("subject", "description", "activeForm", "owner", "status"):
                if k in data:
                    t[k] = data[k]
            if t["status"] not in STATES:
                raise KisoError(f"Invalid task status: {t['status']}")
            for k, v in data.get("metadata", {}).items():
                if v is None:
                    t["metadata"].pop(k, None)
                else:
                    t["metadata"][k] = v
            for option, forward, back in (
                ("addBlocks", "blocks", "blockedBy"),
                ("addBlockedBy", "blockedBy", "blocks"),
            ):
                for value in data.get(option, []):
                    other = str(value)
                    if other not in items:
                        raise KisoError(f"Task #{other} not found")
                    if other not in t[forward]:
                        t[forward].append(other)
                        items[other][back].append(key)
            queue, seen = [*t["blockedBy"]], set()
            while queue:
                node = queue.pop()
                if node == key:
                    raise KisoError("Task dependencies would contain a cycle")
                if node not in seen:
                    queue.extend(items[node]["blockedBy"])
                    seen.add(node)
            if t["status"] != "pending" and any(
                items[x]["status"] != "completed" for x in t["blockedBy"]
            ):
                raise KisoError("Finish the blocking tasks first")
            for obj in items.values():
                self._put(db, obj)
            return t

    def todos(self, data):
        with self.store.write() as db:
            db.execute("DELETE FROM tasks WHERE sid=?", (self.sid,))
            for n, item in enumerate(data, 1):
                if item["status"] not in STATES:
                    raise KisoError("Invalid to-do status")
                self._put(db, self._new(n, {**item, "subject": item["content"]}))
            return self.all()
