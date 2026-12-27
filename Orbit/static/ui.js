export const $ = (s) => document.querySelector(s);
export function el(tag, cls = "", text = "") {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  e.textContent = text;
  return e;
}
export function icon(id) {
  const wrap = el("i");
  wrap.setAttribute("aria-hidden", "true");
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  const use = document.createElementNS(ns, "use");
  use.setAttribute("href", "/static/icons.svg#" + id);
  svg.append(use);
  wrap.append(svg);
  return wrap;
}
for (const e of document.querySelectorAll("[data-icon]")) {
  const graphic = icon(e.dataset.icon);
  if (e.tagName === "I") e.replaceWith(graphic);
  else e.append(graphic);
}
export function btn(title, symbol, handler, cls = "secondary") {
  const b = el("button", cls);
  b.type = "button";
  if (symbol) b.append(icon(symbol));
  if (!cls.includes("icon")) b.append(document.createTextNode(title));
  else {
    b.title = title;
    b.setAttribute("aria-label", title);
  }
  b.onclick = handler;
  return b;
}
export function field(label, child) {
  const wrap = el("label", "", label);
  wrap.append(child);
  return wrap;
}
export function input(placeholder, maxLength = 180, value = "") {
  const e = el("input");
  e.placeholder = placeholder;
  e.maxLength = maxLength;
  e.value = value;
  e.setAttribute("aria-label", placeholder);
  return e;
}
export function row(...children) {
  const r = el("div", "row");
  r.append(...children);
  return r;
}
export function stack(...children) {
  const r = el("div", "items");
  r.append(...children);
  return r;
}
export const panel = $("#panel");
export const content = $("#content");
let timer;
export function toast(message) {
  clearTimeout(timer);
  const t = $("#toast");
  (panel.open ? panel : document.body).append(t);
  t.textContent = message;
  t.hidden = false;
  timer = setTimeout(() => {
    t.hidden = true;
  }, 3700);
}
export function show(title, ...items) {
  $("#panelTitle").textContent = title;
  content.replaceChildren(...items);
  $("#toast").hidden = true;
  if (!panel.open) panel.showModal();
  panel.scrollTop = 0;
}
export function confirmDeletion(message, label = "Delete") {
  return new Promise((resolve) => {
    const q = $("#question");
    $("#confirmText").textContent = message;
    $("#confirm").textContent = label;
    $("#confirm").onclick = () => q.close("yes");
    $("#cancel").onclick = () => q.close("no");
    q.returnValue = "no";
    q.onclose = () => resolve(q.returnValue === "yes");
    q.showModal();
    $("#cancel").focus();
  });
}
export async function api(path, method = "GET", data) {
  const res = await fetch("/api/" + path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  const json = await res.json();
  if (!res.ok) {
    const err = new Error(
      typeof json.detail === "string"
        ? json.detail
        : "Please check the information you entered.",
    );
    err.status = res.status;
    err.action = json.action;
    throw err;
  }
  return json;
}
$("#close").onclick = () => panel.close();
panel.onclick = (e) => {
  if (e.target === panel) {
    const r = panel.getBoundingClientRect();
    if (
      e.clientX < r.left ||
      e.clientX > r.right ||
      e.clientY < r.top ||
      e.clientY > r.bottom
    )
      panel.close();
  }
};
window.addEventListener("unhandledrejection", (e) =>
  toast(e.reason?.message || "Something went wrong. Please try again."),
);
