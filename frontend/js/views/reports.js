import { api } from "../api.js";
import { isOfficer } from "../app.js";
import { emptyState, errorBox, formatDate, h, icon, itemTitle, mount, spinner, statusChip } from "../ui.js";

const PAGE = 25;

const CAMPUS_TABS = [
  ["active", "Active", { kind: "LOST" }, (r) => r.status !== "RETURNED"],
  ["history", "History", { kind: "LOST", status: "RETURNED" }],
];
const OFFICER_TABS = [
  ["held", "Held by security", { kind: "FOUND", status: "HELD_BY_SECURITY" }],
  ["ready", "Ready for collection", { kind: "FOUND", status: "READY_FOR_COLLECTION" }],
  ["drafts", "Drafts", { kind: "FOUND", status: "DRAFT" }],
  ["returned", "Returned", { kind: "FOUND", status: "RETURNED" }],
];

export async function reportList(root, history) {
  const officer = isOfficer();
  const tabs = officer ? OFFICER_TABS : CAMPUS_TABS;
  let tab = history ? tabs[1] : tabs[0];
  let offset = 0;
  let q = "";

  const results = h("div", { class: "stack" });
  const more = h("div", { class: "row-end" });
  const tabBar = h("div", { class: "segmented", role: "group", "aria-label": "Filter" });
  const search = h("input", { type: "search", id: "report-search", maxlength: 150, placeholder: officer ? "Search found items" : "Search your reports" });

  function drawTabs() {
    mount(tabBar, tabs.map((t) => h("button", {
      type: "button",
      "aria-pressed": t === tab ? "true" : "false",
      onclick: () => { tab = t; drawTabs(); load(true); },
    }, t[1])));
  }

  function rows(list) {
    return h("div", { class: "table-wrap" }, h("table", { class: "table table-stack" },
      h("thead", {}, h("tr", {},
        h("th", { scope: "col", style: "width:40%" }, "Item"),
        h("th", { scope: "col", style: "width:20%" }, officer ? "Found" : "Lost"),
        h("th", { scope: "col", style: "width:22%" }, officer ? "Custody" : "Where"),
        h("th", { scope: "col", style: "width:18%" }, "Status"))),
      h("tbody", {}, list.map((r) => h("tr", {},
        h("th", { scope: "row" }, h("div", { class: "item" },
          h("span", { class: "swatch", "aria-hidden": "true", style: `background: var(${r.kind === "FOUND" ? "--turquoise" : "--lavender"})` }),
          h("a", { href: `#/reports/${r.report_id}` }, itemTitle(r.description)))),
        h("td", {}, formatDate(r.event_at)),
        h("td", {}, officer ? r.custody_location || "" : r.event_location || ""),
        h("td", {}, statusChip(r.status)))))));
  }

  let shown = [];
  async function load(reset) {
    if (reset) {
      offset = 0;
      shown = [];
      mount(results, spinner());
      mount(more);
    }
    try {
      const page = await api.reports({ ...tab[2], q: q || undefined, limit: PAGE, offset });
      offset += page.length;
      shown = shown.concat(tab[3] ? page.filter(tab[3]) : page);
      mount(results, shown.length
        ? rows(shown)
        : q
          ? emptyState("No matches", "Try different words.")
          : officer
            ? emptyState("Nothing here yet", "Found items you register appear here.")
            : emptyState("No reports here", tab[0] === "history" ? "Items you collect appear here." : "Report a lost item to start tracking it.",
              tab[0] === "history" ? null : h("a", { href: "#/report/new", class: "btn btn-dark" }, "Report a lost item")));
      mount(more, page.length === PAGE
        ? h("button", { type: "button", class: "btn btn-ghost", onclick: () => load(false) }, "Load more")
        : null);
    } catch (error) {
      mount(results, errorBox(error, { onRetry: () => load(true) }));
    }
  }

  drawTabs();
  mount(root,
    h("div", { class: "page-head" },
      h("div", {}, h("h1", {}, officer ? "Found items" : "Your reports"),
        h("p", {}, officer ? "Items registered by you, by status." : "Every lost item you've reported.")),
      h("a", { href: "#/report/new", class: "btn btn-dark" }, officer ? "Register found item" : "Report a lost item")),
    h("section", { class: "outline" },
      h("div", { class: "section-head" },
        tabBar,
        h("form", { class: "row", role: "search", onsubmit: (e) => { e.preventDefault(); q = search.value.trim(); load(true); } },
          h("label", { class: "sr-only", for: "report-search" }, "Search"),
          h("div", { class: "field", style: "min-width:min(280px,100%)" }, search),
          h("button", { type: "submit", class: "btn btn-quiet btn-sm", "aria-label": "Search" }, icon("search", 18)))),
      results,
      more));
  await load(true);
}
