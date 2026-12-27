"""Orbit • FastAPI entry point. Run a single worker for coherent in-process caches."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import sqlite3
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from google import genai
from google.genai import types
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from agent import Emit, Turn
from assistant import COMMANDS, TRIE, Registry
from database import TTL, Confirm, Row, Store
from dsa.memory import SlidingWindow

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")
COOKIE = "orbit_session"
hasher = PasswordHasher(time_cost=3, memory_cost=32768, parallelism=2)
DUMMY = hasher.hash(os.urandom(24))
logger = logging.getLogger("orbit")


class JsonLog(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return json.dumps(
            {
                "timestamp": record.created,
                "level": record.levelname,
                "event": record.getMessage(),
                "detail": getattr(record, "detail", None),
            }
        )


if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonLog())
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False


class Inputs(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Login(Inputs):
    username: str = Field(pattern=r"^[A-Za-z0-9_-]{3,32}$")
    password: str = Field(min_length=10, max_length=128)


class Task(Inputs):
    title: str | None = Field(None, max_length=180)
    priority: int | None = Field(None, ge=0, le=2)
    done: bool | None = None
    deps: list[int] | None = Field(None, max_length=250)


class Note(Inputs):
    body: str = Field(min_length=1, max_length=4000)


class Message(Inputs):
    text: str = Field(min_length=1, max_length=4000)
    chat: int | None = Field(None, gt=0, lt=2**63)
    timezone: str = Field("UTC", max_length=80)
    mode: Literal["local", "gemini"] = "local"


def create_app(
    path: str | None = None,
    api_key: str | None = None,
    allowed: str | None = None,
    limit: int = 20,
) -> FastAPI:
    db = Store(path or os.getenv("DB_PATH", "data/orbit.sqlite3"))
    key = os.getenv("GEMINI_API_KEY", "") if api_key is None else api_key
    model = os.getenv("MODEL", "gemini-2.5-flash")
    origins = {
        x.strip().rstrip("/")
        for x in (allowed if allowed is not None else os.getenv("APP_ORIGINS", "")).split(",")
        if x.strip()
    }
    preview = os.getenv("CODEX_PREVIEW_HOST")
    if preview and allowed is None:
        origins.add("https://" + preview)
    https_only = os.getenv("SECURE_COOKIES", "").lower() in {"true", "1", "yes"}
    limiter = SlidingWindow(limit, 60)
    attempts = SlidingWindow(12, 60)
    guests = SlidingWindow(50, 60)
    busy: set[int] = set()
    client = (
        genai.Client(
            api_key=key,
            http_options=types.HttpOptions(
                timeout=25000, retry_options=types.HttpRetryOptions(attempts=1)
            ),
        )
        if key
        else None
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        async def maintain() -> None:
            while True:
                await asyncio.sleep(120)
                for counter in (limiter, attempts, guests):
                    counter.sweep()

        task = asyncio.create_task(maintain())
        try:
            yield
        finally:
            task.cancel()
            if client:
                await client.aio.aclose()
                client.close()

    app = FastAPI(
        title="Orbit", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None
    )
    app.state.db = db
    app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")

    def trusted(conn: Request | WebSocket) -> bool:
        origin = conn.headers.get("origin", "")
        if not origin or origin == "null":
            return False
        if origin in origins:
            return True
        try:
            obj = urlsplit(origin)
            return (
                obj.hostname in {"localhost", "127.0.0.1", "::1"}
                and obj.netloc == conn.headers.get("host")
                and origin == f"{obj.scheme}://{obj.netloc}"
                and obj.scheme in ("http", "https")
                and not https_only
            )
        except ValueError:
            return False

    def token(conn: Request | WebSocket) -> str:
        return conn.cookies.get(COOKIE, "")

    def issue(request: Request, value: str) -> JSONResponse:
        response = JSONResponse({"ok": True})
        secure = (
            https_only
            or request.headers.get("origin", "").startswith("https://")
            or request.url.scheme == "https"
        )
        response.set_cookie(
            COOKIE, value, httponly=True, secure=secure, samesite="lax", max_age=TTL, path="/"
        )
        return response

    def owner(r: Request) -> int:
        user = db.identify(token(r))
        if not user:
            raise HTTPException(401, "Please sign in again.")
        return user["id"]

    @app.middleware("http")
    async def headers(request: Request, call_next):
        if request.method not in {"GET", "HEAD"} and not trusted(request):
            return JSONResponse({"detail": "Origin not allowed."}, 403)
        size = request.headers.get("content-length", "0")
        if not size.isdecimal() or len(size) > 7 or int(size) > 32768:
            return JSONResponse({"detail": "Request too large."}, 413)
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path.startswith("/api"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(ValueError)
    async def invalid(_: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, 400)

    @app.exception_handler(Confirm)
    async def needs_confirmation(_: Request, exc: Confirm) -> JSONResponse:
        return JSONResponse({"detail": str(exc), "action": exc.action}, 409)

    @app.get("/")
    async def home() -> FileResponse:
        return FileResponse(ROOT / "static" / "index.html")

    @app.get("/health")
    async def health() -> Row:
        with db.connect() as conn:
            conn.execute("SELECT 1 FROM users LIMIT 1")
        return {"status": "ok", "gemini": bool(client)}

    @app.post("/api/session")
    async def session(r: Request) -> JSONResponse:
        if db.identify(token(r)):
            return JSONResponse({"ok": True})
        if not guests.allow(r.client.host if r.client else "unknown"):
            raise HTTPException(429, "Please wait a minute before starting another session.")
        return issue(r, db.authorize())

    @app.post("/api/auth/{mode}")
    async def auth(r: Request, mode: Literal["login", "signup"], body: Login) -> JSONResponse:
        if not attempts.allow(r.client.host if r.client else "unknown"):
            raise HTTPException(429, "Too many attempts. Please wait one minute.")
        if mode == "signup":
            hashed = await asyncio.to_thread(hasher.hash, body.password)
            try:
                return issue(r, db.authorize(token(r), signup=(body.username, hashed)))
            except sqlite3.IntegrityError as exc:
                raise HTTPException(409, "That username is already registered.") from exc
        user = db.credentials(body.username)
        try:
            await asyncio.to_thread(
                hasher.verify, user["password_hash"] if user else DUMMY, body.password
            )
        except VerificationError as exc:
            raise HTTPException(401, "Incorrect username or password.") from exc
        if not user:
            raise HTTPException(401, "Incorrect username or password.")
        return issue(r, db.authorize(token(r), user["id"]))

    @app.post("/api/logout")
    async def logout(r: Request) -> JSONResponse:
        db.logout(token(r))
        response = JSONResponse({"ok": True})
        response.delete_cookie(COOKIE)
        return response

    @app.get("/api/state")
    async def state(r: Request) -> Row:
        uid = owner(r)
        stack = db.stack(uid)
        return {
            "user": db.identify(token(r)),
            "chats": db.chats(uid),
            "gemini": bool(client),
            "model": model if client else None,
            "notes": db.notes(uid),
            **db.schedule(uid),
            "undo": stack.peek()["label"] if stack.peek() else None,
        }

    @app.get("/api/lab")
    async def lab(r: Request) -> Row:
        uid = owner(r)
        index = db.index(uid)
        table = Registry(db, uid).table
        return {
            "steps": db.schedule(uid, trace=True)["steps"],
            "cache": [chat for who, chat in db.recent.keys() if who == uid],  # noqa: SIM118 - custom cache
            "capacity": db.recent.capacity,
            "used": limiter.count(str(uid)),
            "limit": limiter.limit,
            "undo": [act["label"] for act in reversed(db.stack(uid).items[-6:])],
            "depth": len(db.stack(uid).items),
            "terms": len(index.postings),
            "postings": {w: list(ids)[:8] for w, ids in list(index.postings.items())[:15]},
            "buckets": [[key for key, _ in b] for b in table.buckets],
        }

    @app.get("/api/commands")
    async def commands(r: Request, q: str = Query("/", max_length=50)) -> list[Row]:
        owner(r)
        return [
            {"cmd": c, "label": COMMANDS[c][0], "example": COMMANDS[c][1]}
            for c in TRIE.complete(q)
        ]

    @app.get("/api/chats/{ident}")
    async def history(r: Request, ident: int) -> list[Row]:
        return [
            {k: v for k, v in item.items() if k != "frames"}
            for item in db.messages(owner(r), ident)
        ]

    @app.post("/api/tasks")
    async def add(r: Request, body: Task) -> Row:
        return {"message": db.change_task(owner(r), **body.model_dump(exclude_none=True))}

    @app.patch("/api/tasks/{ident}")
    async def update(r: Request, ident: int, body: Task) -> Row:
        return {
            "message": db.change_task(owner(r), ident, **body.model_dump(exclude_none=True))
        }

    @app.post("/api/undo")
    async def undo(r: Request, confirm: int | None = None) -> Row:
        return {"message": db.undo(owner(r), confirm)}

    @app.post("/api/notes")
    async def save(r: Request, body: Note) -> Row:
        return {"message": db.save_note(owner(r), body.body)}

    @app.patch("/api/notes/{ident}")
    async def edit(r: Request, ident: int, body: Note) -> Row:
        return {"message": db.save_note(owner(r), body.body, ident)}

    @app.get("/api/notes")
    async def search(
        r: Request, q: str = Query("", max_length=200), k: int = Query(5, ge=1, le=50)
    ) -> list[Row]:
        return db.notes(owner(r), q, k)

    @app.delete("/api/{kind}/{ident}")
    async def delete(
        r: Request,
        kind: Literal["chats", "tasks", "notes"],
        ident: int,
        confirm: int | None = None,
    ) -> Row:
        uid = owner(r)
        if confirm != ident:
            raise HTTPException(409, "Confirm deletion of this item first.")
        if uid in busy:
            raise HTTPException(409, "Wait for your reply to finish.")
        if kind == "tasks":
            db.change_task(uid, ident, delete=True)
        elif kind == "notes":
            db.delete_note(uid, ident)
        else:
            db.delete_chat(uid, ident)
        return {"ok": True}

    async def respond(uid: int, body: Message, emit: Emit) -> None:
        if uid in busy:
            raise ValueError("Another reply is already in progress.")
        if not limiter.allow(str(uid)):
            raise ValueError(
                f"Limit of {limit} messages per minute reached. Please wait a moment."
            )
        text = body.text.strip()
        if not text or "\x00" in text or re.search("[\ud800-\udfff]", text):
            raise ValueError("Please send a valid message.")
        history = db.messages(uid, body.chat, True) if body.chat is not None else []
        busy.add(uid)
        started = time.monotonic()
        try:
            turn = Turn(Registry(db, uid, body.timezone), emit)
            await turn.run(text, history, model, client if body.mode == "gemini" else None)
            chat = db.save_turn(uid, body.chat, text, turn.text, turn.tools, turn.frames)
            logger.info(
                "turn_complete",
                extra={
                    "detail": {
                        "elapsed_ms": round((time.monotonic() - started) * 1000),
                        "tools": len(turn.tools),
                    }
                },
            )
            await emit({"type": "done", "chat": chat})
        finally:
            busy.discard(uid)

    @app.post("/api/message")
    async def fallback(r: Request, body: Message) -> list[Row]:
        """Same policy, one HTTP response for proxies that block socket upgrades."""
        events = []

        async def collect(event: Row) -> None:
            events.append(event)

        await respond(owner(r), body, collect)
        return events

    @app.websocket("/ws")
    async def socket(ws: WebSocket) -> None:
        user = db.identify(token(ws))
        if not trusted(ws) or not user:
            await ws.close(code=1008)
            return
        await ws.accept()
        connected = True

        async def emit(event: Row) -> None:
            nonlocal connected
            if connected:
                try:
                    await ws.send_json(event)
                except (WebSocketDisconnect, RuntimeError, OSError):
                    connected = False

        try:
            while connected:
                frame = await ws.receive()
                if frame["type"] == "websocket.disconnect":
                    break
                raw = frame.get("text")
                if raw is None or len(raw.encode()) > 32768:
                    await ws.close(code=1009)
                    break
                if db.identify(token(ws)) != user:
                    await ws.close(code=1008)
                    break
                try:
                    body = Message.model_validate_json(raw)
                    await respond(user["id"], body, emit)
                except ValidationError:
                    await emit(
                        {"type": "error", "text": "Send a text message of 1–4,000 characters."}
                    )
                except ValueError as exc:
                    await emit({"type": "error", "text": str(exc)})
                except sqlite3.Error as exc:
                    logger.error("database_error", extra={"detail": type(exc).__name__})
                    await emit(
                        {"type": "error", "text": "Could not access storage. Please refresh."}
                    )
        except WebSocketDisconnect:
            return

    return app


app = create_app()
