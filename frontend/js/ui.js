// DOM helpers. All dynamic text goes in as text nodes: never as HTML.

export function h(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "dataset") Object.assign(node.dataset, value);
    else if (key.startsWith("on") && typeof value === "function") {
      node.addEventListener(key.slice(2).toLowerCase(), value);
    } else if (key === "value") node.value = value;
    else if (key === "checked" || key === "selected") node[key] = Boolean(value);
    else node.setAttribute(key, value === true ? "" : String(value));
  }
  append(node, children);
  return node;
}

function append(node, children) {
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
}

export function mount(target, ...children) {
  target.replaceChildren();
  append(target, children);
}

const ICONS = {
  bell: ["M6 16V11a6 6 0 1 1 12 0v5l1.5 2h-15z", "M10 20a2 2 0 0 0 4 0"],
  user: ["M4 21a8 8 0 0 1 16 0", "circle:12,8,4"],
  lock: ["rect:5,11,14,9,2", "M8 11V8a4 4 0 0 1 8 0v3"],
  arrow: ["M5 12h14", "M13 6l6 6-6 6"],
  back: ["M19 12H5", "M11 6l-6 6 6 6"],
  upload: ["M12 16V4", "M7 9l5-5 5 5", "M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3"],
  alert: ["circle:12,12,9", "M12 8v5", "M12 16h.01"],
  check: ["M5 12l5 5L20 7"],
  search: ["circle:11,11,7", "M20 20l-4-4"],
};

export function icon(name, size = 20) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("width", size);
  svg.setAttribute("height", size);
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", "icon");
  for (const part of ICONS[name] || []) {
    let el;
    if (part.startsWith("circle:")) {
      const [cx, cy, r] = part.slice(7).split(",");
      el = document.createElementNS(ns, "circle");
      el.setAttribute("cx", cx);
      el.setAttribute("cy", cy);
      el.setAttribute("r", r);
    } else if (part.startsWith("rect:")) {
      const [x, y, w, hgt, rx] = part.slice(5).split(",");
      el = document.createElementNS(ns, "rect");
      Object.entries({ x, y, width: w, height: hgt, rx }).forEach(([k, v]) => el.setAttribute(k, v));
    } else {
      el = document.createElementNS(ns, "path");
      el.setAttribute("d", part);
    }
    svg.append(el);
  }
  return svg;
}

const STATUS = {
  DRAFT: ["Draft", "chip-draft"],
  AWAITING_APPROVAL: ["Draft", "chip-draft"],
  PENDING: ["Pending", "chip-pending"],
  HELD_BY_SECURITY: ["Held by security", "chip-held"],
  FOUND: ["Found", "chip-ready"],
  READY_FOR_COLLECTION: ["Ready for collection", "chip-ready"],
  RETURNED: ["Returned", "chip-returned"],
};

export function statusLabel(status) {
  return (STATUS[status] || [status])[0];
}

export function statusChip(status) {
  const [label, cls] = STATUS[status] || [status, "chip-draft"];
  return h("span", { class: `chip ${cls}` }, label);
}

const dateFormat = new Intl.DateTimeFormat(undefined, {
  month: "short",
  day: "numeric",
  hour: "2-digit",
  minute: "2-digit",
});

export function formatDate(value) {
  if (!value) return "";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "" : dateFormat.format(date);
}

// <input type="datetime-local"> value <-> ISO timestamp with the browser's offset.
export function toLocalInput(value) {
  if (!value) return "";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return "";
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function fromLocalInput(value) {
  if (!value) return null;
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return null;
  const offset = -d.getTimezoneOffset();
  const sign = offset >= 0 ? "+" : "-";
  const pad = (n) => String(Math.floor(Math.abs(n))).padStart(2, "0");
  return `${value.length === 16 ? value + ":00" : value}${sign}${pad(offset / 60)}:${pad(offset % 60)}`;
}

export function text(value) {
  const trimmed = (value ?? "").trim();
  return trimmed === "" ? null : trimmed;
}

export function itemTitle(description, fallback = "Untitled item") {
  const first = (description || "").split(/[.\n]/)[0].trim();
  if (!first) return fallback;
  return first.length > 60 ? first.slice(0, 57).trimEnd() + "…" : first;
}

export function spinner(label = "Loading…") {
  return h("p", { class: "muted", role: "status" }, label);
}

export function errorBox(error, { onRetry } = {}) {
  const message = error?.detail || error?.message || "Something went wrong. Please retry.";
  return h(
    "div",
    { class: "banner banner-error", role: "alert" },
    icon("alert"),
    h("p", {}, message),
    onRetry ? h("button", { class: "btn btn-ghost btn-sm", type: "button", onclick: onRetry }, "Retry") : null,
  );
}

export function emptyState(title, body, action) {
  return h("div", { class: "empty" }, h("h3", {}, title), body ? h("p", {}, body) : null, action || null);
}

export function link(href, label, cls = "") {
  return h("a", { href, class: cls }, label);
}

// Show API field issues next to inputs with data-field, plus a list for the rest.
export function showIssues(form, issues, summary, { focus = true } = {}) {
  form.querySelectorAll(".field-error").forEach((el) => el.remove());
  form.querySelectorAll("[aria-invalid]").forEach((el) => {
    el.removeAttribute("aria-invalid");
    el.removeAttribute("aria-describedby");
  });
  const rest = [];
  for (const issue of issues || []) {
    const input = form.querySelector(`[data-field="${issue.field}"]`);
    if (input) {
      const id = `err-${issue.field}`;
      input.setAttribute("aria-invalid", "true");
      input.setAttribute("aria-describedby", id);
      input.closest("label, .field")?.append(h("span", { class: "field-error", id }, icon("alert", 16), issue.message));
    } else {
      rest.push(issue);
    }
  }
  if (summary) {
    mount(summary, rest.length ? h("div", { class: "banner banner-error", role: "alert" }, icon("alert"), h("p", {}, rest.map((i) => i.message).join(" "))) : null);
  }
  const first = form.querySelector("[aria-invalid]");
  if (first && focus) first.focus();
}
