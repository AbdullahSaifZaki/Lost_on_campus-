import { api } from "../api.js";
import { refreshUnread, render } from "../app.js";
import { emptyState, errorBox, formatDate, h, mount, spinner } from "../ui.js";

export async function alerts(root) {
  mount(root, spinner());
  const notes = await api.notifications({ limit: 50 });
  const out = h("div");

  async function open(note, event) {
    if (note.is_read) return;
    event.preventDefault();
    try {
      await api.markRead(note.id);
    } catch {
      // Opening the report matters more than the read marker.
    }
    await refreshUnread();
    window.location.hash = `#/reports/${note.report_id}`;
  }

  async function markAll(event) {
    event.currentTarget.disabled = true;
    try {
      for (const note of notes.filter((n) => !n.is_read)) await api.markRead(note.id);
      await refreshUnread();
      render();
    } catch (error) {
      mount(out, errorBox(error));
    }
  }

  const unread = notes.filter((n) => !n.is_read).length;
  mount(root,
    h("div", { class: "page-head" },
      h("div", {}, h("h1", {}, "Alerts"), h("p", {}, unread ? `${unread} unread` : "You're up to date.")),
      unread ? h("button", { type: "button", class: "btn btn-ghost", onclick: markAll }, "Mark all as read") : null),
    out,
    h("section", { class: "panel" },
      notes.length
        ? h("ul", { class: "list" }, notes.map((n) => h("li", {},
          h("a", { class: "list-item", href: `#/reports/${n.report_id}`, style: "text-decoration:none;justify-content:flex-start", onclick: (e) => open(n, e) },
            h("span", { class: `dot ${n.is_read ? "dot-quiet" : "dot-ok"}`, "aria-hidden": "true" }),
            h("span", {},
              h("strong", { class: "plain", style: "display:block" }, n.message),
              h("span", { class: "small muted plain", style: "display:block" }, `Collect at ${n.collection_location}`),
              h("span", { class: "small muted" }, formatDate(n.created_at), n.is_read ? "" : " · New"))))))
        : emptyState("No alerts yet", "We'll tell you here when one of your items is found.")));
}
