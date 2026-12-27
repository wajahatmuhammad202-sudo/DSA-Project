"""Stable priority scheduling and prerequisite validation."""

from collections import deque
from collections.abc import Mapping, Sequence
from typing import Generic, TypeVar

T = TypeVar("T")


class Stack(Generic[T]):
    def __init__(self, items: Sequence[T] = ()):
        self.items = list(items)

    def push(self, item: T) -> None:
        self.items.append(item)

    def pop(self) -> T:
        if not self.items:
            raise IndexError("Nothing to undo")
        return self.items.pop()

    def peek(self) -> T | None:
        return self.items[-1] if self.items else None


class PriorityQueue:
    """Binary min-heap of (priority, task id). Older tasks win ties."""

    def __init__(self) -> None:
        self.heap: list[tuple[int, int]] = []

    def __bool__(self) -> bool:
        return bool(self.heap)

    def push(self, priority: int, task: int) -> None:
        h = self.heap
        h.append((priority, task))
        i = len(h) - 1
        while i:
            parent = (i - 1) // 2
            if h[parent] <= h[i]:
                break
            h[parent], h[i] = h[i], h[parent]
            i = parent

    def pop(self) -> int:
        h = self.heap
        if not h:
            raise IndexError("No tasks ready")
        best = h[0]
        last = h.pop()
        if h:
            h[0] = last
            i = 0
            while (child := 2 * i + 1) < len(h):
                if child + 1 < len(h) and h[child + 1] < h[child]:
                    child += 1
                if h[i] <= h[child]:
                    break
                h[i], h[child] = h[child], h[i]
                i = child
        return best[1]


def topological_sort(dependencies: Mapping[int, Sequence[int]]) -> list[int]:
    """Kahn's algorithm. Input maps a task to all its prerequisites."""
    children: dict[int, list[int]] = {task: [] for task in dependencies}
    degree = {}
    for task, parents in dependencies.items():
        degree[task] = len(parents)
        for parent in parents:
            if parent not in children:
                raise ValueError("Prerequisite task not found")
            children[parent].append(task)
    ready = deque(t for t in degree if degree[t] == 0)
    result = []
    while ready:
        task = ready.popleft()
        result.append(task)
        for child in children[task]:
            degree[child] -= 1
            if degree[child] == 0:
                ready.append(child)
    if len(result) != len(degree):
        raise ValueError("That dependency would create a cycle.")
    return result
