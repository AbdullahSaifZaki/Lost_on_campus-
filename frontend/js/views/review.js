// Review and approve a draft. Shared by campus users (lost reports) and
// officers (found items). Follows docs/component_contracts.md "Review and approval".
import { api, ApiError } from "../api.js";
import { isOfficer, session } from "../app.js";
import { signIn } from "../auth.js";
import { errorBox, formatDate, fromLocalInput, h, icon, itemTitle, mount, showIssues, spinner, statusChip, text, toLocalInput } from "../ui.js";
import { draftAutosave } from "./draft-autosave.js";
import { steps } from "./report-new.js";

const ATTRS = ["category", "color", "brand", "distinctive_features"];
const LABELS = {
  description: "Description", event_at: "Date and time", event_location: "Location",
  finder_info: "Finder information", category: "Category", color: "Colour", brand: "Brand",
  distinctive_features: "Distinctive features", custody_location: "Custody location", report: "Report",
};
const SENSITIVITY = [["UNCLASSIFIED", "Not classified"], ["CLEARED", "Cleared"], ["SENSITIVE", "Sensitive"]];

// Reviews already returned by create/edit, so opening the page doesn't reprocess.
const cache = new Map();
export function rememberReview(review) {
  cache.set(`${review.report_id}/${review.revision_id}`, review);
}

function sameInstant(a, b) {
  if (!a || !b) return a === b;
  return new Date(a).getTime() === new Date(b).getTime();
}

function sameEditable(a, b) {
  return a.kind === b.kind && a.description === b.description && sameInstant(a.event_at, b.event_at) &&
    a.event_location === b.event_location && (a.finder_info ?? null) === (b.finder_info ?? null) &&
    ATTRS.every((k) => (a.attributes[k] ?? null) === (b.attributes[k] ?? null));
}

export async function reviewView(root, reportId, revisionId) {
  const officer = isOfficer();
  const key = `${reportId}/${revisionId}`;
  const cached = cache.get(key);
  cache.delete(key);
  if (!cached) mount(root, spinner("Loading your draft…"));

  // A review may include suggestions. Read the saved choices from the same
  // version before deciding which attributes are still suggestions.
  let review;
  let classification;
  let baseline;
  async function setReview(next) {
    if (officer || next.requires_save) {
      const { draft } = await api.report(reportId);
      if (draft?.revision_id !== revisionId || draft.edit_version !== next.edit_version) {
        throw new ApiError(409, "This draft changed. Reload to see the current version.");
      }
      classification = draft;
      baseline = draft.editable.attributes;
    } else {
      baseline = next.editable.attributes;
    }
    review = next;
  }
  await setReview(cached ?? await api.review(reportId, revisionId));
  let note = null; // { tone, message }

  const draw = () => {
    const kind = review.editable.kind;
    const canApprove = (kind === "LOST" && !officer) || (kind === "FOUND" && officer);
    const options = session.options || { categories: [], colors: [] };
    const summary = h("div");
    const classificationNote = h("div");
    const fields = {};
    const classificationFields = {};
    const classificationChanged = () => officer && (
      classificationFields.report.value !== classification.sensitivity ||
      (classificationFields.photo?.value ?? null) !== classification.photo_sensitivity
    );
    function requireSavedClassification() {
      if (!classificationChanged()) return true;
      mount(summary, errorBox(new Error("Save the sensitivity settings first.")));
      classificationFields.report.focus();
      return false;
    }

    const select = (name, list, placeholder) => {
      const current = review.editable.attributes[name];
      const values = current && !list.includes(current) ? [current, ...list] : list;
      fields[name] = h("select", { "data-field": name },
        h("option", { value: "" }, placeholder),
        values.map((v) => h("option", { value: v, selected: v === current }, v)));
      return fields[name];
    };
    const input = (name, value, attrs = {}) => (fields[name] = h("input", { type: "text", "data-field": name, value: value ?? "", ...attrs }));
    const suggested = (name) => review.editable.attributes[name] !== null && baseline[name] === null
      ? h("span", { class: "chip chip-suggested" }, "Suggested") : null;
    const flag = (name) => {
      const f = review.flags.find((x) => x.field === name);
      return f ? h("span", { class: "note" }, `"${f.original_value}" isn't a listed ${name === "color" ? "colour" : "category"}. Choose one or leave it empty.`) : null;
    };
    const labelled = (name, control, extra) => h("label", { class: "field" },
      h("span", { class: "label-row" }, LABELS[name], suggested(name)), control, extra);

    fields.description = h("textarea", { rows: 4, maxlength: 5000, "data-field": "description" });
    fields.description.value = review.editable.description ?? "";
    fields.event_at = h("input", { type: "datetime-local", "data-field": "event_at", value: toLocalInput(review.editable.event_at) });
    input("event_location", review.editable.event_location, { maxlength: 256 });
    if (kind === "FOUND") {
      fields.finder_info = h("textarea", { rows: 2, maxlength: 512, "data-field": "finder_info" });
      fields.finder_info.value = review.editable.finder_info ?? "";
    }

    const formEditable = () => ({
      kind,
      description: text(fields.description.value),
      event_at: fromLocalInput(fields.event_at.value),
      event_location: text(fields.event_location.value),
      finder_info: kind === "FOUND" ? text(fields.finder_info.value) : null,
      attributes: Object.fromEntries(ATTRS.map((k) => [k, text(fields[k].value)])),
    });

    // Returns a function that puts the button back, so a failure keeps the form as typed.
    const busy = (button, label) => {
      autosave.cancel();
      const original = button.textContent;
      const controls = root.querySelectorAll("input:enabled, textarea:enabled, select:enabled, button:enabled");
      controls.forEach((control) => { control.disabled = true; });
      button.setAttribute("aria-busy", "true");
      button.textContent = label;
      return () => {
        controls.forEach((control) => { control.disabled = false; });
        button.removeAttribute("aria-busy");
        button.textContent = original;
      };
    };

    async function save(button) {
      const editable = formEditable();
      const restore = busy(button, "Saving…");
      try {
        await setReview(await api.save(reportId, revisionId, { edit_version: review.edit_version, editable }));
        return true;
      } catch (error) {
        restore();
        handle(error);
        return false;
      }
    }

    function handle(error, focus = true) {
      if (error.status === 401) return signIn();
      if (error.status === 422 && error.issues.length) {
        showIssues(form, error.issues, summary, { focus });
      } else if (error.status === 409) {
        mount(summary, h("div", { class: "banner banner-error", role: "alert" }, icon("alert"),
          h("p", {}, error.detail),
          h("button", { type: "button", class: "btn btn-ghost btn-sm", onclick: reload }, "Reload review")));
      } else {
        mount(summary, errorBox(error));
      }
    }

    async function reload(event) {
      const restore = busy(event.currentTarget, "Reloading…");
      try {
        await setReview(await api.review(reportId, revisionId));
        note = null;
        draw();
      } catch (error) {
        restore();
        handle(error);
      }
    }

    async function onSave(event) {
      if (!requireSavedClassification()) return;
      if (await save(event.currentTarget)) {
        note = { tone: "ok", message: review.can_approve ? "Saved." : "Saved. Fix the items listed before approving." };
        draw();
      }
    }

    async function onApprove(event) {
      if (!requireSavedClassification()) return;
      const button = event.currentTarget;
      if (review.requires_save || !sameEditable(formEditable(), review.editable)) {
        if (await save(button)) {
          note = { tone: "ok", message: "Your changes are saved. Check the details, then approve." };
          draw();
        }
        return;
      }
      const restore = busy(button, "Approving…");
      try {
        const approval = await api.approve(reportId, revisionId, { edit_version: review.edit_version, editable: review.editable });
        done(approval);
      } catch (error) {
        restore();
        handle(error);
      }
    }

    async function onRetry(event) {
      if (!requireSavedClassification()) return;
      if (detailsChanged()) {
        mount(summary, errorBox(new Error("Save your edits before retrying suggestions.")));
        return;
      }
      const restore = busy(event.currentTarget, "Retrying…");
      try {
        await setReview(await api.review(reportId, revisionId));
        note = null;
        draw();
      } catch (error) {
        restore();
        handle(error);
      }
    }

    const notices = h("div", { class: "stack" });
    function renderNotices() {
      mount(notices,
        review.processing_error
          ? h("div", { class: "banner", role: "status" },
            h("span", { class: "circle", style: "width:44px;height:44px;background:var(--lavender)", "aria-hidden": "true" }, icon("alert")),
            h("p", {}, h("strong", {}, "Suggestions unavailable. "), "Your draft is saved. Enter details manually or retry."),
            h("button", { type: "button", class: "btn btn-ghost btn-sm", onclick: onRetry }, "Retry suggestions"))
          : null,
        review.requires_save
          ? h("div", { class: "banner banner-ok", role: "status" }, icon("check"),
            h("p", {}, "We filled in some details for you. Check them, then save or approve."))
          : null);
      notices.hidden = !notices.childElementCount;
    }
    const form = h("form", { class: "main", novalidate: true, onsubmit: (e) => e.preventDefault() },
      notices,
      h("section", { class: "outline" },
        h("h2", {}, "Item details"),
        h("div", { class: "grid-2" },
          labelled("category", select("category", options.categories, "Choose a category"), flag("category")),
          labelled("color", select("color", options.colors, "Choose a colour"), flag("color")),
          labelled("brand", input("brand", review.editable.attributes.brand, { maxlength: 128, placeholder: "Leave empty if unknown" })),
          labelled("distinctive_features", input("distinctive_features", review.editable.attributes.distinctive_features, { maxlength: 1000, placeholder: "Stickers, scratches, engraving" })))),
      h("section", { class: "outline" },
        h("h2", {}, "When and where"),
        labelled("description", fields.description),
        h("div", { class: "grid-2" },
          labelled("event_location", fields.event_location),
          labelled("event_at", fields.event_at))),
      kind === "FOUND"
        ? h("section", { class: "private" },
          h("h2", { class: "row" }, icon("lock"), "Finder information"),
          h("p", { class: "hint" }, "Visible to security only. Never used for suggestions or matching."),
          labelled("finder_info", fields.finder_info))
        : null,
      summary);

    const checks = h("ul", { class: "list" });
    const status = h("p", { class: "small", role: "status" }, note?.message || "Draft saved.");
    const hints = h("ul", { class: "list" });
    function renderFeedback() {
      renderNotices();
      const issues = review.issues;
      mount(checks,
        issues.length
          ? issues.map((i) => h("li", { class: "list-item", style: "justify-content:flex-start" },
            h("span", { class: "dot dot-error", "aria-hidden": "true" }),
            h("span", {}, h("strong", { style: "display:block" }, LABELS[i.field] || "Report"),
              h("span", { class: "small muted" }, i.message))))
          : h("li", { class: "list-item", style: "justify-content:flex-start" },
            h("span", { class: "dot dot-ok", "aria-hidden": "true" }),
            h("span", {}, h("strong", { style: "display:block" }, "Ready to approve"),
              h("span", { class: "small muted" }, "Every required detail is filled in."))));
      mount(hints,
        review.suggested_is_sensitive ? h("li", { class: "note" }, "The item itself may be sensitive, such as an ID card or medication.") : null,
        review.suggested_has_sensitive_info ? h("li", { class: "note" }, "The description or photo may show personal information.") : null);
      hints.hidden = !hints.childElementCount;
    }

    const sidebar = h("aside", { class: "side" },
      h("section", { class: "panel" },
        h("h2", {}, canApprove ? "Before you approve" : "Checks"),
        checks, status,
        canApprove
          ? h("div", { class: "stack", style: "gap:10px" },
            h("button", { type: "button", class: "btn btn-dark btn-block", onclick: onApprove }, kind === "FOUND" ? "Approve record" : "Approve report"),
            h("button", { type: "button", class: "btn btn-ghost btn-block", onclick: onSave }, "Save changes"))
          : h("button", { type: "button", class: "btn btn-ghost btn-block", onclick: onSave }, "Save changes")),
      officer ? classificationPanel() : null,
      h("p", { class: "small muted", style: "padding:0 8px" },
        "Edits save automatically. Wait for “Draft saved” before leaving. Approval is always up to you."));

    function classificationPanel() {
      const selectSetting = (id, value) => h("select", { id },
        SENSITIVITY.map(([v, label]) => h("option", { value: v, selected: v === value }, label)));
      const sens = selectSetting("sensitivity", classification.sensitivity);
      const photo = classification.photo_sensitivity === null ? null
        : selectSetting("photo-sensitivity", classification.photo_sensitivity);
      classificationFields.report = sens;
      classificationFields.photo = photo;
      return h("section", { class: "outline" },
        h("h2", { style: "font-size:18px" }, "Sensitivity"),
        h("p", { class: "small muted" }, "Suggestions are hints only. You decide what's cleared for suggestions and matching."),
        hints,
        h("label", { class: "field", for: "sensitivity" }, "Report", sens),
        photo ? h("label", { class: "field", for: "photo-sensitivity" }, "Photo", photo) : null,
        classificationNote,
        h("button", { type: "button", class: "btn btn-ghost", onclick: async (e) => {
          const restore = busy(e.currentTarget, "Saving…");
          try {
            classification = await api.classify(reportId, revisionId, {
              edit_version: review.edit_version,
              sensitivity: sens.value,
              photo_sensitivity: photo?.value ?? "UNCLASSIFIED",
            });
            // Classification only bumps the version. Keep unsaved text in the DOM
            // and avoid running suggestions against an older description.
            review = { ...review, edit_version: classification.edit_version };
            if (detailsChanged()) {
              restore();
              mount(summary);
              mount(classificationNote, h("p", { role: "status" }, "Classification saved. Your item edits still need saving."));
              autosave.schedule();
              return;
            }
            await setReview(await api.review(reportId, revisionId));
            note = { tone: "ok", message: "Classification saved." };
            draw();
          } catch (error) {
            restore();
            handle(error);
          }
        } }, "Save classification"));
    }

    let initial = formEditable();
    const detailsChanged = () => !sameEditable(initial, formEditable());
    const touched = new Set();
    for (const name of ATTRS) {
      fields[name].addEventListener("input", () => {
        touched.add(name);
        fields[name].closest("label").querySelector(".chip-suggested")?.remove();
      });
    }

    // Update feedback in place. Replacing the form would steal focus, reset
    // the caret and discard any edits made while the request was in flight.
    function refresh() {
      for (const name of ATTRS) {
        const field = fields[name];
        const label = field.closest("label");
        const value = review.editable.attributes[name] ?? "";
        if (text(field.value) !== text(value)) field.value = value;
        mount(label.querySelector(".label-row"), LABELS[name], suggested(name));
        label.querySelector(".note")?.remove();
        const warning = flag(name);
        if (warning) label.append(warning);
      }
      initial = formEditable();
      renderFeedback();
      showIssues(form, review.issues, summary, { focus: false });
    }

    async function saveInBackground(current) {
      const editable = formEditable();
      const preserve = touched.size === 0;
      const pending = {};
      for (const name of ATTRS) {
        if (!touched.has(name) && baseline[name] === null && editable.attributes[name] !== null) {
          pending[name] = editable.attributes[name];
          editable.attributes[name] = null;
        }
      }
      const previous = review;
      const previousSensitivity = classification?.sensitivity;
      const next = await api.save(reportId, revisionId, { edit_version: previous.edit_version, editable }, preserve);
      await setReview(next);
      if (!form.isConnected) return;
      if (officer && classificationFields.report.value === previousSensitivity) {
        classificationFields.report.value = classification.sensitivity;
      }
      if (!current()) return;
      if (editable.description === previous.editable.description && Object.keys(pending).length) {
        review = { ...next, requires_save: true, editable: { ...next.editable,
          attributes: { ...next.editable.attributes, ...pending } } };
      }
      mount(classificationNote);
      touched.clear();
      refresh();
    }

    async function reviewInBackground(current) {
      const next = await api.review(reportId, revisionId);
      if (!current()) return;
      if (next.edit_version !== review.edit_version) {
        throw new ApiError(409, "This draft changed. Reload to see the current version.");
      }
      review = next;
      refresh();
    }

    const autosave = draftAutosave({
      form, sidebar, status, classificationChanged, save: saveInBackground,
      review: reviewInBackground, handle: (error) => handle(error, false),
    });
    sidebar.addEventListener("input", () => {
      if (detailsChanged()) autosave.schedule();
      else {
        autosave.cancel();
        status.textContent = classificationChanged() ? "Unsaved sensitivity settings" : "Draft saved.";
      }
    });

    mount(root,
      h("div", { class: "page-head" },
        h("div", {},
          h("a", { href: `#/reports/${reportId}`, class: "back" }, icon("back", 16), "Report page"),
          h("h1", { style: "margin-top:8px" }, kind === "FOUND" ? "Review found item" : canApprove ? "Review your report" : "Review lost report"),
          h("p", {}, "Check every detail. Your edits always win over suggestions.")),
        steps(1)),
      h("div", { class: "split" }, form, sidebar));
    renderFeedback();
    if (review.issues.length) showIssues(form, review.issues, null);
  };

  function done(approval) {
    const found = review.editable.kind === "FOUND";
    mount(root,
      h("div", { class: "page-head" },
        h("h1", {}, found ? "Found item registered" : "Report submitted"),
        steps(2)),
      h("section", { class: `card ${found ? "card-turquoise" : "card-lavender"}`, style: "max-width:640px" },
        h("div", { class: "row" }, statusChip(approval.status)),
        h("h2", { class: "plain" }, itemTitle(review.editable.description)),
        h("p", {}, found
          ? "The item is held by security and becomes available for matching once it's indexed."
          : "Security will compare it with found items. We'll alert you here when there's news."),
        h("p", { class: "small" }, `Approved ${formatDate(approval.approved_at)}`),
        h("div", { class: "row" },
          h("a", { href: `#/reports/${approval.report_id}`, class: "btn btn-dark" }, "View report"),
          h("a", { href: "#/report/new", class: "btn btn-ghost" }, found ? "Register another" : "Report another"))));
  }

  draw();
}
