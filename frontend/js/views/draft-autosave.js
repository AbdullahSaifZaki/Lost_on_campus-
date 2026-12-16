import { debounce } from "../debounce.js";

// Writes must be serialized because each one advances edit_version. A slow
// suggestion request, on the other hand, must never hold up the next edit.
export function draftAutosave({ form, sidebar, status, classificationChanged, save, review, handle }) {
  let generation = 0;
  let writing = Promise.resolve(true);
  let needsReview = false;

  function cancel() {
    generation++;
    saveLater.cancel();
    reviewLater.cancel();
  }

  const current = (id) => id === generation && form.isConnected && !classificationChanged();

  const saveLater = debounce(() => {
    const id = generation;
    writing = writing.then(async () => {
      if (!current(id)) return false;
      // Keep the fields editable while preventing competing versioned writes.
      const buttons = [...form.querySelectorAll("button:enabled"), ...sidebar.querySelectorAll("button:enabled")];
      buttons.forEach((button) => { button.disabled = true; });
      status.textContent = "Saving draft…";
      try {
        await save(() => current(id));
        if (current(id)) status.textContent = "Draft saved.";
        return true;
      } catch (error) {
        if (current(id)) {
          status.textContent = "Couldn’t autosave. Your changes are still here.";
          handle(error);
        }
        return false;
      } finally {
        buttons.forEach((button) => { button.disabled = false; });
      }
    });
  }, 800);

  const reviewLater = debounce(async () => {
    const id = generation;
    if (!(await writing) || !current(id)) return;
    status.textContent = "Draft saved. Checking for suggestions…";
    try {
      await review(() => current(id));
      if (!current(id)) return;
      needsReview = false;
      status.textContent = "Draft saved.";
    } catch (error) {
      if (!current(id)) return;
      status.textContent = "Draft saved. Couldn’t refresh suggestions.";
      handle(error);
    }
  }, 1500);

  function schedule() {
    cancel();
    if (classificationChanged()) {
      status.textContent = "Autosave paused. Save the sensitivity settings first.";
      return;
    }
    status.textContent = "Unsaved changes";
    saveLater();
    if (needsReview) reviewLater();
  }

  form.addEventListener("input", (event) => {
    if (event.target.dataset.field === "description") needsReview = true;
    schedule();
  });
  return { cancel, schedule };
}
