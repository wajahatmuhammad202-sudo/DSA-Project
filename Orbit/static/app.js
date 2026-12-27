import {
  $,
  el,
  icon,
  btn,
  api,
  toast,
  panel,
  show,
  confirmDeletion,
  input,
  stack,
  field,
  row,
} from "./ui.js";
import { workspace } from "./workspace.js";

const message = $("#input"),
  thread = $("#thread"),
  home = $("#home"),
  menu = $("#suggestions");
let data = { chats: [], tasks: [], notes: [] },
  current = null,
  mode = "local",
  socket = null,
  pending = null,
  backoff = 600;
let choices = [],
  selected = 0,
  completion = 0,
  loadId = 0,
  ready = false;
const tools = {
  calculator: ["calculator", "Calculator"],
  current_time: ["clock-3", "Local time"],
  add_task: ["square-check-big", "Add task"],
  complete_task: ["check", "Complete task"],
  list_tasks: ["list-checks", "List tasks"],
  link_tasks: ["link-2", "Link tasks"],
  undo_task: ["undo-2", "Undo change"],
  save_note: ["notebook-pen", "Save note"],
  search_notes: ["search", "Search notes"],
};
const narrow = matchMedia("(max-width:820px)");
const toggleNav = () =>
  document.body.classList.toggle(narrow.matches ? "drawer" : "collapsed");
$("#expand").onclick = $("#collapse").onclick = toggleNav;
$("#shade").onclick = () => document.body.classList.remove("drawer");
narrow.onchange = () => document.body.classList.remove("drawer", "collapsed");
function theme(dark) {
  document.documentElement.classList.toggle("dark", dark);
  $("#theme").replaceChildren(icon(dark ? "sun" : "moon"));
  localStorage.setItem("orbit-theme", dark ? "dark" : "light");
}
theme(localStorage.getItem("orbit-theme") === "dark");
$("#theme").onclick = () =>
  theme(!document.documentElement.classList.contains("dark"));

async function refresh() {
  data = await api("state");
  $("#taskCount").textContent = data.tasks.filter((t) => !t.done).length || "";
  $("#noteCount").textContent = data.notes.length || "";
  const user = data.user.username;
  $("#name").textContent = user || "Guest";
  $("#avatar").replaceChildren(
    user ? user[0].toUpperCase() : icon("user-round"),
  );
  $("#loginText").textContent = user
    ? "Account settings"
    : "Sign in or sign up";
  recent();
}
const work = workspace(() => data, refresh, compose);
$("#tasks").onclick = () => work.tasks();
$("#notes").onclick = () => work.notes();
$("#lab").onclick = () => work.lab();
function chatRow(chat) {
  const div = el("div", "chatrow" + (chat.id === current ? " active" : ""));
  const open = btn("", "message-square", () => openChat(chat.id), "");
  open.title = chat.title;
  open.append(el("span", "", chat.title));
  div.append(
    open,
    btn(
      "Delete chat",
      "trash-2",
      async () => {
        if (
          !(await confirmDeletion(
            "Delete “" + chat.title + "” and all of its messages?",
          ))
        )
          return;
        await api("chats/" + chat.id + "?confirm=" + chat.id, "DELETE");
        if (current === chat.id) blank();
        await refresh();
        if (panel.open) find();
      },
      "icon",
    ),
  );
  return div;
}
function recent() {
  const nav = $("#recent");
  nav.replaceChildren(...data.chats.map(chatRow));
  if (!data.chats.length) nav.append(el("p", "quiet", "No conversations yet"));
}
function find() {
  const term = input("Search chat titles", 65),
    list = stack();
  term.oninput = () => {
    list.replaceChildren(
      ...data.chats
        .filter((c) =>
          c.title.toLowerCase().includes(term.value.trim().toLowerCase()),
        )
        .map(chatRow),
    );
    if (!list.children.length)
      list.append(
        el(
          "div",
          "empty",
          data.chats.length
            ? "No matching chats."
            : "Start a chat to see it here.",
        ),
      );
  };
  term.oninput();
  show("Search chats", stack(term, list));
  term.focus();
}
$("#find").onclick = find;
function clear() {
  if (pending) {
    toast("Wait for the current reply to finish.");
    return false;
  }
  loadId++;
  panel.close();
  document.body.classList.remove("drawer");
  thread.replaceChildren();
  message.value = "";
  resize();
  hideMenu();
  return true;
}
function talking(active) {
  home.classList.toggle("talking", active);
  thread.hidden = !active;
  $("#export").hidden = !active;
  message.rows = active ? 1 : 2;
  resize();
}
function remember() {
  sessionStorage.setItem("orbit-chat", String(current || ""));
  recent();
}
function blank() {
  if (!clear()) return;
  current = null;
  remember();
  talking(false);
  message.focus();
}
$("#new").onclick = blank;
async function openChat(id) {
  if (pending) return toast("Wait for the current reply to finish.");
  const seq = ++loadId;
  const rows = await api("chats/" + id);
  if (seq !== loadId || !clear()) return;
  current = id;
  remember();
  talking(true);
  for (const r of rows) bubble(r.role, r.text, r.tools);
  scrollEnd();
}
function scrollEnd() {
  thread.scrollTop = thread.scrollHeight;
}
function activity(box, name) {
  const [glyph, title] = tools[name] || ["zap", name];
  const tag = el("span", "", title);
  tag.prepend(icon(glyph));
  box.append(tag);
}
function bubble(role, text = "", actions = []) {
  const mine = role === "user";
  const item = el("article", "message" + (mine ? " mine" : ""));
  const block = el("div", "bubble"),
    p = el("p", "", text),
    badges = el("div", "activity");
  const typing = el("div", "typing");
  typing.append(el("span"), el("span"), el("span"));
  if (!mine) {
    const logo = el("img");
    logo.src = "/static/logo.svg";
    logo.alt = "";
    item.append(logo);
    block.append(el("b", "", "Orbit"), badges);
    for (const a of actions) activity(badges, a);
  }
  block.append(p);
  if (!mine && !text) block.append(typing);
  const finish = () => {
    typing.remove();
    block.append(
      btn(
        "Copy reply",
        "copy",
        async () => {
          await navigator.clipboard.writeText(p.textContent);
          toast("Reply copied");
        },
        "icon copy",
      ),
    );
  };
  if (!mine && text) finish();
  item.append(block);
  thread.append(item);
  return { p, typing, badges, finish };
}
function connect() {
  const ws = new WebSocket(
    (location.protocol === "https:" ? "wss://" : "ws://") +
      location.host +
      "/ws",
  );
  socket = ws;
  ws.onopen = () => {
    backoff = 600;
    $("#signal").classList.add("online");
    $("#mode").title = "Connected by WebSocket";
  };
  ws.onmessage = (event) => receive(JSON.parse(event.data));
  ws.onclose = () => {
    if (ws !== socket) return;
    $("#signal").classList.remove("online");
    $("#mode").title = "Reconnecting · HTTP fallback available";
    if (pending?.via === ws)
      receive({
        type: "error",
        text: "Connection interrupted. Check recent chats and your workspace before resending.",
      });
    backoff = Math.min(15000, backoff * 1.8);
    setTimeout(connect, backoff);
  };
}
function receive(e) {
  if (!pending) return;
  const entry = pending,
    follow = thread.scrollHeight - thread.clientHeight - thread.scrollTop < 85;
  switch (e.type) {
    case "tool":
      activity(entry.badges, e.name);
      break;
    case "delta":
      entry.typing.remove();
      entry.p.append(document.createTextNode(e.text));
      break;
    case "confirm":
      entry.confirm = e;
      break;
    case "error":
      entry.p.textContent = e.text;
      complete(entry);
      break;
    case "done":
      current = e.chat;
      remember();
      complete(entry);
      break;
  }
  if (follow) scrollEnd();
}
async function complete(entry) {
  entry.finish();
  pending = null;
  $("#send").disabled = false;
  await refresh();
  if (entry.confirm) await work.undo(entry.confirm);
}
async function submit(e) {
  e.preventDefault();
  const text = message.value.trim();
  if (!text || pending || !ready) {
    message.focus();
    return;
  }
  if (text === "/") {
    suggest("/");
    return;
  }
  loadId++;
  hideMenu();
  message.value = "";
  talking(true);
  bubble("user", text);
  pending = bubble("model");
  $("#send").disabled = true;
  scrollEnd();
  const body = {
    text,
    chat: current,
    timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC",
    mode,
  };
  try {
    if (socket?.readyState === WebSocket.OPEN) {
      pending.via = socket;
      socket.send(JSON.stringify(body));
    } else {
      for (const ev of await api("message", "POST", body)) receive(ev);
    }
  } catch (error) {
    receive({ type: "error", text: error.message });
  }
}
$("#composer").onsubmit = submit;
function resize() {
  message.style.height = "auto";
  message.style.height = message.scrollHeight + "px";
  $("#counter").textContent =
    message.value.length > 3500 ? message.value.length + "/4000" : "";
}
function hideMenu() {
  menu.hidden = true;
  completion++;
  choices = [];
  message.removeAttribute("aria-activedescendant");
}
function highlight() {
  for (let i = 0; i < menu.children.length; i++) {
    menu.children[i].classList.toggle("selected", i === selected);
    menu.children[i].setAttribute(
      "aria-selected",
      i === selected ? "true" : "false",
    );
  }
  if (choices.length) {
    message.setAttribute("aria-activedescendant", "choice" + selected);
    menu.children[selected].scrollIntoView({ block: "nearest" });
  }
}
function compose(text) {
  panel.close();
  document.body.classList.remove("drawer");
  message.value = text;
  message.focus();
  message.setSelectionRange(text.length, text.length);
  resize();
  hideMenu();
}
function pick(c) {
  compose(c.cmd + (c.example ? " " : ""));
  if (!c.example) $("#composer").requestSubmit();
}
async function suggest(text) {
  // Never submit stale completions while a newer prefix is in flight.
  hideMenu();
  const seq = ++completion;
  if (!/^\/[a-z]{0,20}$/i.test(text)) {
    hideMenu();
    return;
  }
  const out = await api("commands?q=" + encodeURIComponent(text));
  if (seq !== completion) return;
  choices = out;
  selected = 0;
  menu.replaceChildren();
  for (const [i, c] of out.entries()) {
    const b = btn("", null, () => pick(c), "suggestion");
    b.id = "choice" + i;
    b.setAttribute("role", "option");
    b.append(
      el("b", "", c.cmd),
      document.createTextNode(c.label),
      icon("corner-down-left"),
    );
    menu.append(b);
  }
  menu.hidden = !out.length;
  highlight();
}
message.oninput = () => {
  resize();
  suggest(message.value);
};
message.onkeydown = (e) => {
  if (e.isComposing) return;
  if (e.key === "Escape") {
    hideMenu();
    return;
  }
  if (
    !menu.hidden &&
    ["ArrowDown", "ArrowUp", "Enter", "Tab"].includes(e.key) &&
    !e.shiftKey
  ) {
    e.preventDefault();
    if (["Enter", "Tab"].includes(e.key)) pick(choices[selected]);
    else {
      selected =
        (selected + (e.key === "ArrowDown" ? 1 : -1) + choices.length) %
        choices.length;
      highlight();
    }
  } else if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    $("#composer").requestSubmit();
  }
};
$("#commands").onclick = () => {
  if (!menu.hidden) {
    hideMenu();
    message.focus();
    return;
  }
  message.focus();
  suggest("/");
};
document.addEventListener("pointerdown", (e) => {
  if (
    !menu.contains(e.target) &&
    !$("#commands").contains(e.target) &&
    e.target !== message
  )
    hideMenu();
});
for (const b of document.querySelectorAll("[data-prompt]"))
  b.onclick = () => compose(b.dataset.prompt);
document.addEventListener("keydown", (e) => {
  if (panel.open || $("#question").open) return;
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    find();
  }
  if (e.key === "Escape") document.body.classList.remove("drawer");
  if (e.key === "/" && document.activeElement !== message) {
    e.preventDefault();
    compose("/");
    suggest("/");
  }
});
$("#export").onclick = () => {
  const lines = [...thread.children].map(
    (x) =>
      (x.classList.contains("mine") ? "You" : "Orbit") +
      "\n" +
      x.querySelector("p").textContent,
  );
  const link = el("a");
  const url = URL.createObjectURL(
    new Blob([lines.join("\n\n")], { type: "text/plain;charset=utf-8" }),
  );
  link.href = url;
  link.download = "orbit-chat-" + current + ".txt";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
};
function setMode(choice) {
  mode = choice;
  localStorage.setItem("orbit-mode", choice);
  $("#modeName").textContent = choice === "gemini" ? "Gemini" : "Local mode";
  panel.close();
}
$("#mode").onclick = () => {
  const option = (key, name, desc, glyph) => {
    const b = btn(
      "",
      glyph,
      () => {
        if (key === "gemini" && !data.gemini) {
          toast("Set GEMINI_API_KEY in the server’s .env file and restart.");
          return;
        }
        setMode(key);
      },
      "option" + (key === mode ? " active" : ""),
    );
    const label = el("span", "", name);
    label.append(el("small", "", desc));
    b.append(label);
    if (key === mode) b.append(icon("check"));
    return b;
  };
  show(
    "Assistant mode",
    option(
      "local",
      "Local mode",
      "Built-in tools and DSA lessons. No external AI calls.",
      "cpu",
    ),
    option(
      "gemini",
      "Gemini",
      data.gemini
        ? data.model + " · Open-ended AI chat"
        : "Requires a Gemini API key on the server.",
      "sparkles",
    ),
    el(
      "p",
      "subtle",
      "Gemini receives your prompt, recent chat context and any tool results. Avoid sensitive information. Slash commands always run locally.",
    ),
  );
};
async function guide() {
  const list = stack();
  for (const c of await api("commands")) {
    const b = btn(
      "",
      null,
      () => compose((c.cmd + " " + c.example).trim()),
      "suggestion",
    );
    b.append(
      el("b", "", c.cmd),
      document.createTextNode(c.label),
      icon("arrow-right"),
    );
    list.append(b);
  }
  show(
    "Quick guide",
    el(
      "p",
      "",
      "Enter sends a message. Shift + Enter adds a line. Press / to browse tools or Ctrl + K to find a chat.",
    ),
    el(
      "p",
      "",
      "Try “Explain a trie” or “Add a high priority task to study trees, then show my tasks”. Select an example below to edit it in chat.",
    ),
    list,
  );
}
$("#guide").onclick = $("#help").onclick = guide;
function profile(signup = false) {
  const name = data.user.username;
  if (name) {
    show(
      "Your account",
      el(
        "p",
        "",
        "Signed in as " +
          name +
          ". Your chats, notes and tasks are saved on this server.",
      ),
      btn("Sign out", "log-out", async () => {
        await api("logout", "POST");
        sessionStorage.removeItem("orbit-chat");
        location.reload();
      }),
    );
    return;
  }
  const form = el("form");
  const username = input("Username", 32),
    password = input("Password", 128);
  username.autocomplete = "username";
  username.required = true;
  username.pattern = "[A-Za-z0-9_\\-]{3,32}";
  password.type = "password";
  password.minLength = 10;
  password.required = true;
  password.autocomplete = signup ? "new-password" : "current-password";
  const submit = btn(
    signup ? "Create account" : "Sign in",
    "arrow-right",
    null,
    "primary",
  );
  submit.type = "submit";
  form.append(
    field("Username", username),
    field("Password", password),
    el(
      "p",
      "subtle",
      "Use 3–32 letters, numbers, underscores or hyphens for your username and at least 10 characters for your password.",
    ),
    submit,
  );
  form.onsubmit = async (e) => {
    e.preventDefault();
    submit.disabled = true;
    try {
      await api("auth/" + (signup ? "signup" : "login"), "POST", {
        username: username.value,
        password: password.value,
      });
      if (!signup) sessionStorage.removeItem("orbit-chat");
      location.reload();
    } finally {
      submit.disabled = false;
    }
  };
  show(
    signup ? "Create account" : "Sign in",
    el(
      "p",
      "",
      signup
        ? "Keep this guest workspace and access it from other devices."
        : "Signing in switches to your saved workspace. To keep your guest chats, tasks and notes, create a new account instead.",
    ),
    form,
    btn(
      signup ? "Already registered? Sign in" : "Create account",
      null,
      () => profile(!signup),
      "link",
    ),
  );
  username.focus();
}
$("#profile").onclick = () => profile(!data.user.username);
async function start() {
  try {
    await api("session", "POST");
    await refresh();
    ready = true;
    setMode(
      data.gemini && localStorage.getItem("orbit-mode") === "gemini"
        ? "gemini"
        : "local",
    );
    connect();
    const id = Number(sessionStorage.getItem("orbit-chat"));
    if (data.chats.some((c) => c.id === id)) await openChat(id);
  } catch (err) {
    show(
      "Connection unavailable",
      el("p", "", err.message),
      btn("Retry", "arrow-right", () => location.reload(), "primary"),
    );
  }
}
start();
