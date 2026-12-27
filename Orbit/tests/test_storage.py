import pytest

from database import Confirm, Store


@pytest.fixture
def db(tmp_path):
    d = Store(str(tmp_path / "demo.sqlite"), 1)
    d.authorize()
    d.authorize()
    return d


def test_user_isolation(db):
    db.change_task(1, title="A")
    db.save_note(1, "apple")
    chat = db.save_turn(1, None, "hello", "welcome", [], [])
    assert db.notes(2, "apple") == db.chats(2) == db.schedule(2)["tasks"] == []
    for attempt in [
        lambda: db.messages(2, chat, True),
        lambda: db.delete_chat(2, chat),
        lambda: db.change_task(2, 1, delete=True),
        lambda: db.save_note(2, "overwrite", 1),
        lambda: db.delete_note(2, 1),
        lambda: db.change_task(2, title="x", deps=[1]),
    ]:
        with pytest.raises(ValueError):
            attempt()
    assert db.notes(1)[0]["body"] == "apple"


def test_lru_reload_and_history(db):
    chat = None
    for i in range(13):
        chat = db.save_turn(1, chat, str(i), "ok", ["time"], [])
    db.save_turn(2, None, "different", "ok", [], [])
    assert db.recent.evictions == 1
    assert db.messages(1, chat, True)[0]["text"] == "3"
    assert len(db.messages(1, chat)) == 26
    db.delete_chat(1, chat)
    with pytest.raises(ValueError):
        db.messages(1, chat, True)


def test_task_flow(db):
    db.change_task(1, title="Read", priority=2)
    db.change_task(1, title="Quiz", priority=0, deps=[1])
    db.change_task(1, title="Review", priority=1)
    assert [x["id"] for x in db.schedule(1)["tasks"]] == [3, 1, 2]
    for kwargs in [
        {"key": 1, "deps": [2]},
        {"key": 2, "done": True},
        {"key": 1, "delete": True},
    ]:
        with pytest.raises(ValueError):
            db.change_task(1, **kwargs)
    assert db.tasks(1)[1]["deps"] == []
    db.change_task(1, 1, done=True)
    assert db.schedule(1)["heap"][0] == 2
    db.undo(1)
    assert not db.tasks(1)[1]["done"]
    db.change_task(1, 2, delete=True)
    db.undo(1)
    assert db.tasks(1)[2]["deps"] == [1]


def test_recovery_and_confirmation(db):
    db.change_task(1, title="Read")
    db.save_note(1, "apple")
    db.save_note(1, "pear", 1)
    db.save_turn(1, None, "hello", "answer", ["time"], [])
    db = Store(str(db.path))
    assert db.notes(1, "pear") and not db.notes(1, "apple")
    assert db.messages(1, 1, True)[1]["tools"] == ["time"]
    with pytest.raises(Confirm) as exc:
        db.undo(1)
    db.change_task(1, 1, priority=0)
    with pytest.raises(ValueError):
        db.undo(1, exc.value.action)
    db.undo(1)
    db.undo(1, exc.value.action)
    assert not db.tasks(1)
    db.delete_note(1, 1)
    assert not db.notes(1, "pear")


def test_upgrade_and_rotation(db):
    old = db.authorize()
    new = db.authorize(old, signup=("GuestOne", "hash"))
    assert not db.identify(old) and db.identify(new)["id"] == 3
    db.logout(new)
    assert not db.identify(new)


def test_heap_trace_does_not_change_real_tasks(db):
    for n in [1, 0, 2, 1]:
        db.change_task(1, title="sample", priority=n)
    plan = db.schedule(1, trace=True)
    assert [s[0] for s in plan["steps"]] == [2, 1, 4, 3]
    assert len(db.tasks(1)) == 4 and db.schedule(1)["heap"] == plan["steps"][0]
