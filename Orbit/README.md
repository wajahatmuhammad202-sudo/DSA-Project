# Orbit — a study chatbot built with data structures

Orbit combines a FastAPI chat server, WebSockets, SQLite and a plain JavaScript interface. A student can ask a question, turn the answer into a task, and search saved notes later. **DSA Lab** shows the structures working on that student's actual data. The whole class demo can run without a model key.

![Orbit chat home](docs/Orbit.png)

## Start here

Extract the ZIP before launching the project. Use Python 3.10 or later. Python 3.12 is the tested version. The first launch needs internet to install dependencies. Keep the terminal open.

- **Windows** — double-click **Start-Windows.bat**, or run `py -3 start.py` in the Orbit folder.
- **macOS or Linux** — open a terminal in the Orbit folder and run `python3 start.py`.
- Open [http://127.0.0.1:8000](http://127.0.0.1:8000). Stop with Ctrl+C.
- **Docker** — from this same folder, run `docker compose up --build`. Open the same address. The named volume keeps the database across `docker compose down` and the next start. Removing the volume erases the saved data.

A guest can use all local tools. The guest cookie expires after 30 days. Choose **Guest**, then **Create account** while still in the guest session to keep its data under a password. Signing into another account switches workspaces. Guest data cannot be recovered from a lost cookie. Tasks and notes are shared across the same account's chats. The model sees only the selected chat's recent conversation unless a tool supplies other information.

### Enable Gemini if needed

1. Create your own key in [Google AI Studio](https://aistudio.google.com/apikey). Never paste a key into a chat or commit it to Git.
2. Copy `.env.example` to `.env` beside main.py. Set `GEMINI_API_KEY` and `MODEL`. The example uses `gemini-2.5-flash`. Choose a [model available to your account](https://ai.google.dev/gemini-api/docs/models) that supports streaming and function calling. Availability, limits and charges depend on Google.
3. Restart the app. Open **Local mode** at the top left and choose **Gemini**. Try “Add a high priority task to study trees, then show my tasks”. The mode selector is an explicit opt-in. An API key on the server can be used by anyone with access to that deployment.
4. Expect a tool badge, a streaming reply and a new task in **Tasks**. With an invalid key, quota error or unsupported model, switch back to **Local mode**. The health endpoint reports whether the client is configured. It does not validate the key.

Gemini mode sends recent chat context, prompts and requested tool results to Google. Local mode uses rules and prepared DSA lessons. It handles specific intents, not general AI conversation. Slash commands run locally in either mode. Their saved messages can enter the context of later Gemini prompts in the same chat. Use separate chats for private material.

## Try the commands

Press **/** to browse, the arrow keys to move, **Tab** or **Enter** to select, and **Esc** to dismiss. Enter sends and Shift+Enter adds a line. Ctrl+K searches conversation titles. The download icon exports the open chat as plain text.

| Example | Result |
| --- | --- |
| `/task high Study trees` | Save an urgent task. Use high, medium or low. |
| `/tasks` | See ready tasks first, then blocked and completed tasks. |
| `/link 2 after 1` | Make task 1 a prerequisite for task 2. Use your actual IDs. |
| `/done 1` | Mark task 1 complete after its prerequisites are met. |
| `/undo` | Restore the previous task state. Undoing an addition asks before removing it. |
| `/note A trie shares prefixes` | Save a note. Edit or delete it in Notes. |
| `/search prefixes` | Rank matching notes and return up to five. Notes shows up to 20 search matches. |
| `/calc (24 + 8) * 3` | Return 96 using bounded arithmetic over Python’s syntax tree. |
| `/time` | Show the browser's time zone, falling back to UTC. |
| `/learn heap` | Explain a DSA topic with a worked example. |
| `/help` | Print the command guide. |

The calculator accepts numbers, parentheses, unary signs, addition, subtraction, multiplication, division, floor division, remainder and powers. It rejects functions, names, attributes, oversized expressions and unsafe numeric ranges. It never calls eval.

## Architecture

```text
Browser (static HTML, CSS, JavaScript)
   |  WebSocket /ws for messages and streamed replies
   |  JSON /api for accounts, history, tasks, notes and lab
   v
FastAPI (main.py)
   |  origin + session checks, size limits, sliding window
   v
Turn (agent.py) <----------> optional Google Gemini
   |  local command or            at most five rounds
   |  validated function call
   v
Tool registry (assistant.py) ----> calculator, time, DSA lessons*
   |
   v
Store (database.py) <-----------> SQLite in WAL mode
   |  per-user indexes, task scheduling and undo
   +----------------------------> DSA Lab snapshots
```

*The local planner answers lessons directly. It uses the same tool registry as Gemini for actions. The browser reconnects with backoff and uses POST /api/message as a non-streaming fallback when WebSocket upgrades are unavailable. After an interrupted send, check recent chats and tasks before resending.*

The agent passes complete prior turns to Gemini, up to 20 content messages including the current prompt and tool exchanges. It drops the oldest complete turns first. Model parts retain order, function IDs and thought signatures. Only visible answer text and tool names reach the chat UI. Each request has an 80-second overall Gemini deadline and a 25-second SDK timeout. A 429 before the first part can retry twice after 0.5 and 1 second. No retry occurs after partial output. The agent allows at most 12 tool invocations across five model rounds.

## Data structures and complexity

| Structure | Where Orbit uses it | Operation time | Space |
| --- | --- | --- | --- |
| Separate-chaining hash map | dsa/memory.py, Registry by tool name | Average O(1) lookup, worst O(n). Insert amortized O(1) on average. | O(n) |
| LRU cache with doubly linked list | dsa/memory.py, 64 recent user/chat pairs | Average O(1) get and put | O(C) entries plus values |
| Sliding-window queue | dsa/memory.py, accepted message timestamps | O(1) amortized per request | O(U × R) |
| Trie | dsa/search.py, slash autocomplete | O(L + S) | O(T) |
| Binary min-heap | dsa/schedule.py, ready tasks by priority and ID | O(log n) push or pop, O(1) peek | O(n) |
| Undo stack | dsa/schedule.py, prior task snapshots | Amortized O(1) push and O(1) pop | O(H) entries plus values |
| Directed graph and Kahn's algorithm | dsa/schedule.py, prerequisites and cycle detection | O(V + E) | O(V + E) |
| Inverted index and top-k heap | dsa/search.py, note search | O(Q + P + M log(k + 1)) | O(I) index and O(M + k + Q) query |

Here n counts stored elements, C is cache capacity, U is the number of active users, R is the per-user limit and H is the undo depth, capped at 100. L is prefix length, S is the visited subtree size and T counts trie nodes. V and E count tasks and dependencies. Q counts query characters, P counts postings scanned, M counts matching notes, I counts indexed term/document pairs plus vocabulary and document metadata, and k is the result limit.

**What the bounds cover.** These costs describe individual operations. Reading a full task list also loads rows, validates the graph and drains a temporary heap in O(V + E + V log V) time. A cold cache reloads SQLite rows. A cold index tokenizes all of that user's notes. The fixed undo buffer also prunes old snapshots. The lab displays up to three heap levels and replays the first 15 removals without touching saved tasks.

**Ranking.** Case-folded whole words map to note IDs and occurrence counts. Each distinct query term contributes `(1 + ln frequency) × (1 + ln((N + 1)/(df + 1)))` to each matching note. N is the number of indexed notes and df counts notes containing that term. Results match any query term. Newer IDs break ties. The index removes obsolete postings when an edit replaces a note.

## Development and tests

The manual setup is useful if your machine already has a Python environment. Windows users can replace the first two lines with `py -3 -m venv .venv` and `.venv\Scripts\activate.bat` in Command Prompt.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m pytest -q
ruff check .
python -m uvicorn main:app --reload --port 8000 --no-access-log
```

| Test file | Main checks |
| --- | --- |
| tests/test_dsa.py | Collisions, eviction, exact rate boundary, trie limits, randomized heap order, graph cycles, index updates |
| tests/test_storage.py | Isolation, cache misses, restart, rollback, undo confirmation and heap replay |
| tests/test_agent.py | Arithmetic safety, local requests, mock SDK streams, signature preservation, 429 retries, context and round limits |
| tests/test_app.py | Session rotation, secure cookies, Origin checks, WebSockets, deletion confirmation, rate and size limits |

The delivered version passed **42 pytest cases** on Python 3.12. The Gemini tests use simulated responses. Desktop and phone-sized Chromium checks exercised account creation, storage, autocomplete, task dependencies, search, dark mode and deletion. A Docker restart retained the test session and data. Use [the demo script](docs/DEMO.md) to repeat the user-facing checks, including the live AI check above when a key is available.

## Deployment and limits

Read [the hosting guide](docs/DEPLOY.md) for WebSockets, HTTPS, disk mounts and backups. Keep one process and one replica because the limiter and caches live in memory. The app uses parameterized SQLite statements, Argon2id password hashing with a random salt, opaque 30-day session cookies, and hashed session tokens at rest. Chats, notes, tasks and saved model parts are readable by the database administrator. Treat the database and backups as private.

Orbit is a student project. Before public use, add access control around paid model usage, registration and storage quotas, guest-data retention, password recovery, external monitoring, load tests and an independent review. A crash between a committed tool action and the final chat save may leave the action without a transcript. The server does not execute arbitrary programs or search the public web.

**Assets.** Orbit includes original SVG artwork, [DM Sans](static/fonts/OFL.txt) and [Lucide icons](static/lucide-license.txt). All assets load locally.
