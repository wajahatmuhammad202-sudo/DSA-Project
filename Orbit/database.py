"""Single-worker SQLite storage. All ownership checks live next to the queries."""

from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from dsa.memory import LRUCache
from dsa.schedule import PriorityQueue, Stack, topological_sort
from dsa.search import InvertedIndex

Row = dict[str, Any]
TTL = 30 * 24 * 3600
PRIORITIES = ("high", "medium", "low")
SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS users (
 id INTEGER PRIMARY KEY, username TEXT UNIQUE COLLATE NOCASE, password_hash TEXT);
CREATE TABLE IF NOT EXISTS sessions (
 token_hash TEXT PRIMARY KEY, owner INTEGER REFERENCES users(id), expires INTEGER);
CREATE TABLE IF NOT EXISTS chats (
 id INTEGER PRIMARY KEY AUTOINCREMENT, owner INTEGER REFERENCES users(id), title TEXT, updated INTEGER);
CREATE INDEX IF NOT EXISTS chats_user ON chats(owner, updated DESC);
CREATE TABLE IF NOT EXISTS messages (
 id INTEGER PRIMARY KEY, chat INTEGER REFERENCES chats(id) ON DELETE CASCADE,
 role TEXT, text TEXT, tools TEXT, frames TEXT, created INTEGER);
CREATE INDEX IF NOT EXISTS messages_chat ON messages(chat, id);
CREATE TABLE IF NOT EXISTS tasks (
 id INTEGER PRIMARY KEY AUTOINCREMENT, owner INTEGER REFERENCES users(id), title TEXT,
 priority INTEGER CHECK(priority BETWEEN 0 AND 2), done INTEGER DEFAULT 0, deps TEXT);
CREATE INDEX IF NOT EXISTS tasks_user ON tasks(owner);
CREATE TABLE IF NOT EXISTS actions (
 id INTEGER PRIMARY KEY AUTOINCREMENT, owner INTEGER REFERENCES users(id), task INTEGER,
 previous TEXT, label TEXT);
CREATE INDEX IF NOT EXISTS actions_user ON actions(owner, id);
CREATE TABLE IF NOT EXISTS notes (
 id INTEGER PRIMARY KEY AUTOINCREMENT, owner INTEGER REFERENCES users(id), body TEXT, updated INTEGER);
CREATE INDEX IF NOT EXISTS notes_user ON notes(owner);
"""


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def clean(text: str, limit: int) -> str:
    if not isinstance(text, str) or not text.strip() or len(text) > limit or "\x00" in text:
        raise ValueError(f"Enter between 1 and {limit} characters.")
    return text.strip()


class Store:
    def __init__(self, path: str, capacity: int = 64):
        self.path = Path(path)
        self.path.parent.mkdir(exist_ok=True, parents=True)
        with self.connect() as db:
            db.executescript(SCHEMA)
        self.recent: LRUCache[tuple[int, int], list[Row]] = LRUCache(capacity)
        self.indexes: LRUCache[int, InvertedIndex] = LRUCache(24)
        self.stacks: LRUCache[int, Stack[Row]] = LRUCache(64)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=4)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def identify(self, token: str) -> Row | None:
        if not token:
            return None
        with self.connect() as db:
            row = db.execute(
                """SELECT u.id,username FROM users u JOIN sessions s ON s.owner=u.id
                WHERE s.token_hash=? AND s.expires>?""",
                (digest(token), time.time()),
            ).fetchone()
            return dict(row) if row else None

    def credentials(self, name: str) -> Row | None:
        with self.connect() as db:
            row = db.execute("SELECT * FROM users WHERE username=?", (name,)).fetchone()
            return dict(row) if row else None

    def authorize(
        self, old: str = "", account: int | None = None, signup: tuple[str, str] | None = None
    ) -> str:
        """Rotate session on login. Signing up upgrades the active guest in place."""
        token = secrets.token_urlsafe(32)
        guest = self.identify(old) if signup else None
        with self.connect() as db:
            if signup and guest and guest["username"] is None:
                account = guest["id"]
                if not db.execute(
                    "UPDATE users SET username=?,password_hash=? WHERE id=? AND username IS NULL",
                    (*signup, account),
                ).rowcount:
                    raise ValueError("This account has already been upgraded.")
                db.execute("DELETE FROM sessions WHERE owner=?", (account,))
            elif account is None:
                account = db.execute(
                    "INSERT INTO users(username,password_hash) VALUES(?,?)",
                    signup or (None, None),
                ).lastrowid
            db.execute(
                "DELETE FROM sessions WHERE token_hash=? OR expires<=?",
                (digest(old), time.time()),
            )
            db.execute(
                "INSERT INTO sessions VALUES(?,?,?)",
                (digest(token), account, int(time.time()) + TTL),
            )
        return token

    def logout(self, token: str) -> None:
        with self.connect() as db:
            db.execute("DELETE FROM sessions WHERE token_hash=?", (digest(token),))

    def chats(self, uid: int) -> list[Row]:
        with self.connect() as db:
            return [
                dict(x)
                for x in db.execute(
                    "SELECT id,title,updated FROM chats WHERE owner=? ORDER BY updated DESC,id DESC",
                    (uid,),
                )
            ]

    def messages(self, uid: int, chat: int, recent: bool = False) -> list[Row]:
        if recent:
            cached = self.recent.get((uid, chat))
            if cached is not None:
                return cached
        with self.connect() as db:
            if not db.execute(
                "SELECT 1 FROM chats WHERE id=? AND owner=?", (chat, uid)
            ).fetchone():
                raise ValueError("Chat not found.")
            rows = [
                dict(x)
                for x in db.execute(
                    "SELECT role,text,tools,frames,created FROM messages WHERE chat=? ORDER BY id DESC LIMIT ?",
                    (chat, 20 if recent else -1),
                )
            ][::-1]
        for row in rows:
            row["tools"] = json.loads(row["tools"])
            row["frames"] = json.loads(row["frames"])
        self.recent.put((uid, chat), rows[-20:])
        return rows

    def save_turn(
        self,
        uid: int,
        chat: int | None,
        prompt: str,
        answer: str,
        tools: list[str],
        frames: list[str],
    ) -> int:
        now = int(time.time() * 1000)
        rows = [
            {"role": "user", "text": prompt, "tools": [], "frames": [], "created": now},
            {"role": "model", "text": answer, "tools": tools, "frames": frames, "created": now},
        ]
        previous = self.messages(uid, chat, True) if chat is not None else []
        with self.connect() as db:
            if chat is None:
                chat = db.execute(
                    "INSERT INTO chats(owner,title,updated) VALUES(?,?,?)",
                    (uid, " ".join(prompt.split())[:65], now),
                ).lastrowid
                assert chat is not None
            elif not db.execute(
                "UPDATE chats SET updated=? WHERE id=? AND owner=?", (now, chat, uid)
            ).rowcount:
                raise ValueError("Chat not found.")
            db.executemany(
                "INSERT INTO messages(chat,role,text,tools,frames,created) VALUES(?,?,?,?,?,?)",
                [
                    (
                        chat,
                        r["role"],
                        r["text"],
                        json.dumps(r["tools"]),
                        json.dumps(r["frames"]),
                        now,
                    )
                    for r in rows
                ],
            )
        self.recent.put((uid, chat), (previous + rows)[-20:])
        return chat

    def delete_chat(self, uid: int, key: int) -> None:
        with self.connect() as db:
            if not db.execute("DELETE FROM chats WHERE id=? AND owner=?", (key, uid)).rowcount:
                raise ValueError("Chat not found.")
        self.recent.discard((uid, key))

    def stack(self, uid: int) -> Stack[Row]:
        stack = self.stacks.get(uid)
        if stack is None:
            with self.connect() as db:
                rows = db.execute(
                    "SELECT * FROM actions WHERE owner=? ORDER BY id DESC LIMIT 100", (uid,)
                )
                stack = Stack([dict(r) for r in rows][::-1])
            self.stacks.put(uid, stack)
        return stack

    def tasks(self, uid: int) -> dict[int, Row]:
        with self.connect() as db:
            return {
                r["id"]: {**dict(r), "deps": json.loads(r["deps"]), "done": bool(r["done"])}
                for r in db.execute(
                    "SELECT id,title,priority,done,deps FROM tasks WHERE owner=? ORDER BY id",
                    (uid,),
                )
            }

    @staticmethod
    def plan(tasks: dict[int, Row]) -> list[int]:
        order = topological_sort({k: r["deps"] for k, r in tasks.items()})
        for k in order:
            if tasks[k]["done"] and any(not tasks[p]["done"] for p in tasks[k]["deps"]):
                raise ValueError("Finish prerequisite tasks first, or reopen their dependents.")
        return order

    def schedule(self, uid: int, trace: bool = False) -> Row:
        tasks = self.tasks(uid)
        order = self.plan(tasks)
        heap = PriorityQueue()
        waiting, finished = [], []
        for k in order:
            t = tasks[k]
            t["blocked"] = [p for p in t["deps"] if not tasks[p]["done"]]
            if t["done"]:
                finished.append(k)
            elif t["blocked"]:
                waiting.append(k)
            else:
                heap.push(t["priority"], k)
        layout = [k for _, k in heap.heap]
        ready = []
        steps = []
        while heap:
            if trace and len(steps) < 15:
                steps.append([k for _, k in heap.heap[:7]])
            ready.append(heap.pop())
        return {
            "tasks": [tasks[k] for k in ready + waiting + finished],
            "heap": layout,
            "steps": steps,
            "order": order,
        }

    def change_task(
        self,
        uid: int,
        key: int | None = None,
        *,
        title: str | None = None,
        priority: int | None = None,
        done: bool | None = None,
        deps: list[int] | None = None,
        delete: bool = False,
    ) -> str:
        tasks = self.tasks(uid)
        old = tasks.get(key) if key is not None else None
        if key is not None and not old:
            raise ValueError("Task not found.")
        stack = self.stack(uid)
        with self.connect() as db:
            if delete and old and key is not None:
                if any(key in r["deps"] for r in tasks.values()):
                    raise ValueError("Remove links from dependent tasks first.")
                db.execute("DELETE FROM tasks WHERE id=? AND owner=?", (key, uid))
                label = f"Deleted #{key} · {old['title']}"
            else:
                task = dict(old or {"done": False, "deps": [], "priority": 1, "title": ""})
                task["title"] = clean(task["title"] if title is None else title, 180)
                if priority is not None:
                    if type(priority) is not int or priority not in range(3):
                        raise ValueError("Choose high, medium or low priority.")
                    task["priority"] = priority
                if deps is not None:
                    if not isinstance(deps, list) or not all(type(i) is int for i in deps):
                        raise ValueError("Invalid prerequisites.")
                    task["deps"] = list(dict.fromkeys(deps))
                if done is not None:
                    task["done"] = done
                if old == task:
                    return "No change needed."
                args = (
                    task["title"],
                    task["priority"],
                    task["done"],
                    json.dumps(task["deps"]),
                    uid,
                )
                if key is None:
                    key = db.execute(
                        "INSERT INTO tasks(title,priority,done,deps,owner) VALUES(?,?,?,?,?)",
                        args,
                    ).lastrowid
                    assert key is not None
                    verb = "Added"
                else:
                    db.execute(
                        "UPDATE tasks SET title=?,priority=?,done=?,deps=? WHERE owner=? AND id=?",
                        (*args, key),
                    )
                    verb = (
                        ("Completed" if done else "Reopened") if done is not None else "Updated"
                    )
                tasks[key] = task
                self.plan(tasks)  # Any invalid edge rolls back the whole transaction.
                label = (
                    f"{verb} #{key} · {task['title']} ({PRIORITIES[task['priority']]} priority)"
                )
            prev = json.dumps(old) if old else None
            action_id = db.execute(
                "INSERT INTO actions(owner,task,previous,label) VALUES(?,?,?,?)",
                (uid, key, prev, label),
            ).lastrowid
            if len(stack.items) >= 100:
                db.execute(
                    "DELETE FROM actions WHERE owner=? AND id<=?", (uid, stack.items[0]["id"])
                )
                stack.items.pop(0)
        stack.push({"id": action_id, "task": key, "previous": prev, "label": label})
        return label

    def undo(self, uid: int, confirm: int | None = None) -> str:
        stack = self.stack(uid)
        action = stack.peek()
        if not action:
            raise ValueError("There are no task changes to undo.")
        if confirm is not None and action["id"] != confirm:
            raise ValueError("Tasks have changed. Please try again.")
        key = action["task"]
        if not action["previous"] and confirm is None:
            raise Confirm(action["id"], f"Undoing this addition will delete task #{key}.")
        with self.connect() as db:
            if not db.execute(
                "DELETE FROM actions WHERE owner=? AND id=?", (uid, action["id"])
            ).rowcount:
                raise ValueError("This action has already been undone.")
            if not action["previous"]:
                db.execute("DELETE FROM tasks WHERE owner=? AND id=?", (uid, key))
            else:
                r = json.loads(action["previous"])
                db.execute(
                    """INSERT INTO tasks(id,owner,title,priority,done,deps) VALUES(?,?,?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET title=excluded.title, priority=excluded.priority,
                done=excluded.done, deps=excluded.deps WHERE tasks.owner=excluded.owner""",
                    (key, uid, r["title"], r["priority"], r["done"], json.dumps(r["deps"])),
                )
        stack.pop()
        return "Undid the last change. " + (
            f"Restored task #{key}." if action["previous"] else f"Removed task #{key}."
        )

    def index(self, uid: int) -> InvertedIndex:
        index = self.indexes.get(uid)
        if index is None:
            index = InvertedIndex()
            for r in self.notes(uid):
                index.add(r["id"], r["body"])
            self.indexes.put(uid, index)
        return index

    def notes(self, uid: int, query: str = "", k: int = 5) -> list[Row]:
        with self.connect() as db:
            if not query.strip():
                return [
                    dict(r)
                    for r in db.execute(
                        "SELECT id,body,updated FROM notes WHERE owner=? ORDER BY updated DESC,id DESC",
                        (uid,),
                    )
                ]
            keys = self.index(uid).search(query, k)
            return [
                dict(
                    db.execute(
                        "SELECT id,body,updated FROM notes WHERE id=? AND owner=?", (key, uid)
                    ).fetchone()
                )
                for key in keys
            ]

    def save_note(self, uid: int, body: str, key: int | None = None) -> str:
        body = clean(body, 4000)
        now = int(time.time() * 1000)
        index = self.index(uid)
        with self.connect() as db:
            if key is None:
                key = db.execute(
                    "INSERT INTO notes(owner,body,updated) VALUES(?,?,?)", (uid, body, now)
                ).lastrowid
                assert key is not None
            elif not db.execute(
                "UPDATE notes SET body=?,updated=? WHERE owner=? AND id=?",
                (body, now, uid, key),
            ).rowcount:
                raise ValueError("Note not found.")
        index.add(key, body)
        return f"Saved note #{key}. You can find it in Notes."

    def delete_note(self, uid: int, key: int) -> None:
        with self.connect() as db:
            if not db.execute("DELETE FROM notes WHERE id=? AND owner=?", (key, uid)).rowcount:
                raise ValueError("Note not found.")
        self.index(uid).remove(key)


class Confirm(Exception):
    def __init__(self, action: int, message: str):
        super().__init__(message)
        self.action = action
