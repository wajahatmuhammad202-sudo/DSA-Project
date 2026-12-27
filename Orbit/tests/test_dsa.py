import random

import pytest

from dsa.memory import HashMap, LRUCache, SlidingWindow
from dsa.schedule import PriorityQueue, Stack, topological_sort
from dsa.search import InvertedIndex, Trie


def test_collisions_and_resize():
    class SameBucket(int):
        def __hash__(self):
            return 1

    table = HashMap()
    for i in range(80):
        table[SameBucket(i)] = i
    table[SameBucket(0)] = 98
    assert table.size == 80
    assert table[SameBucket(0)] == 98 and table[SameBucket(76)] == 76
    with pytest.raises(KeyError):
        _ = table[SameBucket(99)]


def test_lru_movement():
    cache = LRUCache(3)
    for k in "abcd":
        cache.put(k, k)
    assert cache.get("a") is None and cache.get("c") == "c"
    assert list(cache.keys()) == list("cdb")
    cache.put("b", "new")
    cache.discard("c")
    assert list(cache.keys()) == ["b", "d"]
    assert cache.tail.prev is cache.head and cache.head.next is cache.tail
    assert cache.get("b") == "new"


def test_lru_capacity():
    with pytest.raises(ValueError):
        LRUCache(0)
    c = LRUCache(1)
    c.put(1, 0)
    c.put(2, 2)
    assert c.get(1) is None and c.head is c.tail
    c.discard(2)
    assert c.head is c.tail is None


def test_window_at_boundary():
    q = SlidingWindow(2, 10)
    assert q.allow("a", 0) and q.allow("a", 1)
    assert not q.allow("a", 9.99)
    assert q.allow("b", 9.99) and q.allow("a", 10)
    assert not q.allow("a", 10)
    q.sweep()
    assert not q.queues
    with pytest.raises(ValueError):
        SlidingWindow(0, 0)


def test_trie_duplicates_unicode_limit():
    t = Trie()
    for w in ("/task", "/tasks", "/time", "/task", "/école"):
        t.insert(w)
    assert t.complete("/TA") == ["/task", "/tasks"]
    assert len(t.complete("", 2)) == 2
    assert t.complete("/É") == ["/école"]
    assert t.complete("zz") == t.complete("", 0) == []


def test_heap_random_and_ties():
    q = PriorityQueue()
    rng = random.Random(152)
    pairs = [(rng.randrange(3), i) for i in range(250)]
    rng.shuffle(pairs)
    for p, k in pairs:
        q.push(p, k)
    assert [q.pop() for _ in pairs] == [k for p, k in sorted(pairs)]
    with pytest.raises(IndexError):
        q.pop()


def test_stack():
    s = Stack()
    assert s.peek() is None
    s.push(1)
    s.push(2)
    assert s.pop() == 2 and s.peek() == s.pop() == 1
    with pytest.raises(IndexError):
        s.pop()


@pytest.mark.parametrize("graph", [{1: [1]}, {1: [2], 2: [3], 3: [1]}, {1: [7]}])
def test_invalid_graph(graph):
    with pytest.raises(ValueError):
        topological_sort(graph)


def test_dag():
    assert topological_sort({}) == []
    out = topological_sort({3: [1, 2], 4: [], 2: [1], 1: []})
    assert out.index(1) < out.index(2) < out.index(3) and 4 in out


def test_index_replacement_deletion():
    idx = InvertedIndex()
    for i, s in enumerate(["red blue", "blue blue", "red", "red"]):
        idx.add(i, s)
    assert idx.search("Blue, blue", 1) == [1]
    assert idx.search("RED") == [3, 2, 0]
    idx.add(1, "pink")
    idx.remove(0)
    assert idx.search("blue") == idx.search("pink", 0) == []
    assert idx.search("pink") == [1]
