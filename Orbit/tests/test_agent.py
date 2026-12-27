import asyncio
from types import SimpleNamespace

import pytest
from google.genai import types

from agent import Turn, context
from assistant import Registry, calculate, local_plan
from database import Store


@pytest.mark.parametrize(
    "expr",
    [
        "__import__('os')",
        "abs(0)",
        "2^10000",
        "1/0",
        "float('nan')",
        "True+1",
        "(4).__class__",
        "[]",
        "1e500",
        "1j",
        "2**2**80",
        "2+",
    ],
)
def test_reject(expr):
    with pytest.raises(ValueError):
        calculate(expr)


def test_arithmetic():
    assert calculate("-(8 + 2) × 5 / 2").endswith("= -25")
    assert calculate("2^3^2").endswith("= 512")


@pytest.fixture
def setup(tmp_path):
    db = Store(str(tmp_path / "db"))
    db.authorize()
    events = []

    async def emit(event):
        events.append(event)

    return Turn(Registry(db, 1), emit), events, db


def test_local_demo(setup):
    turn, events, db = setup
    asyncio.run(turn.run("add a high priority task to study trees, then show my tasks", [], ""))
    assert turn.tools == ["add_task", "list_tasks"]
    assert db.tasks(1)[1]["priority"] == 0 and "study trees" in turn.text
    assert "".join(e.get("text", "") for e in events) == turn.text
    assert (
        local_plan("/note hello, then show my tasks")[0][0][1]["body"]
        == "hello, then show my tasks"
    )
    assert "O(" in local_plan("Explain binary search")[1]


class Quota(Exception):
    code = 429


class Fake:
    def __init__(self, *parts):
        self.aio = SimpleNamespace(models=self)
        self.parts = iter(parts)
        self.requests = []

    async def generate_content_stream(self, **kw):
        self.requests.append(kw["contents"][:])
        parts = next(self.parts)
        if isinstance(parts, Exception):
            raise parts

        async def stream():
            for part in parts:
                if isinstance(part, Exception):
                    raise part
                yield types.GenerateContentResponse(
                    candidates=[
                        types.Candidate(content=types.Content(role="model", parts=[part]))
                    ]
                )

        return stream()


call = types.Part(
    function_call=types.FunctionCall(name="current_time", args={}, id="abc"),
    thought_signature=b"\xff\x00abc",
)


def test_gemini_history_signature_retry(setup, monkeypatch):
    turn, _events, db = setup
    delays = []

    async def wait(t):
        delays.append(t)

    monkeypatch.setattr(asyncio, "sleep", wait)
    api = Fake(
        Quota(),
        Quota(),
        [types.Part(thought=True, text="private"), call],
        [types.Part(text="Hello"), types.Part(text=" world")],
    )
    asyncio.run(turn.run("time?", [], "mock", api))
    assert delays == [0.5, 1.0] and turn.text == "Hello world"
    assert api.requests[-1][-2].parts[-1] == call
    assert api.requests[-1][-1].parts[0].function_response.id == "abc"
    db.save_turn(1, None, "time?", turn.text, turn.tools, turn.frames)
    history = Store(str(db.path)).messages(1, 1, True)
    restored = context(history, "next")
    assert restored[1].parts[-1] == call
    assert len(context(history * 20, "next")) <= 20


def test_bounded_rounds(setup):
    turn, _, _ = setup
    api = Fake(*([[call]] * 6))
    asyncio.run(turn.run("time?", [], "mock", api))
    assert len(api.requests) == 5 and "limit" in turn.text


def test_no_replay_after_output(setup):
    turn, _, _ = setup
    api = Fake([types.Part(text="first"), Quota()])
    asyncio.run(turn.run("hello", [], "mock", api))
    assert len(api.requests) == 1 and "quota" in turn.text


def test_context_bound_after_each_tool_round(setup):
    turn, _, db = setup
    chat = None
    for i in range(10):
        chat = db.save_turn(1, chat, str(i), "a", [], [])
    api = Fake([call], [call], [types.Part(text="finished")])
    asyncio.run(turn.run("time?", db.messages(1, chat, True), "mock", api))
    assert turn.text == "finished"
    assert all(len(request) <= 20 and request[0].parts[0].text for request in api.requests)
    assert api.requests[-1][-1].parts[0].function_response.id == "abc"


def test_local_lesson_aliases():
    assert "Merge sort" in local_plan("Explain sorting")[1]
    assert "min-heap" in local_plan("explain a priority queue")[1]
