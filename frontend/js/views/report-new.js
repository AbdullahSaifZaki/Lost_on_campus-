import { api } from "../api.js";
import { go, isOfficer } from "../app.js";
import { errorBox, fromLocalInput, h, icon, mount, showIssues, text } from "../ui.js";
import { rememberReview } from "./review.js";

let prefill = "";
export function setPrefill(value) {
  prefill = value || "";
}

const PHOTO_TYPES = ["image/jpeg", "image/png", "image/webp"];
const MAX_PHOTO = 10 * 1024 * 1024;

export function steps(current) {
  return h("ol", { class: "steps", "aria-label": "Progress" },
    ["Describe", "Review", "Done"].map((label, i) =>
      h("li", { "aria-current": i === current ? "step" : null }, `${i + 1} ${label}`)));
}

export async function newReport(root) {
  const officer = isOfficer();
  const kind = officer ? "FOUND" : "LOST";
  const summary = h("div");
  const photoName = h("span", { class: "hint", style: "display:block;margin-top:2px" }, "JPEG, PNG or WebP, up to 10 MB");
  const photoInput = h("input", { type: "file", id: "photo", accept: PHOTO_TYPES.join(","), "data-field": "photo" });
  let attempt = null; // { body, key } of the last submission, for safe retries
  let uploaded = null; // { file, photo_id }: original uploads are single-use

  // Preview the chosen photo locally before anything is uploaded.
  const preview = h("div", { class: "stack", style: "gap:10px", "aria-live": "polite" });
  let previewUrl = null;
  function showPreview() {
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    previewUrl = null;
    const file = photoInput.files[0];
    photoName.textContent = file ? file.name : "JPEG, PNG or WebP, up to 10 MB";
    if (!file) return mount(preview);
    if (!PHOTO_TYPES.includes(file.type)) {
      return mount(preview, h("p", { class: "hint", role: "alert" }, "This file type isn't supported. Use a JPEG, PNG or WebP photo."));
    }
    if (file.size > MAX_PHOTO) {
      return mount(preview, h("p", { class: "hint", role: "alert" }, "The photo is larger than 10 MB."));
    }
    previewUrl = URL.createObjectURL(file);
    mount(preview,
      h("img", { class: "photo", src: previewUrl, alt: "Preview of the attached photo", style: "align-self:flex-start" }),
      h("button", { type: "button", class: "btn btn-ghost btn-sm", style: "align-self:flex-start", onclick: () => {
        photoInput.value = "";
        showPreview();
      } }, "Remove photo"));
  }
  photoInput.addEventListener("change", showPreview);

  const description = h("textarea", { rows: 5, maxlength: 5000, "data-field": "description", required: true,
    placeholder: officer ? "Grey over-ear headphones in a black zip case" : "Black backpack with a red keyring, fox sticker on the front pocket" });
  description.value = prefill;
  prefill = "";
  const location = h("input", { type: "text", maxlength: 256, "data-field": "event_location", required: true });
  const when = h("input", { type: "datetime-local", "data-field": "event_at", required: true });
  const custody = officer ? h("input", { type: "text", maxlength: 256, "data-field": "custody_location", required: true, placeholder: "Security office" }) : null;
  const finder = officer ? h("textarea", { rows: 2, maxlength: 512, "data-field": "finder_info", required: true, placeholder: "Who handed it in" }) : null;
  const submit = h("button", { type: "submit", class: "btn btn-dark" }, "Continue to review");

  const form = h("form", { class: "main", novalidate: true, onsubmit: onSubmit },
    h("section", { class: "outline" },
      officer ? h("h2", {}, "Item") : null,
      h("label", { class: "field" }, "Description", description,
        h("span", { class: "hint" }, "Colours, brand and anything distinctive help the most. Leave out phone numbers and ID numbers.")),
      h("div", { class: "grid-2" },
        h("label", { class: "field" }, officer ? "Where it was found" : "Last known location", location),
        h("label", { class: "field" }, officer ? "When it was found" : "Approximate date and time", when),
        officer ? h("label", { class: "field" }, "Custody location", custody) : null),
      h("div", { class: "field" },
        h("span", {}, "Photo ", h("span", { class: "hint" }, "(optional)")),
        h("label", { class: "drop", for: "photo" },
          h("span", { class: "circle", style: "background: var(--lavender)", "aria-hidden": "true" }, icon("upload")),
          h("span", { style: "flex:1 1 200px" }, h("span", {}, "Add a photo of the item"), photoName),
          photoInput),
        preview)),
    officer
      ? h("section", { class: "private" },
        h("h2", { class: "row" }, icon("lock"), "Finder information"),
        h("p", { class: "hint" }, "Visible to security only. Never used for suggestions or matching."),
        h("label", { class: "field" }, "Who handed it in", finder))
      : null,
    summary,
    h("div", { class: "row-end" },
      h("a", { href: "#/", class: "btn btn-ghost" }, "Cancel"),
      submit));

  async function onSubmit(event) {
    event.preventDefault();
    const editable = {
      kind,
      description: text(description.value),
      event_at: fromLocalInput(when.value),
      event_location: text(location.value),
    };
    const local = [];
    if (!editable.description) local.push({ field: "description", message: "Enter a description." });
    if (!editable.event_location) local.push({ field: "event_location", message: officer ? "Enter where it was found." : "Enter where you last had it." });
    if (!editable.event_at) local.push({ field: "event_at", message: "Enter a date and time." });
    const file = photoInput.files[0];
    if (file && !PHOTO_TYPES.includes(file.type)) local.push({ field: "photo", message: "Use a JPEG, PNG or WebP photo." });
    if (file && file.size > MAX_PHOTO) local.push({ field: "photo", message: "The photo is larger than 10 MB." });
    if (officer) {
      editable.finder_info = text(finder.value);
      if (!editable.finder_info) local.push({ field: "finder_info", message: "Enter finder information." });
      if (!text(custody.value)) local.push({ field: "custody_location", message: "Enter the custody location." });
    }
    if (local.length) return showIssues(form, local, summary);
    showIssues(form, [], summary);

    submit.setAttribute("aria-busy", "true");
    submit.disabled = true;
    try {
      if (file && uploaded?.file !== file) {
        submit.textContent = "Uploading photo…";
        uploaded = { file, photo_id: (await api.uploadPhoto(file)).photo_id };
      }
      submit.textContent = "Getting suggestions…";
      const body = { editable };
      if (officer) body.custody_location = text(custody.value);
      if (file) body.photo_id = uploaded.photo_id;
      const serialized = JSON.stringify(body);
      if (!attempt || attempt.body !== serialized) attempt = { body: serialized, key: crypto.randomUUID() };
      const review = await api.createDraft(body, attempt.key);
      rememberReview(review);
      go(`#/review/${review.report_id}/${review.revision_id}`);
    } catch (error) {
      if (error.status === 422 && error.issues.length) showIssues(form, error.issues, summary);
      else mount(summary, errorBox(error));
      if (error.status === 413 || error.status === 415) uploaded = null;
    } finally {
      submit.removeAttribute("aria-busy");
      submit.disabled = false;
      submit.textContent = "Continue to review";
    }
  }

  mount(root,
    h("div", { class: "page-head" },
      h("div", {}, h("h1", {}, officer ? "Register a found item" : "Report a lost item")),
      steps(0)),
    h("div", { class: "split" },
      form,
      officer ? null : h("aside", { class: "side" },
        h("section", { class: "panel" },
          h("h2", {}, "What happens next"),
          h("ol", { class: "list" },
            [["--lavender", "We suggest a category, colour, brand and distinctive features."],
              ["--turquoise", "You correct anything that's wrong and approve."],
              ["--navy", "Security compares it with found items and alerts you here."]]
              .map(([tone, line], i) => h("li", { class: "row", style: "flex-wrap:nowrap;align-items:flex-start" },
                h("span", { class: "circle", style: `width:32px;height:32px;background:var(${tone});${tone === "--navy" ? "color:#fff;" : ""}font-weight:800`, "aria-hidden": "true" }, String(i + 1)),
                h("span", {}, line))))),
        h("section", { class: "panel-navy" },
          h("h2", { class: "row", style: "font-size:18px" }, icon("lock"), "What we use for suggestions"),
          h("p", {}, "Only the description and, if it's cleared, the photo. Your name, contact details and the location and time are never sent.")))));
}
