"""Typed tools and a deterministic assistant for classrooms without API access."""

from __future__ import annotations

import ast
import math
import operator
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from database import PRIORITIES, Store
from dsa.memory import HashMap
from dsa.search import Trie

OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}


def calculate(expression: str) -> str:
    """Parse just numbers, unary signs and bounded binary arithmetic."""

    def visit(node: ast.AST) -> int | float:
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            v = node.value
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            v = visit(node.operand) * (-1 if isinstance(node.op, ast.USub) else 1)
        elif isinstance(node, ast.BinOp) and type(node.op) in OPS:
            a, b = visit(node.left), visit(node.right)
            if isinstance(node.op, ast.Pow) and (abs(b) > 100 or (a < 0 and b % 1)):
                raise ValueError("Use a real power with exponent between −100 and 100.")
            v = OPS[type(node.op)](a, b)
        else:
            raise ValueError("Only numbers, parentheses and arithmetic operators are allowed.")
        if abs(v) > 10**100 or not math.isfinite(v):
            raise ValueError("That value is too large.")
        return v

    if not 0 < len(expression) <= 220:
        raise ValueError("Enter a short arithmetic expression.")
    cleaned = (
        expression.strip()
        .replace("^", "**")
        .replace("×", "*")
        .replace("÷", "/")
        .replace("−", "-")
    )
    try:
        root = ast.parse(cleaned, mode="eval")
        if sum(1 for _ in ast.walk(root)) > 100:
            raise ValueError("Use fewer operations.")
        result = visit(root.body)
    except (ArithmeticError, SyntaxError, RecursionError) as err:
        raise ValueError("Check the expression and avoid division by zero.") from err
    return f"{expression.strip()} = {format(result, '.12g') if isinstance(result, float) else result}"


@dataclass
class Tool:
    name: str
    description: str
    params: dict[str, str]
    run: Callable[..., str]

    def schema(self) -> dict[str, Any]:
        schema: dict[str, Any] = {"name": self.name, "description": self.description}
        if self.params:
            fields = {k: {"type": v} for k, v in self.params.items()}
            if "priority" in fields:
                fields["priority"]["enum"] = list(PRIORITIES)
            schema["parameters"] = {
                "type": "OBJECT",
                "properties": fields,
                "required": list(fields),
            }
        return schema


class Registry:
    def __init__(self, store: Store, uid: int, tz: str = "UTC"):
        self.store = store
        self.uid = uid
        try:
            self.zone = ZoneInfo(tz)
        except (ZoneInfoNotFoundError, ValueError):
            self.zone = timezone.utc
        self.table: HashMap[str, Tool] = HashMap()
        for tool in (
            Tool(
                "calculator",
                "Calculate a numeric expression.",
                {"expression": "STRING"},
                calculate,
            ),
            Tool("current_time", "Get local date and time.", {}, self.current_time),
            Tool(
                "add_task",
                "Add a task. Default to medium priority.",
                {"title": "STRING", "priority": "STRING"},
                self.add_task,
            ),
            Tool(
                "list_tasks",
                "Show tasks in priority order, including IDs.",
                {},
                self.list_tasks,
            ),
            Tool(
                "complete_task",
                "Mark a task done by ID.",
                {"task_id": "INTEGER"},
                self.complete_task,
            ),
            Tool(
                "undo_task",
                "Undo the last task change, only on explicit request.",
                {},
                lambda: store.undo(uid),
            ),
            Tool(
                "save_note",
                "Save the user's exact note.",
                {"body": "STRING"},
                lambda body: store.save_note(uid, body),
            ),
            Tool(
                "search_notes",
                "Search notes for keywords. Empty query lists latest.",
                {"query": "STRING"},
                self.search_notes,
            ),
            Tool(
                "link_tasks",
                "Require prerequisite to finish before task_id.",
                {"task_id": "INTEGER", "prerequisite": "INTEGER"},
                self.link_tasks,
            ),
        ):
            self.table[tool.name] = tool

    def execute(self, name: str, args: dict[str, Any]) -> str:
        try:
            tool = self.table[name]
        except KeyError as exc:
            raise ValueError("Unknown tool.") from exc
        if args.keys() != tool.params.keys():
            raise ValueError("Missing or extra tool arguments.")
        for k, kind in tool.params.items():
            if kind == "INTEGER" and type(args[k]) is float and args[k].is_integer():
                args = {**args, k: int(args[k])}
            if (
                kind == "INTEGER" and (type(args[k]) is not int or not 0 < args[k] < 2**63)
            ) or (kind == "STRING" and (not isinstance(args[k], str) or len(args[k]) > 4000)):
                raise ValueError("Invalid tool argument.")
        return tool.run(**args)

    def current_time(self) -> str:
        return datetime.now(self.zone).strftime("%A, %B %d, %Y · %H:%M %Z")

    def add_task(self, title: str, priority: str) -> str:
        if priority not in PRIORITIES:
            raise ValueError("Choose high, medium or low priority.")
        return self.store.change_task(
            self.uid, title=title, priority=PRIORITIES.index(priority)
        )

    def complete_task(self, task_id: int) -> str:
        return self.store.change_task(self.uid, task_id, done=True)

    def link_tasks(self, task_id: int, prerequisite: int) -> str:
        task = self.store.tasks(self.uid).get(task_id)
        if not task:
            raise ValueError("Task not found.")
        return self.store.change_task(self.uid, task_id, deps=task["deps"] + [prerequisite])

    def list_tasks(self) -> str:
        rows = self.store.schedule(self.uid)["tasks"]
        lines = []
        for r in rows[:50]:
            status = "Done" if r["done"] else PRIORITIES[r["priority"]].title()
            if r["blocked"]:
                status += " · waiting for " + ", ".join(f"#{i}" for i in r["blocked"])
            lines.append(f"#{r['id']}  {r['title']}  —  {status}")
        if len(rows) > 50:
            lines.append("Open Tasks to see all items.")
        return "\n".join(lines) or "No tasks yet. Try /task high Study trees."

    def search_notes(self, query: str) -> str:
        matches = self.store.notes(self.uid, query)[:5]
        return (
            "\n\n".join(f"#{r['id']}  {r['body'][:1000]}" for r in matches)
            or "No matching notes. Try a different keyword."
        )


COMMANDS = {
    "/task": ("Add a task", "high Study trees"),
    "/tasks": ("Show tasks by priority", ""),
    "/done": ("Complete a task", "1"),
    "/undo": ("Undo the last task change", ""),
    "/link": ("Set a prerequisite", "2 after 1"),
    "/note": ("Save a note", "A stack is last in, first out."),
    "/search": ("Search saved notes", "stack"),
    "/calc": ("Calculate an expression", "(34 + 8) × 3"),
    "/time": ("Check local time", ""),
    "/learn": ("Explain a data structure", "trie"),
    "/help": ("Show command guide", ""),
}
TRIE = Trie()
for command in COMMANDS:
    TRIE.insert(command)

LESSONS = {
    "lru": "An LRU cache keeps the most recently used items. With two slots, open A, B, A, then C. B is evicted because the second visit moved A to the front. A hash map locates the node and a doubly linked list moves it in O(1) average time.",
    "trie": "A trie shares prefixes. /task and /tasks follow the same path until the last s. Starting at /ta, visit only descendants of that prefix. Completing a prefix of length L takes O(L + visited nodes). Try typing /t in the chat box.",
    "stack": "A stack is last in, first out. Push A and B, then pop to get B. Orbit pushes a snapshot before changing a task. /undo pops the latest snapshot. Push is amortized O(1) and pop is O(1).",
    "heap": "A min-heap keeps the smallest key at the root. Insert 5, 2, 4 and the root becomes 2. The two children need no ordering between them. Insert and remove-min take O(log n), while reading the root takes O(1). Orbit uses priority and then task ID as the key.",
    "queue": "A queue is first in, first out. Add A then B, and A leaves first. Orbit queues accepted message timestamps and removes expired ones from the front. Each timestamp enters and leaves once, giving amortized O(1) work per request.",
    "graph": "A graph connects vertices with edges. If reading must precede a quiz, draw Reading → Quiz. Kahn’s algorithm starts with vertices that have no prerequisites and removes their outgoing edges. If vertices remain when the queue empties, there is a cycle. Time is O(V + E).",
    "index": "An inverted index maps words to matching documents. For notes ‘red tree’ and ‘blue tree’, tree points to both but red points only to the first. Orbit gives rare terms more weight and keeps the best k scores in a min-heap.",
    "hash": "A hash map converts a key to a bucket index. Two keys can land in the same bucket, so Orbit checks the keys in that bucket’s chain. Lookup averages O(1) and can take O(n) if everything collides.",
    "tree": "A tree is a connected graph without cycles. In a binary search tree, smaller keys go left and larger keys go right. To find 6 with root 8 and left child 4, follow 8 → 4 → 6. Search is O(log n) when balanced and O(n) in a chain.",
    "binary search": "Binary search halves a sorted range at each comparison. To find 7 in [1, 3, 5, 7, 9], compare with 5, discard the left half, then check 7. Iterative search uses O(log n) time and O(1) extra space.",
    "linked list": "A linked list stores values in nodes. Each node points to its successor. In a doubly linked list it also points back, so a known node can be removed in O(1) time. Finding a node by value still takes O(n).",
    "array": "An array stores consecutive elements. Indexing takes O(1) time. Inserting at the beginning can move every element, which takes O(n). A resizable array spreads the cost of occasional growth over many appends.",
    "sorting": "Merge sort splits the input in half, sorts each half, and merges them. [4, 1, 3, 2] becomes [1, 4] and [2, 3], then [1, 2, 3, 4]. The usual array version takes O(n log n) time and O(n) extra space.",
    "bfs": "Breadth-first search uses a queue to visit nodes by distance. It finds shortest paths in an unweighted graph. With adjacency lists, time is O(V + E) and extra space is O(V).",
    "dfs": "Depth-first search uses a stack or recursion to explore one path before backtracking. Mark visited vertices on entry to avoid loops. With adjacency lists it takes O(V + E) time and O(V) extra space.",
}


def lesson(question: str) -> str | None:
    aliases = {
        "priority queue": "heap",
        "topological": "graph",
        "topology": "graph",
        "inverted": "index",
        "cache": "lru",
        "dictionary": "hash",
        "breadth first": "bfs",
        "depth first": "dfs",
        "big o": "complexity",
        "sort": "sorting",
    }
    q = question.lower().replace("-", " ")
    for word, topic in aliases.items():
        q = re.sub(r"\b" + re.escape(word) + r"\b", topic, q)
    if "complexity" in q and not any(k in q for k in LESSONS):
        return "Big O describes how resource use grows with input size. Doubling n roughly doubles a linear scan, but adds only one comparison to binary search. Ask me about a specific data structure for an example."
    matches = [v for k, v in LESSONS.items() if re.search(r"\b" + k + r"s?\b", q)]
    return "\n\n".join(matches[:2]) or None


Call = tuple[str, dict[str, Any]]


def local_plan(text: str) -> tuple[list[Call], str]:
    """Match commands before natural language. Never treat note contents as commands."""
    text = text.strip()
    q = text.casefold().strip(" ?.!")
    if q in (
        "hello",
        "hi",
        "hey",
        "salam",
        "hello orbit",
        "hey orbit",
        "hi orbit",
        "how are you",
    ):
        return (
            [],
            "Hi! I’m Orbit. I can plan your tasks, remember notes, do calculations and explain data structures. Try asking “How does a heap work?”",
        )
    if q in ("thanks", "thank you", "thx"):
        return [], "You’re welcome!"
    if q in ("/help", "help", "what can you do", "/"):
        return [], "Here’s what I can do locally.\n\n" + "\n".join(
            f"{c} {sample}  —  {label}" for c, (label, sample) in COMMANDS.items()
        )
    if q in (
        "/time",
        "time",
        "date",
        "what time is it",
        "what is the time",
        "what's the time",
        "what is today's date",
        "current time",
        "what day is it",
    ):
        return [("current_time", {})], ""
    if q in (
        "/undo",
        "undo",
        "undo last task",
        "undo last action",
        "undo the last task change",
    ):
        return [("undo_task", {})], ""
    if re.fullmatch(
        r"(?:/tasks|(?:show|list|view|what are)?\s*(?:me )?(?:my |all )?tasks(?: by priority)?)",
        q,
    ):
        return [("list_tasks", {})], ""
    if q in ("notes", "my notes", "list notes", "show my notes", "show notes", "/search"):
        return [("search_notes", {"query": ""})], ""
    if m := re.match(
        r"^(?:/note|(?:save|take|add|create|write)(?: a)? note|note|remember(?: that)?)(?:\s*:\s*|\s+)(.+)",
        text,
        re.IGNORECASE | re.DOTALL,
    ):
        return [("save_note", {"body": m[1]})], ""
    if m := re.match(
        r"^(?:/search|(?:search|find)(?: (?:my )?notes)?(?: for)?)[ :]+(.+)",
        text,
        re.IGNORECASE | re.DOTALL,
    ):
        return [("search_notes", {"query": m[1]})], ""
    if m := re.fullmatch(
        r"(?:/done|complete|finish|mark)\s+(?:task\s*)?#?(\d{1,16})(?: (?:as )?(?:done|complete))?",
        q,
    ):
        return [("complete_task", {"task_id": int(m[1])})], ""
    if m := re.fullmatch(r"/link\s+#?(\d{1,16})\s+(?:after\s+)?#?(\d{1,16})", q):
        return [("link_tasks", {"task_id": int(m[1]), "prerequisite": int(m[2])})], ""
    pattern = r"^(?:/task|(?:please )?(?:add|create|make)(?: a)?(?: (high|medium|low)[ -]priority)? task(?: to)?|remind me to|task)[ :]+(?:(high|medium|low)\s+)?(.+)"
    if m := re.match(pattern, text, re.IGNORECASE | re.DOTALL):
        pieces = re.split(
            r"\s*,?\s+(?:and |then )(?:show|list) (?:me )?(?:my )?tasks[.!]?$",
            m[3],
            flags=re.IGNORECASE,
        )
        calls = [
            (
                "add_task",
                {"title": pieces[0].strip(), "priority": (m[1] or m[2] or "medium").lower()},
            )
        ]
        if len(pieces) > 1:
            calls.append(("list_tasks", {}))
        return calls, ""
    expression = re.sub(
        r"^(?:/calc|calculate|compute|what is|what's|solve)[ :]+", "", text, flags=re.IGNORECASE
    ).rstrip("?")
    if re.fullmatch(r"[0-9.()\s+*/%×÷−^\-]+", expression) or q.startswith("/calc "):
        return [("calculator", {"expression": expression})], ""
    if q.split(" ")[0] in COMMANDS and not q.startswith("/learn"):
        cmd = q.split(" ")[0]
        return [], f"Try this format\n{cmd} {COMMANDS[cmd][1]}"
    if reply := lesson(text):
        return [], reply
    return (
        [],
        "I’m running locally. I can manage tasks and notes, calculate, or teach DSA topics such as trees, sorting and graphs. Type /help for examples. Open-ended chat needs a Gemini key on the server.",
    )
