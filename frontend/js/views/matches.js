import { api } from "../api.js";
import { go, render } from "../app.js";
import { emptyState, errorBox, formatDate, h, icon, itemTitle, mount, showIssues, spinner, statusChip } from "../ui.js";

export async function matchQueue(root) {
  mount(root, spinner());
  const lost = await api.reports({ kind: "LOST", status: "PENDING", limit: 100 });
  mount(root,
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "Match review"),
      h("p", {}, "Pending lost reports assigned to you. Compare them with items held by security."))),
    h("section", { class: "outline" },
      lost.length
        ? h("div", { class: "table-wrap" }, h("table", { class: "table table-stack" },
          h("thead", {}, h("tr", {},
            h("th", { scope: "col", style: "width:38%" }, "Lost report"),
            h("th", { scope: "col", style: "width:20%" }, "Lost"),
            h("th", { scope: "col", style: "width:20%" }, "Where"),
            h("th", { scope: "col", style: "width:22%" }, "Action"))),
          h("tbody", {}, lost.map((r) => h("tr", {},
            h("th", { scope: "row" }, h("div", { class: "item" },
              h("span", { class: "swatch", style: "background:var(--lavender)", "aria-hidden": "true" }),
              h("a", { href: `#/reports/${r.report_id}` }, itemTitle(r.description)))),
            h("td", {}, formatDate(r.event_at)),
            h("td", {}, r.event_location || ""),
            h("td", {}, r.embedding_status === "READY"
              ? h("a", { href: `#/matches/${r.report_id}`, class: "btn btn-dark btn-sm" }, "Review matches")
              : h("span", { class: "chip chip-draft" }, r.embedding_status === "FAILED" ? "Indexing failed" : "Not ready yet")))))))
        : emptyState("No lost reports to review", "Pending lost reports assigned to you appear here.")));
}

const ROWS = [
  ["Category", (e) => e.attributes.category],
  ["Colour", (e) => e.attributes.color],
  ["Brand", (e) => e.attributes.brand],
  ["Features", (e) => e.attributes.distinctive_features],
  ["Where", (e) => e.event_location],
  ["When", (e) => formatDate(e.event_at)],
  ["Description", (e) => e.description],
];

export async function matchReview(root, lostId) {
  mount(root, spinner("Finding possible matches…"));
  const [lost, ranked] = await Promise.all([api.report(lostId), api.candidates(lostId)]);
  const lostEditable = lost.approved?.editable;
  const loaded = await Promise.allSettled(ranked.map((c) => api.report(c.found_report_id)));
  let candidates = ranked.map((c, i) => ({ ...c, found: loaded[i].status === "fulfilled" ? loaded[i].value : null }));
  let picked = candidates[0]?.found_report_id ?? null;

  const draw = () => {
    const current = candidates.find((c) => c.found_report_id === picked);
    const foundEditable = current?.found?.approved?.editable;
    // A rank is only actionable when both displayed approvals match the ranked pair.
    const comparable = lostEditable && foundEditable &&
      lost.status === "PENDING" && current.found.status === "HELD_BY_SECURITY" &&
      lost.report_id === current.lost_report_id && lost.approved.revision_id === current.lost_revision_id &&
      current.found.report_id === current.found_report_id && current.found.approved.revision_id === current.found_revision_id;
    const summary = h("div");
    const location = h("input", { type: "text", id: "collection-location", maxlength: 256, "data-field": "collection_location",
      placeholder: "Public pickup desk" });
    const form = h("form", { class: "panel", style: "padding:22px", novalidate: true, onsubmit: (e) => e.preventDefault() },
      h("label", { class: "field", for: "collection-location" }, "Collection location", location,
        h("span", { class: "hint" }, "The claimant is alerted with this location. Don't include private details.")),
      summary,
      h("div", { class: "row-end" },
        h("button", { type: "button", class: "btn btn-ghost", onclick: () => decide("REJECTED") }, "Reject candidate"),
        h("button", { type: "button", class: "btn btn-dark", onclick: () => decide("CONFIRMED") }, "Confirm match")));

    async function decide(decision) {
      if (!comparable || form.inert) return;
      const place = location.value.trim();
      if (decision === "CONFIRMED" && !place) {
        return showIssues(form, [{ field: "collection_location", message: "Enter where the claimant can collect the item." }], summary);
      }
      // Prevent competing decisions or changing the selection during a write.
      form.inert = true;
      list.forEach((item) => { item.disabled = true; });
      try {
        const match = await api.decide({
          lost_report_id: current.lost_report_id,
          found_report_id: current.found_report_id,
          lost_revision_id: current.lost_revision_id,
          found_revision_id: current.found_revision_id,
          decision,
          ...(decision === "CONFIRMED" ? { collection_location: place } : {}),
        });
        if (decision === "CONFIRMED") return go(`#/collections/${match.match_id}`);
        candidates = candidates.filter((c) => c !== current);
        picked = candidates[0]?.found_report_id ?? null;
        draw();
      } catch (error) {
        form.inert = false;
        list.forEach((item) => { item.disabled = false; });
        if (error.status === 422 && error.issues.length) showIssues(form, error.issues, summary);
        else mount(summary, errorBox(error));
      }
    }

    const list = candidates.map((c) => {
      const score = Math.max(0, Math.min(1, c.similarity_score));
      const ed = c.found?.approved?.editable;
      return h("button", {
        type: "button", class: "candidate", "aria-pressed": c.found_report_id === picked ? "true" : "false",
        onclick: () => { picked = c.found_report_id; draw(); },
      },
      h("span", { class: "top" }, h("strong", { class: "plain" }, itemTitle(ed?.description, "Found item")),
        h("span", { style: "font-weight:700" }, score.toFixed(2))),
      h("span", { class: "bar", "aria-hidden": "true" }, h("span", { style: `width:${Math.round(score * 100)}%` })),
      h("span", { class: "small muted" }, ed ? `${ed.event_location || ""} · ${formatDate(ed.event_at)}` : "Details not available"));
    });

    mount(root,
      h("div", {},
        h("a", { href: "#/matches", class: "back" }, icon("back", 16), "Match review"),
        h("h1", { class: "plain", style: "margin-top:8px" }, `Possible matches for ${itemTitle(lostEditable?.description)}`)),
      h("div", { class: "split" },
        h("div", { class: "side", style: "flex:1 1 340px" },
          h("article", { class: "card card-lavender" },
            h("div", { class: "section-head" }, h("h2", {}, "Lost report"), statusChip(lost.status)),
            h("p", { class: "plain", style: "color:var(--on-lavender-2)" }, lostEditable?.description || ""),
            h("dl", { class: "inner kv", style: "margin:0" },
              h("dt", {}, "Last seen"), h("dd", {}, lostEditable?.event_location || ""),
              h("dt", {}, "When"), h("dd", {}, formatDate(lostEditable?.event_at)))),
          h("section", { class: "stack", style: "gap:12px" },
            h("h2", { style: "font-size:18px" }, "Ranked candidates"),
            list.length ? list : emptyState("No likely matches", "Nothing held by security is similar enough yet. Check again after new items are registered."),
            h("p", { class: "small muted" }, "Similarity is a ranking aid, not evidence. Confirm only when the details agree."))),
        current
          ? h("section", { class: "main outline" },
            h("div", { class: "section-head" }, h("h2", {}, "Compare details"),
              current.found ? h("a", { href: `#/reports/${current.found_report_id}`, class: "small" }, "Open found item") : null),
            h("div", { class: "table-wrap" }, h("table", { class: "table compare", style: "min-width:480px" },
              h("thead", {}, h("tr", {},
                h("th", { scope: "col" }, "Attribute"),
                h("th", { scope: "col", class: "lost", style: "width:38%" }, "Lost report"),
                h("th", { scope: "col", class: "found", style: "width:38%" }, "Found item"))),
              h("tbody", {}, ROWS.map(([label, get]) => h("tr", {},
                h("th", { scope: "row" }, label),
                h("td", { class: "lost plain" }, (lostEditable && get(lostEditable)) || "—"),
                h("td", { class: "found plain" }, (foundEditable && get(foundEditable)) || "—")))))),
            comparable ? form : errorBox(
              new Error("The current details of both reports are required. Reload before deciding."),
              { onRetry: render },
            ))
          : null));
  };
  draw();
}
