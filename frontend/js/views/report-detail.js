import { api } from "../api.js";
import { go, isOfficer, render } from "../app.js";
import { errorBox, formatDate, h, icon, itemTitle, mount, spinner, statusChip, statusLabel } from "../ui.js";
import { rememberReview } from "./review.js";

const LOST_STEPS = ["PENDING", "FOUND", "RETURNED"];
const FOUND_STEPS = ["HELD_BY_SECURITY", "READY_FOR_COLLECTION", "RETURNED"];
const ACTIONS = {
  LOST_REPORT_APPROVED: "Report approved", FOUND_REPORT_APPROVED: "Record approved",
  LOCATION_UPDATED: "Custody location updated", ASSIGNMENT_CHANGED: "Officer assigned",
  MATCH_CONFIRMED: "Match confirmed", MATCH_REJECTED: "Match rejected",
  OWNERSHIP_VERIFIED: "Ownership verified", ITEM_RETURNED: "Item returned",
};

function details(revision) {
  const e = revision.editable;
  const a = e.attributes;
  const row = (label, value) => (value ? [h("dt", {}, label), h("dd", {}, value)] : null);
  return h("dl", { class: "kv", style: "margin:0" },
    row("Category", a.category), row("Colour", a.color), row("Brand", a.brand),
    row("Distinctive features", a.distinctive_features),
    row(e.kind === "FOUND" ? "Found at" : "Last seen", e.event_location),
    row("When", formatDate(e.event_at)),
    row("Handed in by", e.finder_info));
}

function timeline(report) {
  const order = report.kind === "FOUND" ? FOUND_STEPS : LOST_STEPS;
  const at = order.indexOf(report.status);
  return h("ol", { class: "steps", "aria-label": "Progress" },
    order.map((s, i) => h("li", { "aria-current": i === at ? "step" : null, style: i < at ? "color:var(--text)" : null },
      i < at ? "✓ " : "", statusLabel(s))));
}

function deleteControl(id, title, pending) {
  const error = h("div");
  const open = h("button", { type: "button", class: "btn btn-delete", onclick: () => dialog.showModal() }, "Delete report");
  const cancel = h("button", { type: "button", class: "btn btn-ghost", autofocus: true, onclick: () => dialog.close() }, "Cancel");
  const confirm = h("button", { type: "button", class: "btn btn-danger", onclick: remove }, "Delete report");
  const dialog = h("dialog", { class: "delete-dialog", "aria-labelledby": "delete-title", "aria-describedby": "delete-info",
    oncancel: (e) => { if (confirm.disabled) e.preventDefault(); } },
    h("div", { class: "stack" },
      h("h2", { id: "delete-title" }, "Delete this report?"),
      h("p", { id: "delete-info", class: "plain" },
        pending
          ? `“${title}” will disappear from your reports and security will stop looking for it. You can’t undo this.`
          : `“${title}” will disappear from your drafts. You can’t undo this.`),
      error,
      h("div", { class: "row-end" }, cancel, confirm)));

  async function remove() {
    cancel.disabled = confirm.disabled = true;
    confirm.setAttribute("aria-busy", "true");
    try {
      await api.deleteReport(id);
      if (dialog.isConnected) {
        dialog.close();
        go("#/reports");
      }
    } catch (err) {
      cancel.disabled = confirm.disabled = false;
      confirm.removeAttribute("aria-busy");
      const message = err.status === 409 ? new Error("This item has already been found or returned. You can no longer delete this report.") : err;
      mount(error, errorBox(message, { onRetry: render }));
      cancel.focus();
    }
  }
  return h("div", { class: "stack" }, open, dialog);
}

export async function reportDetail(root, id) {
  mount(root, spinner());
  const officer = isOfficer();
  const report = await api.report(id);
  const current = report.approved || report.draft;
  const title = itemTitle(current?.editable.description ?? report.description);
  const found = report.kind === "FOUND";
  const status = h("div");

  async function startEdit(event) {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      const review = await api.startEdit(id, report.approved.revision_id);
      rememberReview(review);
      go(`#/review/${review.report_id}/${review.revision_id}`);
    } catch (error) {
      button.disabled = false;
      mount(status, errorBox(error));
    }
  }

  async function showPhoto(event) {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      const blob = await api.photo(id, current.revision_id);
      button.replaceWith(h("img", { class: "photo", src: URL.createObjectURL(blob), alt: "Photo of the item" }));
    } catch (error) {
      button.disabled = false;
      mount(status, errorBox(error));
    }
  }

  const canEdit = report.approved && !report.draft &&
    (found ? officer && report.status === "HELD_BY_SECURITY" : !officer && report.status === "PENDING");

  const main = h("section", { class: "main" },
    report.draft
      ? h("div", { class: "banner", role: "status" }, icon("alert"),
        h("p", {}, report.approved ? "A correction is waiting for review. The approved details below stay active until it's approved." : "This draft hasn't been approved yet."),
        h("a", { href: `#/review/${id}/${report.draft.revision_id}`, class: "btn btn-dark btn-sm" }, "Continue review"))
      : null,
    status,
    !found && report.status === "FOUND" && report.collection_location
      ? h("article", { class: "card card-turquoise" },
        h("h2", {}, "Ready for you to collect"),
        h("div", { class: "inner" }, h("span", { class: "label" }, "Collect at"),
          h("strong", { class: "plain" }, report.collection_location),
          h("span", { class: "small muted" }, "Bring your student ID. Security will ask you to describe the item.")))
      : null,
    current
      ? h("section", { class: "outline" },
        h("div", { class: "section-head" }, h("h2", {}, report.approved ? "Details" : "Draft details"),
          canEdit ? h("button", { type: "button", class: "btn btn-quiet btn-sm", onclick: startEdit }, "Correct details") : null),
        h("p", { class: "plain" }, current.editable.description || ""),
        details(current),
        current.photo_available ? h("button", { type: "button", class: "btn btn-ghost btn-sm", style: "align-self:flex-start", onclick: showPhoto }, "Show photo") : null)
      : null);

  const side = h("aside", { class: "side" });
  if (officer) {
    side.append(await officerPanel(report));
  } else {
    side.append(h("section", { class: "panel" },
      h("h2", {}, "What happens now"),
      h("p", { class: "muted" }, {
        AWAITING_APPROVAL: "Approve your report so security can start looking for it.",
        PENDING: "Security compares your report with items handed in. We'll alert you if there's a match.",
        FOUND: "Collect your item at the location above. Security will check it's yours before handing it over.",
        RETURNED: "This item is back with you. The report is kept in your history.",
      }[report.status] || "")));
    if (!found && ["DRAFT", "AWAITING_APPROVAL", "PENDING"].includes(report.status)) {
      side.append(deleteControl(id, title, report.status === "PENDING"));
    }
  }

  mount(root,
    h("div", { class: "page-head" },
      h("div", {},
        h("a", { href: "#/reports", class: "back" }, icon("back", 16), officer ? "Found items" : "Your reports"),
        h("h1", { class: "plain", style: "margin-top:8px" }, title),
        h("p", {}, `${found ? "Found item" : "Lost report"} · created ${formatDate(report.created_at)}`)),
      statusChip(report.status)),
    ["DRAFT", "AWAITING_APPROVAL"].includes(report.status) ? null : timeline(report),
    h("div", { class: "split" }, main, side));

  async function officerPanel(r) {
    const panel = h("section", { class: "panel" }, h("h2", {}, "Security"));
    const out = h("div");
    const dl = h("dl", { class: "kv", style: "margin:0" });
    if (r.custody_location) dl.append(h("dt", {}, "Custody"), h("dd", { class: "plain" }, r.custody_location));
    if (r.embedding_status) dl.append(h("dt", {}, "Matching index"), h("dd", {}, { PENDING: "Indexing", READY: "Ready", FAILED: "Failed" }[r.embedding_status]));
    panel.append(dl, out);

    if (found && r.status === "HELD_BY_SECURITY") {
      const input = h("input", { type: "text", id: "custody", maxlength: 256, value: r.custody_location || "" });
      panel.append(h("form", { class: "stack", style: "gap:10px", onsubmit: async (e) => {
        e.preventDefault();
        try {
          await api.moveItem(id, input.value.trim());
          render();
        } catch (error) {
          mount(out, errorBox(error));
        }
      } }, h("label", { class: "field", for: "custody" }, "Move to", input),
      h("button", { type: "submit", class: "btn btn-ghost btn-sm" }, "Update custody")));
    }
    if (r.embedding_status === "FAILED" && r.approved) {
      panel.append(h("button", { type: "button", class: "btn btn-ghost btn-sm", onclick: async () => {
        try {
          await api.retryEmbedding(id, r.approved.revision_id);
          render();
        } catch (error) {
          mount(out, errorBox(error));
        }
      } }, "Retry indexing"));
    }
    if (!found && r.status === "PENDING") {
      panel.append(h("a", { href: `#/matches/${id}`, class: "btn btn-dark btn-sm" }, "Review matches"));
    }
    try {
      const events = await api.activity(id);
      if (events.length) {
        panel.append(h("h3", {}, "Activity"), h("ul", { class: "list" }, events.map((ev) =>
          h("li", { class: "list-item" }, h("span", {}, ACTIONS[ev.action] || ev.action.replaceAll("_", " ").toLowerCase()),
            h("span", { class: "small muted" }, formatDate(ev.created_at))))));
      }
    } catch {
      // Activity is supplementary; the record itself is already shown.
    }
    return panel;
  }
}
