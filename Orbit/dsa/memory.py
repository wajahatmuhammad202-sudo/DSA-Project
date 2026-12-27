"""Lookups, recency, and admission control. No third-party dependencies."""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Generic, TypeVar

K = TypeVar("K")
V = TypeVar("V")


class HashMap(Generic[K, V]):
    """Separate chaining. Grow before average chain length exceeds 0.75."""

    def __init__(self) -> None:
        self.buckets: list[list[tuple[K, V]]] = [[] for _ in range(8)]
        self.size = 0

    def __setitem__(self, key: K, value: V) -> None:
        chain = self.buckets[hash(key) % len(self.buckets)]
        for i, (existing, _) in enumerate(chain):
            if key == existing:
                chain[i] = key, value
                return
        chain.append((key, value))
        self.size += 1
        if self.size * 4 > len(self.buckets) * 3:
            old = self.buckets
            self.buckets = [[] for _ in range(len(old) * 2)]
            self.size = 0
            for bucket in old:
                for k, v in bucket:
                    self[k] = v

    def __getitem__(self, key: K) -> V:
        for existing, value in self.buckets[hash(key) % len(self.buckets)]:
            if existing == key:
                return value
        raise KeyError(key)

    def values(self) -> Iterator[V]:
        for bucket in self.buckets:
            for _, value in bucket:
                yield value


@dataclass(slots=True)
class Node(Generic[K, V]):
    key: K
    value: V
    prev: Node[K, V] | None = None
    next: Node[K, V] | None = None


class LRUCache(Generic[K, V]):
    """The head is most recent. A dict locates each list node in one lookup."""

    def __init__(self, capacity: int):
        if capacity < 1:
            raise ValueError("Capacity must be positive")
        self.capacity = capacity
        self.nodes: dict[K, Node[K, V]] = {}
        self.head: Node[K, V] | None = None
        self.tail: Node[K, V] | None = None
        self.hits = self.misses = self.evictions = 0

    def _unlink(self, node: Node[K, V]) -> None:
        if node.prev:
            node.prev.next = node.next
        else:
            self.head = node.next
        if node.next:
            node.next.prev = node.prev
        else:
            self.tail = node.prev
        node.next = node.prev = None

    def _promote(self, node: Node[K, V]) -> None:
        if node is self.head:
            return
        if node.prev or node.next:
            self._unlink(node)
        node.next = self.head
        if self.head:
            self.head.prev = node
        else:
            self.tail = node
        self.head = node

    def get(self, key: K) -> V | None:
        node = self.nodes.get(key)
        if node is None:
            self.misses += 1
            return None
        self.hits += 1
        self._promote(node)
        return node.value

    def put(self, key: K, value: V) -> None:
        if key in self.nodes:
            node = self.nodes[key]
            node.value = value
        else:
            node = self.nodes[key] = Node(key, value)
        self._promote(node)
        if len(self.nodes) > self.capacity:
            assert self.tail
            self.discard(self.tail.key)
            self.evictions += 1

    def discard(self, key: K) -> None:
        node = self.nodes.pop(key, None)
        if node:
            self._unlink(node)

    def keys(self) -> Iterator[K]:
        current = self.head
        while current:
            yield current.key
            current = current.next


class SlidingWindow:
    """Each accepted timestamp is pushed once and removed once."""

    def __init__(self, limit: int, seconds: float):
        if limit <= 0 or seconds <= 0:
            raise ValueError("Window and limit must be positive")
        self.limit = limit
        self.seconds = seconds
        self.queues: dict[str, deque[float]] = {}

    def _expire(self, key: str, now: float) -> deque[float]:
        q = self.queues.get(key, deque())
        while q and q[0] <= now - self.seconds:
            q.popleft()
        if not q:
            self.queues.pop(key, None)
        return q

    def allow(self, key: str, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        q = self._expire(key, now)
        if len(q) >= self.limit:
            return False
        q.append(now)
        self.queues[key] = q
        return True

    def count(self, key: str) -> int:
        return len(self._expire(key, time.monotonic()))

    def sweep(self) -> None:
        now = time.monotonic()
        for key in list(self.queues):
            self._expire(key, now)
