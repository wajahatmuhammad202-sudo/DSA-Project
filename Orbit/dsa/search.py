"""Prefix completion and ranked retrieval."""

from __future__ import annotations

import heapq
import math
import re
from collections import Counter


class Trie:
    def __init__(self) -> None:
        self.children: dict[str, Trie] = {}
        self.word: str | None = None

    def insert(self, word: str) -> None:
        node = self
        for char in word.casefold():
            if char not in node.children:
                node.children[char] = Trie()
            node = node.children[char]
        node.word = word

    def complete(self, prefix: str, limit: int = 12) -> list[str]:
        node = self
        for char in prefix.casefold():
            if char not in node.children:
                return []
            node = node.children[char]
        result = []
        stack = [node]
        while stack and len(result) < limit:
            current = stack.pop()
            if current.word is not None:
                result.append(current.word)
            stack.extend(reversed(current.children.values()))
        return result


def tokens(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", text.casefold())


class InvertedIndex:
    """Term frequency × smoothed inverse document frequency, ties by newest ID."""

    def __init__(self) -> None:
        self.postings: dict[str, dict[int, int]] = {}
        self.terms: dict[int, set[str]] = {}

    def add(self, key: int, text: str) -> None:
        self.remove(key)
        counts = Counter(tokens(text))
        self.terms[key] = set(counts)
        for term, freq in counts.items():
            self.postings.setdefault(term, {})[key] = freq

    def remove(self, key: int) -> None:
        for term in self.terms.pop(key, ()):
            del self.postings[term][key]
            if not self.postings[term]:
                del self.postings[term]

    def search(self, query: str, k: int = 5) -> list[int]:
        if k <= 0:
            return []
        scores: dict[int, float] = {}
        for term in dict.fromkeys(tokens(query)):
            hits = self.postings.get(term, {})
            weight = 1 + math.log((len(self.terms) + 1) / (len(hits) + 1))
            for key, freq in hits.items():
                scores[key] = scores.get(key, 0.0) + (1 + math.log(freq)) * weight
        best: list[tuple[float, int]] = []
        for key, score in scores.items():
            heapq.heappush(best, (score, key))
            if len(best) > k:
                heapq.heappop(best)
        return [key for _, key in sorted(best, reverse=True)]
