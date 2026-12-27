import {
  el,
  icon,
  btn,
  api,
  toast,
  show,
  confirmDeletion,
  input,
  stack,
  field,
  row,
  content,
} from "./ui.js";

const levels = ["High", "Medium", "Low"];
const spacer = () => el("span", "spacer");
const empty = (msg) => el("div", "empty", msg);
function end(...items) {
  const r = row(...items);
  r.classList.add("end");
  return r;
}
export function workspace(state, refresh, compose) {
  async function remove(kind, item) {
    if (
      !(await confirmDeletion(
        "Delete this " +
          kind.slice(0, -1) +
          "?\n\n" +
          (item.title || item.body.slice(0, 140)),
      ))
    )
      return;
    await api(kind + "/" + item.id + "?confirm=" + item.id, "DELETE");
    await refresh();
    if (kind === "notes") notes();
    else tasks();
  }
  async function undo(confirmation = null) {
    try {
      if (
        confirmation &&
        !(await confirmDeletion(confirmation.message, "Undo & delete"))
      )
        return;
      const out = await api(
        "undo" + (confirmation ? "?confirm=" + confirmation.action : ""),
        "POST",
      );
      await refresh();
      if (content.querySelector(".tasklist")) tasks();
      toast(out.message);
    } catch (err) {
      if (err.action) return undo(err);
      throw err;
    }
  }
  function tasks() {
    const data = state();
    const add = btn("Add task", "plus", () => taskForm(), "primary");
    const revert = btn("Undo", "undo-2", () => undo());
    revert.disabled = !data.undo;
    revert.title = data.undo || "No task changes yet";
    const list = stack();
    list.classList.add("tasklist");
    for (const item of data.tasks) {
      const tile = el(
        "div",
        "tile " + (item.done ? "done" : levels[item.priority].toLowerCase()),
      );
      const tick = btn(
        item.done ? "Reopen task" : "Complete task",
        item.done ? "circle-check" : "circle",
        async () => {
          await api("tasks/" + item.id, "PATCH", { done: !item.done });
          await refresh();
          tasks();
        },
        "icon tick",
      );
      const label = btn(item.title, null, () => taskForm(item), "data");
      const links = item.blocked.length
        ? " · Waiting for " + item.blocked.map((i) => "#" + i).join(", ")
        : item.deps.length
          ? " · Prerequisites met"
          : "";
      label.append(
        el(
          "small",
          "",
          "#" + item.id + " · " + levels[item.priority] + " priority" + links,
        ),
      );
      tile.append(
        tick,
        label,
        btn("Edit task", "pencil", () => taskForm(item), "icon"),
        btn(
          "Delete task",
          "trash-2",
          () => remove("tasks", item),
          "icon delete",
        ),
      );
      list.append(tile);
    }
    if (!data.tasks.length)
      list.append(
        empty("No tasks yet.\nAdd a task to start planning your day."),
      );
    show(
      "Tasks",
      row(el("small", "", data.heap.length + " ready"), spacer(), revert, add),
      list,
    );
  }
  function taskForm(item) {
    const form = el("form"),
      title = input("Task title", 180, item?.title),
      priority = el("select");
    title.required = true;
    for (const [i, v] of levels.entries()) priority.append(new Option(v, i));
    priority.value = item?.priority ?? 1;
    form.append(field("Task title", title), field("Priority", priority));
    const deps = el("div", "choices");
    const subset = state().tasks.filter((t) => t.id !== item?.id);
    for (const t of subset) {
      const check = el("input");
      check.type = "checkbox";
      check.value = t.id;
      check.checked = item?.deps.includes(t.id) || false;
      const label = el("label");
      label.append(
        check,
        document.createTextNode("#" + t.id + " · " + t.title),
      );
      deps.append(label);
    }
    if (subset.length)
      form.append(el("p", "subtle", "Complete these tasks first"), deps);
    const save = btn(
      item ? "Save changes" : "Add task",
      "check",
      null,
      "primary",
    );
    save.type = "submit";
    form.append(end(btn("Cancel", null, tasks), save));
    form.onsubmit = async (e) => {
      e.preventDefault();
      save.disabled = true;
      try {
        await api(
          "tasks" + (item ? "/" + item.id : ""),
          item ? "PATCH" : "POST",
          {
            title: title.value,
            priority: Number(priority.value),
            deps: [...deps.querySelectorAll(":checked")].map((b) =>
              Number(b.value),
            ),
          },
        );
        await refresh();
        tasks();
      } finally {
        save.disabled = false;
      }
    };
    show(item ? "Edit task" : "New task", form);
    title.focus();
  }
  function notes() {
    const search = input("Search notes", 200);
    const list = stack();
    function render(rows) {
      list.replaceChildren();
      for (const item of rows) {
        const tile = el("div", "tile");
        const body = btn(
          item.body.slice(0, 260) + (item.body.length > 260 ? "…" : ""),
          null,
          () => noteForm(item),
          "data",
        );
        body.append(
          el(
            "small",
            "",
            "#" + item.id + " · " + new Date(item.updated).toLocaleDateString(),
          ),
        );
        tile.append(
          body,
          btn("Edit note", "pencil", () => noteForm(item), "icon"),
          btn(
            "Delete note",
            "trash-2",
            () => remove("notes", item),
            "icon delete",
          ),
        );
        list.append(tile);
      }
      if (!rows.length)
        list.append(
          empty(
            search.value
              ? "No matches. Try a full word."
              : "No notes yet.\nSave something to search for later.",
          ),
        );
    }
    search.oninput = async () => {
      const q = search.value;
      const rows = q.trim()
        ? await api("notes?k=20&q=" + encodeURIComponent(q))
        : state().notes;
      if (search.value === q) render(rows);
    };
    render(state().notes);
    show(
      "Notes",
      row(
        search,
        btn("New note", "plus", () => noteForm(), "primary"),
      ),
      list,
    );
  }
  function noteForm(item) {
    const form = el("form"),
      body = el("textarea");
    body.value = item?.body || "";
    body.placeholder = "Write a note…";
    body.required = true;
    body.maxLength = 4000;
    const save = btn("Save note", "check", null, "primary");
    save.type = "submit";
    form.append(field("Note", body), end(btn("Cancel", null, notes), save));
    form.onsubmit = async (e) => {
      e.preventDefault();
      save.disabled = true;
      try {
        await api(
          "notes" + (item ? "/" + item.id : ""),
          item ? "PATCH" : "POST",
          { body: body.value },
        );
        await refresh();
        notes();
      } finally {
        save.disabled = false;
      }
    };
    show(item ? "Edit note" : "New note", form);
    body.focus();
  }
  async function lab() {
    await refresh();
    const s = state(),
      d = await api("lab");
    show(
      "DSA Lab",
      el(
        "p",
        "",
        "Explore eight data structures using your workspace. Open a section to see its current values.",
      ),
    );
    function add(label, cost, desc, text) {
      const details = el("details"),
        summary = el("summary");
      summary.append(
        icon("chevron-right"),
        document.createTextNode(label),
        el("small", "", cost),
      );
      const vis = el("div", "visual", text);
      details.append(summary, el("p", "", desc), vis);
      content.append(details);
      return [details, vis];
    }
    const ids = (arr) => arr.map((i) => "#" + i).join(" → ");
    const [heap, tree] = add(
      "Priority queue",
      "O(log n)",
      "Ready tasks form a binary min-heap. High priority wins, then the older task ID. The root is next.",
      "Add tasks to see the heap.",
    );
    heap.open = !!s.heap.length;
    if (d.steps.length) {
      let step = 0;
      const previous = btn("Back", "arrow-left", () => draw(step - 1));
      const next = btn(
        "Pop minimum",
        "arrow-right",
        () => draw(step + 1),
        "primary",
      );
      const count = el("small");
      const controls = row(previous, spacer(), count, spacer(), next);
      controls.classList.add("trace");
      heap.append(controls);
      tree.classList.add("tree");
      const byId = new Map(s.tasks.map((t) => [t.id, t]));
      function draw(index) {
        step = index;
        previous.disabled = step === 0;
        next.disabled = step === d.steps.length;
        count.textContent = step + " / " + d.steps.length;
        tree.replaceChildren();
        const keys = d.steps[step] || [];
        const data = byId.get(keys[0]);
        if (!keys.length) {
          tree.textContent =
            step < s.heap.length
              ? "Trace stops here after 15 removals."
              : "The heap is empty. Your task list hasn’t changed.";
          return;
        }
        const ns = "http://www.w3.org/2000/svg";
        const group = document.createElementNS(ns, "svg");
        group.setAttribute(
          "viewBox",
          "0 0 340 " + (keys.length > 3 ? 154 : keys.length > 1 ? 101 : 49),
        );
        group.setAttribute("aria-label", "Heap by level, " + ids(keys));
        group.setAttribute("class", "heap");
        function shape(tag, attrs) {
          const e = document.createElementNS(ns, tag);
          for (const [name, v] of Object.entries(attrs))
            e.setAttribute(name, v);
          group.append(e);
          return e;
        }
        const points = keys.map((id, i) => {
          const level = Math.floor(Math.log2(i + 1));
          return [
            ((i + 1 - 2 ** level + 0.5) * 340) / 2 ** level,
            24 + level * 52,
          ];
        });
        points.forEach(([x, y], i) => {
          if (i) {
            const [px, py] = points[Math.floor((i - 1) / 2)];
            shape("line", { x1: px, y1: py, x2: x, y2: y });
          }
        });
        points.forEach(([x, y], i) => {
          shape("circle", { cx: x, cy: y, r: 21, class: i ? "child" : "root" });
          shape("text", {
            x,
            y: y + 4,
            "text-anchor": "middle",
            class: i ? "child" : "root",
          }).textContent = "#" + keys[i];
        });
        tree.append(
          group,
          el("div", "", "Next up · " + (data?.title || "#" + keys[0])),
        );
        if (s.heap.length - step > 7)
          tree.append(el("small", "", "Showing the first three levels"));
      }
      draw(0);
    }
    const dependencies = s.tasks.flatMap((t) =>
      t.deps.map((p) => "#" + p + " → #" + t.id),
    );
    add(
      "Dependency graph",
      "O(V + E)",
      "Kahn’s algorithm removes tasks with no remaining prerequisites. A cycle blocks a full ordering, so the edit is rejected.",
      s.order.length
        ? (dependencies.join("\n") || "No links yet") +
            "\nOne valid order\n" +
            ids(s.order)
        : "Set prerequisites using Edit task.",
    );
    add(
      "Undo stack",
      "O(1)",
      "Each task change pushes its previous state. Undo pops the latest change. Up to 100 snapshots survive a restart.",
      d.depth
        ? "Top first · " + d.depth + " saved\n" + d.undo.join("\n")
        : "Make a task change to push an entry.",
    );
    const [trie, paths] = add(
      "Command trie",
      "O(L + S)",
      "Enter a prefix. Follow its L characters, then visit S nodes in the matching subtree.",
      "",
    );
    trie.open = !s.heap.length;
    const term = input("Command prefix", 30, "/t");
    trie.insertBefore(term, paths);
    term.oninput = async () => {
      const q = term.value;
      const matches = await api("commands?q=" + encodeURIComponent(q));
      if (q === term.value)
        paths.textContent =
          matches.map((c) => [...c.cmd].join(" → ")).join("\n") ||
          "No matching branch.";
    };
    term.oninput();
    add(
      "Inverted index",
      "O(P + M log k)",
      "Words point to note IDs. Search scans P postings and keeps the top k of M matches using a bounded heap. Here are the first terms.",
      d.terms
        ? d.terms +
            " distinct terms\n" +
            Object.entries(d.postings)
              .map(
                ([word, keys]) =>
                  word + " → " + keys.map((i) => "#" + i).join(", "),
              )
              .join("\n")
        : "Save a note to build the index.",
    );
    add(
      "LRU chat cache",
      "O(1) average",
      "A hash map locates each node of a doubly linked list. Access moves that chat to the front. Only your entries are shown, out of " +
        d.capacity +
        " shared slots.",
      d.cache.length
        ? "Most recent first\n" +
            d.cache
              .map((id) => s.chats.find((c) => c.id === id)?.title || "#" + id)
              .join("\n")
        : "Send a message to cache a chat.",
    );
    add(
      "Sliding window",
      "O(1) amortized",
      "Each accepted timestamp enters the queue once and leaves after 60 seconds. The next message is blocked when the queue is full.",
      d.used + " of " + d.limit + " messages in the last minute",
    );
    add(
      "Tool hash map",
      "O(1) average",
      "Tool names map to buckets. Names sharing a bucket are checked in order. Bucket numbers may change on restart.",
      d.buckets
        .map((b, i) => (b.length ? "Bucket " + i + " → " + b.join(" → ") : ""))
        .filter(Boolean)
        .join("\n"),
    );
    content.append(
      btn(
        "Ask Orbit about a data structure",
        "lightbulb",
        () => compose("/learn "),
        "link",
      ),
    );
  }
  return { tasks, notes, lab, undo };
}
