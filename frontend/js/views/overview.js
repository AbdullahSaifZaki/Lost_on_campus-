import { api } from "../api.js";
import { go, isOfficer } from "../app.js";
import { emptyState, formatDate, h, icon, itemTitle, mount, spinner, statusChip } from "../ui.js";
import { setPrefill } from "./report-new.js";

const count = (list) => (list.length >= 100 ? "100+" : String(list.length));

function statusCard(tone, title, sub, number, inner) {
  return h("article", { class: `card card-${tone}` },
    h("div", {}, h("h2", {}, title), h("p", { class: "sub" }, sub)),
    h("div", { class: "big-number" }, number),
    inner);
}

function reportsTable(rows, { officer }) {
  return h("div", { class: "table-wrap" },
    h("table", { class: "table table-stack" },
      h("thead", {}, h("tr", {},
        h("th", { scope: "col", style: "width:38%" }, officer ? "Lost report" : "Item"),
        h("th", { scope: "col", style: "width:20%" }, "When"),
        h("th", { scope: "col", style: "width:22%" }, "Where"),
        h("th", { scope: "col", style: "width:20%" }, officer ? "Matching" : "Status"))),
      h("tbody", {}, rows.map((r) => h("tr", {},
        h("th", { scope: "row" }, h("div", { class: "item" },
          h("span", { class: "swatch", "aria-hidden": "true", style: `background: var(${r.kind === "FOUND" ? "--turquoise" : "--lavender"})` }),
          h("a", { href: `#/reports/${r.report_id}` }, itemTitle(r.description)))),
        h("td", {}, formatDate(r.event_at)),
        h("td", {}, r.event_location || ""),
        h("td", {}, officer
          ? (r.embedding_status === "READY"
            ? h("a", { href: `#/matches/${r.report_id}`, class: "btn btn-dark btn-sm" }, "Review matches")
            : h("span", { class: "chip chip-draft" }, r.embedding_status === "FAILED" ? "Indexing failed" : "Not ready yet"))
          : statusChip(r.status)))))));
}

async function campus(root) {
  const [found, pending, latest, notes] = await Promise.all([
    api.reports({ kind: "LOST", status: "FOUND", limit: 100 }),
    api.reports({ kind: "LOST", status: "PENDING", limit: 100 }),
    api.reports({ kind: "LOST", limit: 5 }),
    api.notifications({ limit: 3 }),
  ]);
  const nextFound = found[0];
  const nextPending = pending[0];
  const description = h("textarea", { id: "quick-description", rows: 3, placeholder: "Black backpack with a red keyring, left in the library" });

  mount(root,
    h("div", { class: "split" },
      h("section", { class: "main" },
        h("div", { class: "page-head" },
          h("div", {}, h("h1", {}, "Your reports"), h("p", {}, "Track lost items and see where to collect them.")),
          h("a", { href: "#/reports/history", class: "btn btn-ghost" }, "Report history")),
        h("div", { class: "grid-cards" },
          statusCard("turquoise", "Found", "Ready for you to collect", count(found),
            nextFound
              ? h("a", { class: "inner", href: `#/reports/${nextFound.report_id}` },
                h("span", {}, h("span", { class: "label" }, "Collect at"),
                  h("strong", {}, nextFound.collection_location || "Security office"),
                  h("span", { class: "small muted" }, itemTitle(nextFound.description))),
                icon("arrow"))
              : h("div", { class: "inner" }, h("span", { class: "small muted" }, "Nothing to collect right now."))),
          statusCard("lavender", "Pending", "We're looking for a match", count(pending),
            nextPending
              ? h("a", { class: "inner", href: `#/reports/${nextPending.report_id}` },
                h("span", {}, h("span", { class: "label" }, "Latest"),
                  h("strong", {}, itemTitle(nextPending.description)),
                  h("span", { class: "small muted" }, `Reported ${formatDate(nextPending.created_at)}`)),
                icon("arrow"))
              : h("div", { class: "inner" }, h("span", { class: "small muted" }, "No open reports.")))),
        h("p", { class: "small muted" }, "Returned items move to your report history.")),
      h("aside", { class: "side panel" },
        h("h2", {}, "Lost something?"),
        h("p", { class: "muted" }, "Describe it in your own words. We'll suggest the details and you approve them before anything is registered."),
        h("label", { class: "field", for: "quick-description" }, "What did you lose?", description),
        h("div", { class: "row-end" },
          h("button", { class: "btn btn-dark", type: "button", onclick: () => { setPrefill(description.value); go("#/report/new"); } }, "Start report")),
        h("p", { class: "row small muted", style: "flex-wrap:nowrap;align-items:flex-start" }, icon("lock", 18), "Your contact details are never used for suggestions."))),
    h("div", { class: "split" },
      h("section", { class: "main outline" },
        h("div", { class: "section-head" }, h("h2", {}, "Latest activity"),
          h("a", { href: "#/reports", class: "btn btn-quiet btn-sm" }, "View all")),
        latest.length
          ? reportsTable(latest, { officer: false })
          : emptyState("Start your first report", "Your lost-item reports will appear here.")),
      h("aside", { class: "side panel" },
        h("div", { class: "section-head" }, h("h2", {}, "Alerts"), h("a", { href: "#/alerts", class: "small" }, "View all")),
        notes.length
          ? h("ul", { class: "list" }, notes.map((n) => h("li", { class: "list-item", style: "justify-content:flex-start" },
            h("span", { class: `dot ${n.is_read ? "dot-quiet" : "dot-ok"}`, "aria-hidden": "true" }),
            h("span", {}, h("strong", { class: "plain" }, n.message),
              h("span", { class: "small muted", style: "display:block" }, `Collect at ${n.collection_location} · ${formatDate(n.created_at)}`)))))
          : h("p", { class: "muted" }, "No alerts yet. We'll tell you here when an item is found."))));
}

async function officer(root) {
  const [lost, held, ready, drafts, collections] = await Promise.all([
    api.reports({ kind: "LOST", status: "PENDING", limit: 100 }),
    api.reports({ kind: "FOUND", status: "HELD_BY_SECURITY", limit: 100 }),
    api.reports({ kind: "FOUND", status: "READY_FOR_COLLECTION", limit: 100 }),
    api.reports({ kind: "FOUND", status: "DRAFT", limit: 100 }),
    api.matches({ decision: "CONFIRMED", limit: 100 }),
  ]);
  const waiting = collections.filter((m) => !m.returned_at).slice(0, 4);
  const cardLink = (href, label) => h("a", { class: "inner", href }, h("strong", {}, label), icon("arrow"));

  mount(root,
    h("div", { class: "split" },
      h("section", { class: "main" },
        h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "Security desk"),
          h("p", {}, new Intl.DateTimeFormat(undefined, { weekday: "long", month: "long", day: "numeric" }).format(new Date())))),
        h("div", { class: "grid-cards", style: "grid-template-columns:repeat(auto-fit,minmax(min(220px,100%),1fr))" },
          statusCard("lavender", "Lost reports", "Pending, assigned to you", count(lost), cardLink("#/matches", "Review matches")),
          statusCard("turquoise", "Held by security", "Found items in custody", count(held), cardLink("#/reports", "View found items")),
          statusCard("navy", "Ready for collection", "Match confirmed", count(ready), cardLink("#/collections", "Open collections")))),
      h("aside", { class: "side panel" },
        h("h2", {}, "Register a found item"),
        h("p", { class: "muted" }, "Start when an item is handed in at the desk. Finder information stays private."),
        h("a", { href: "#/report/new", class: "btn btn-dark" }, "Register found item"),
        drafts.length
          ? h("a", { class: "inner", href: `#/reports/${drafts[0].report_id}` },
            h("span", {}, h("strong", {}, drafts.length === 1 ? "1 draft" : `${count(drafts)} drafts`),
              h("span", { class: "small muted" }, "Waiting for your approval")), icon("arrow"))
          : null)),
    h("div", { class: "split" },
      h("section", { class: "main outline" },
        h("div", { class: "section-head" }, h("h2", {}, "Match review queue"),
          h("a", { href: "#/matches", class: "btn btn-quiet btn-sm" }, "View all")),
        lost.length
          ? reportsTable(lost.slice(0, 5), { officer: true })
          : emptyState("No lost reports to review", "Pending lost reports assigned to you will appear here.")),
      h("aside", { class: "side panel" },
        h("h2", {}, "Waiting for collection"),
        waiting.length
          ? h("ul", { class: "list" }, waiting.map((m) => h("li", {},
            h("a", { class: "list-item", href: `#/collections/${m.match_id}`, style: "text-decoration:none" },
              h("span", {}, h("strong", {}, m.collection_location || "Collection"),
                h("span", { class: "small muted", style: "display:block" }, `Confirmed ${formatDate(m.reviewed_at)}`)),
              h("span", { class: "chip chip-ready" }, "Ready")))))
          : h("p", { class: "muted" }, "No collections waiting."))));
}

export async function overview(root) {
  mount(root, spinner());
  await (isOfficer() ? officer(root) : campus(root));
}
