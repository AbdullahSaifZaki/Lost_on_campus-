import { api } from "./api.js";
import { config } from "./config.js";
import { getProfile, initAuth, isConfigured, signIn, signOut } from "./auth.js";
import { h, icon, mount } from "./ui.js";
import { overview } from "./views/overview.js";
import { reportList } from "./views/reports.js";
import { newReport } from "./views/report-new.js";
import { reportDetail } from "./views/report-detail.js";
import { reviewView } from "./views/review.js";
import { matchQueue, matchReview } from "./views/matches.js";
import { collectionList, collectionDetail } from "./views/collections.js";
import { alerts } from "./views/alerts.js";

const root = document.getElementById("app");

export const session = { account: null, profile: { name: "" }, options: null, unread: 0 };
export const isOfficer = () => session.account?.role === "SECURITY_OFFICER";

const NAV = {
  CAMPUS_USER: [
    ["#/", "Overview"],
    ["#/reports", "Your reports"],
    ["#/report/new", "Report a lost item"],
    ["#/alerts", "Alerts"],
  ],
  SECURITY_OFFICER: [
    ["#/", "Overview"],
    ["#/reports", "Found items"],
    ["#/matches", "Match review"],
    ["#/collections", "Collections"],
  ],
};

const ROUTES = [
  [/^#?\/?$/, overview, "#/"],
  [/^#\/reports(?:\/(history))?$/, reportList, "#/reports"],
  [/^#\/report\/new$/, newReport, "#/report/new"],
  [/^#\/reports\/([0-9a-f-]{36})$/, reportDetail, "#/reports"],
  [/^#\/review\/([0-9a-f-]{36})\/([0-9a-f-]{36})$/, reviewView, "#/report/new"],
  [/^#\/matches$/, matchQueue, "#/matches", true],
  [/^#\/matches\/([0-9a-f-]{36})$/, matchReview, "#/matches", true],
  [/^#\/collections$/, collectionList, "#/collections", true],
  [/^#\/collections\/([0-9a-f-]{36})$/, collectionDetail, "#/collections", true],
  [/^#\/alerts$/, alerts, "#/alerts"],
];

function initials(name) {
  const parts = name.replace(/@.*/, "").split(/[\s._-]+/).filter(Boolean);
  return (parts[0]?.[0] || "?").toUpperCase() + (parts[1]?.[0] || "").toUpperCase();
}

function demoBar() {
  const views = [["campus", "Campus user"], ["officer", "Security officer"]];
  return h("aside", { class: "demo-bar", "aria-label": "Shared demo" },
    h("div", { class: "demo-info" },
      h("strong", {}, "Live demo"),
      h("span", {}, "Shared workspace · Use sample data and photos only")),
    h("div", { class: "demo-roles", role: "group", "aria-label": "Choose dashboard" },
      views.map(([view, label]) => {
        const selected = isOfficer() === (view === "officer");
        return h("button", {
          type: "button", "aria-pressed": String(selected),
          onclick: () => {
            if (selected) go("#/");
            else window.location.assign(`?view=${view}#/`);
          },
        }, label);
      })));
}

function header(active) {
  const officer = isOfficer();
  const nav = NAV[session.account.role].map(([href, label]) =>
    h("a", { href, "aria-current": href === active ? "page" : null }, label),
  );
  return h(
    "header",
    { class: "topbar" },
    h("a", { href: "#/", class: "wordmark", "aria-label": "Lost on Campus, overview" },
      "L", h("span", { class: "o1" }, "O"), "ST ", h("span", { class: "o2" }, "O"), "N CAMPUS"),
    h("nav", { class: "nav", "aria-label": "Main" }, nav),
    h(
      "div",
      { class: "account" },
      h("div", { class: "account-name" },
        h("strong", {}, session.profile.name || "Signed in"),
        h("span", {}, officer ? "Security officer" : "Campus user")),
      h("div", { class: "avatar", "aria-hidden": "true", style: `background: var(${officer ? "--turquoise" : "--lavender"})` },
        initials(session.profile.name)),
      h("a", { href: "#/alerts", class: "round-btn", "aria-label": session.unread ? `Alerts, ${session.unread} unread` : "Alerts" },
        icon("bell"), session.unread ? h("span", { class: "badge-dot" }) : null),
      config.demo ? null : h("button", { type: "button", class: "round-btn", "aria-label": "Sign out", title: "Sign out", onclick: () => signOut() },
        icon("user")),
    ),
  );
}

let renderToken = 0;

export async function render() {
  const hash = window.location.hash || "#/";
  const token = ++renderToken;
  let match = null;
  let route = null;
  for (const candidate of ROUTES) {
    match = hash.match(candidate[0]);
    if (match) {
      route = candidate;
      break;
    }
  }
  if (!route || (route[3] && !isOfficer())) {
    window.location.replace("#/");
    return;
  }
  const content = h("main", { id: "main", tabindex: "-1", class: "stack", style: "gap: 36px" });
  mount(root, h("div", { class: "page" }, config.demo ? demoBar() : null, h("div", { class: "shell" }, header(route[2]), content)));
  try {
    await route[1](content, ...match.slice(1));
  } catch (error) {
    if (token !== renderToken) return;
    if (!config.demo && error?.status === 401) return signIn();
    const { errorBox } = await import("./ui.js");
    mount(content, errorBox(error, { onRetry: render }));
  }
  if (token === renderToken && token > 1) content.focus({ preventScroll: true });
}

export async function refreshUnread() {
  try {
    const unread = await api.notifications({ unread_only: true, limit: 100 });
    session.unread = unread.length;
  } catch {
    session.unread = 0;
  }
}

export function go(hash) {
  if (window.location.hash === hash) render();
  else window.location.hash = hash;
}

function standalone(...children) {
  mount(root, h("div", { class: "page" }, h("div", { class: "center-card" },
    h("a", { href: "#/", class: "wordmark" }, "L", h("span", { class: "o1" }, "O"), "ST ", h("span", { class: "o2" }, "O"), "N CAMPUS"),
    ...children)));
}

async function boot() {
  if (!isConfigured()) {
    standalone(h("h1", {}, "Sign-in isn't set up"),
      h("p", { class: "muted" }, config.apiBase === "/api"
        ? "The server is online. Your administrator needs to configure Auth0 before you can sign in."
        : "Add the Auth0 domain, client ID and API audience to frontend/js/config.js."));
    return;
  }
  let signedIn;
  try {
    signedIn = await initAuth();
  } catch (error) {
    standalone(h("h1", {}, "Sign-in is unavailable"),
      h("p", { class: "muted" }, error?.message === "sdk-missing"
        ? "The Auth0 sign-in library is missing from frontend/vendor/."
        : "We couldn't reach the sign-in service. Try again in a moment."),
      h("button", { class: "btn btn-dark", type: "button", onclick: () => window.location.reload() }, "Try again"));
    return;
  }
  if (!signedIn) {
    standalone(h("h1", {}, "Welcome to Lost on Campus"),
      h("p", { class: "muted" }, "Report a lost item, follow its progress and see where to collect it."),
      h("button", { class: "btn btn-dark", type: "button", onclick: () => signIn() }, "Sign in"));
    return;
  }
  try {
    [session.account, session.profile, session.options] = await Promise.all([api.me(), getProfile(), api.options()]);
  } catch (error) {
    if (!config.demo && error?.status === 401) return signIn();
    standalone(h("h1", {}, !config.demo && error?.status === 403 ? "Your account isn't active" : "We can't load your account"),
      h("p", { class: "muted" }, !config.demo && error?.status === 403
        ? "Ask campus security to set up your account, then sign in again."
        : error?.detail || "Please retry."),
      h("div", { class: "row" },
        h("button", { class: "btn btn-dark", type: "button", onclick: () => window.location.reload() }, "Retry"),
        config.demo ? null : h("button", { class: "btn btn-ghost", type: "button", onclick: () => signOut() }, "Sign out")));
    return;
  }
  await refreshUnread();
  window.addEventListener("hashchange", () => {
    window.scrollTo(0, 0);
    render();
  });
  render();
}

boot();
