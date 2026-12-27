# A four-minute Orbit demonstration

## Before presenting

Start Orbit, select **Local mode**, and open a fresh guest session in a private browser window. The first installation needs internet. Keep a copy of the MP4 on your laptop. Have the source files and a terminal open. No Google account or API key is needed for this demo.

## 0:00–0:45 — State the problem

Students often need to record ideas, choose what to study next and retrieve earlier notes. Orbit puts those actions in a chat. It also reveals which data structures produced the result. Show the architecture diagram in the README and point out the boundary between local tools and optional Gemini calls.

## 0:45–1:55 — Give the scheduler a real decision

1. Ask **How does a min-heap work?**
2. Send **/task low Organize notes**.
3. Send **Add a high priority task to study trees, then show my tasks**.
4. Send **/task medium Practice BFS**. Open **Tasks**. The high-priority task comes first even though it was added second.
5. In **DSA Lab**, click **Pop minimum**, then **Back**. The lab replays the actual scheduler on a copy. Nothing gets marked done.
6. Edit **Practice BFS** in Tasks and select **study trees** as a prerequisite. Try the reverse dependency. Orbit rejects the cycle and preserves the original graph.
7. Complete **study trees**. The blocked task becomes ready. Click **Undo** and it returns to waiting.

## 1:55–2:50 — Follow a search

Type **/** then **/no**. Select the suggested command and save **A trie shares prefixes between words**. Add a second note about queues. Send **/search prefixes**. Open **DSA Lab**, expand **Inverted index** and locate the note ID. Explain that the index matches whole words. The chat search box instead filters conversation titles.

## 2:50–4:00 — Show the evidence

Run **python -m pytest -q** inside the activated development environment. Show the cycle test and the test that preserves Gemini call signatures with a simulated provider. Reload the browser. Point to the saved history and switch to dark mode. Explain which checks used live local services and which used mocked provider responses.

## Questions to practice

**Why does the LRU cache need two links per node?** A lookup can land in the middle. The previous and next references let Orbit remove that known node and attach it to the head without scanning for its predecessor.

**Why combine a graph and a heap?** An urgent task can still be blocked. Kahn’s algorithm checks the dependency graph for cycles. The heap ranks only unfinished tasks with completed prerequisites. The graph order shown in the lab is one valid order, while the ready list also considers priority.

**Why use an inverted index?** A query visits the posting lists for its words. Common words can still touch most notes. Term frequency rewards repetition, inverse document frequency downweights common terms, and a bounded heap keeps the strongest matches.

**How do you prevent duplicate changes during a retry?** A 429 is retried only before the current model stream returns any part. Completed calls from earlier rounds remain in the conversation. The browser does not automatically resend an interrupted message. This is not a guarantee of exactly-once delivery across crashes.

**Does local mode use an LLM?** No. It recognizes a limited set of intents, runs tools and returns curated DSA lessons. Gemini is optional and handles open-ended prompts when configured and selected.

**What would you change at larger scale?** Move shared limits and coordination to a service such as Redis, use a multi-user database, add user and storage quotas, run load tests, and arrange backups and monitoring before scaling workers.

Review the course rules on AI assistance. Be prepared to trace a real request through the files and explain your changes in your own words.
