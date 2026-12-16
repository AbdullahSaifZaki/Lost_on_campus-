import { api } from "../api.js";
import { emptyState, errorBox, formatDate, h, icon, itemTitle, mount, showIssues, spinner } from "../ui.js";

export async function collectionList(root) {
  mount(root, spinner());
  const confirmed = await api.matches({ decision: "CONFIRMED", limit: 100 });
  const waiting = confirmed.filter((m) => !m.returned_at);
  const returned = confirmed.filter((m) => m.returned_at).slice(0, 10);
  const details = await Promise.allSettled(waiting.map((m) => api.match(m.match_id)));
  const title = (i) => (details[i]?.status === "fulfilled" ? itemTitle(details[i].value.found.editable.description) : "Matched item");

  mount(root,
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "Collections"),
      h("p", {}, "Confirmed matches waiting for the owner to collect."))),
    h("section", { class: "outline" },
      h("h2", {}, "Waiting for collection"),
      waiting.length
        ? h("ul", { class: "list" }, waiting.map((m, i) => h("li", {},
          h("a", { class: "list-item", href: `#/collections/${m.match_id}`, style: "text-decoration:none;background:var(--grey)" },
            h("span", {}, h("strong", { class: "plain", style: "display:block" }, title(i)),
              h("span", { class: "small muted plain" }, `${m.collection_location || ""} · confirmed ${formatDate(m.reviewed_at)}`)),
            h("span", { class: "chip chip-ready" }, "Ready")))))
        : emptyState("Nothing waiting", "Confirm a match to prepare an item for collection.")),
    returned.length
      ? h("section", { class: "outline" },
        h("h2", {}, "Recently returned"),
        h("ul", { class: "list" }, returned.map((m) => h("li", {},
          h("a", { class: "list-item", href: `#/collections/${m.match_id}`, style: "text-decoration:none;background:var(--grey)" },
            h("span", { class: "plain" }, m.handover_location || m.collection_location || "Returned"),
            h("span", { class: "small muted" }, formatDate(m.returned_at)))))))
      : null);
}

function side(revision, tone, heading) {
  const e = revision.editable;
  const row = (label, value) => (value ? [h("dt", {}, label), h("dd", { class: "plain" }, value)] : null);
  return h("article", { class: `card card-${tone}` },
    h("h2", {}, heading),
    h("p", { class: "plain" }, e.description || ""),
    h("dl", { class: "inner kv", style: "margin:0" },
      row(e.kind === "FOUND" ? "Found" : "Last seen", e.event_location),
      row("When", formatDate(e.event_at)),
      row("Category", e.attributes.category),
      row("Colour", e.attributes.color),
      row("Brand", e.attributes.brand),
      row("Features", e.attributes.distinctive_features)));
}

export async function collectionDetail(root, matchId) {
  mount(root, spinner());
  const match = await api.match(matchId);
  const title = itemTitle(match.found.editable.description);

  const head = h("div", { class: "page-head" },
    h("div", {},
      h("a", { href: "#/collections", class: "back" }, icon("back", 16), "Collections"),
      h("h1", { class: "plain", style: "margin-top:8px" }, `Collect: ${title}`)),
    h("span", { class: `chip ${match.returned_at ? "chip-returned" : "chip-ready"}` }, match.returned_at ? "Returned" : "Ready for collection"));
  const cards = h("div", { class: "grid-2", style: "grid-template-columns:repeat(auto-fit,minmax(min(300px,100%),1fr));gap:24px" },
    side(match.lost, "lavender", "Claimant's report"),
    side(match.found, "turquoise", "Found item"));

  if (match.returned_at) {
    mount(root, head, receipt(match.handover_location, match.returned_at), cards);
    return;
  }

  const summary = h("div");
  const verified = h("input", { type: "checkbox", "data-field": "ownership_verified" });
  const handed = h("input", { type: "checkbox", "data-field": "handed_over" });
  const place = h("input", { type: "text", id: "handover-location", maxlength: 256, "data-field": "handover_location", value: match.collection_location || "" });
  const submit = h("button", { type: "submit", class: "btn btn-dark btn-block" }, "Record collection");

  const form = h("form", { class: "split", novalidate: true, onsubmit: async (event) => {
    event.preventDefault();
    const local = [];
    if (!verified.checked) local.push({ field: "ownership_verified", message: "Verify ownership before recording collection." });
    if (!handed.checked) local.push({ field: "handed_over", message: "Complete physical handover before recording collection." });
    if (!place.value.trim()) local.push({ field: "handover_location", message: "Enter where the item was handed over." });
    if (local.length) return showIssues(form, local, summary);
    submit.disabled = true;
    submit.setAttribute("aria-busy", "true");
    try {
      const done = await api.recordReturn(matchId, { ownership_verified: true, handed_over: true, handover_location: place.value.trim() });
      head.querySelector(".chip").className = "chip chip-returned";
      head.querySelector(".chip").textContent = "Returned";
      mount(root, head, receipt(done.handover_location, done.returned_at), cards);
    } catch (error) {
      submit.disabled = false;
      submit.removeAttribute("aria-busy");
      if (error.status === 422 && error.issues.length) showIssues(form, error.issues, summary);
      else mount(summary, errorBox(error));
    }
  } },
  h("section", { class: "main panel" },
    h("h2", {}, "Verify ownership in person"),
    h("p", { class: "muted" }, "Ask the claimant to describe the item before you show it. Check their campus ID against the report."),
    h("label", { class: "check field" }, verified,
      h("span", {}, "The claimant is the owner",
        h("span", { class: "hint", style: "display:block;margin-top:2px" }, "Their identity and description match the lost report."))),
    h("label", { class: "check field" }, handed, h("span", {}, "Item handed over"))),
  h("aside", { class: "side outline" },
    h("h2", {}, "Outcome"),
    h("label", { class: "field", for: "handover-location" }, "Handed over at", place),
    h("p", { class: "small muted" }, "Recording the collection marks both records as returned. It can't be undone here."),
    summary,
    submit,
    h("p", { class: "small muted" }, "Can't verify ownership? Don't record anything. The item stays held by security.")));

  mount(root, head, cards, form);
}

function receipt(location, at) {
  return h("div", { class: "banner banner-ok", role: "status" }, icon("check"),
    h("p", { class: "plain" }, `Returned ${formatDate(at)} at ${location || "the security desk"}.`),
    h("a", { href: "#/collections", class: "btn btn-ghost btn-sm" }, "Back to collections"));
}
