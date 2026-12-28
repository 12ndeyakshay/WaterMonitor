// Behaviour shared by every page.

// Loading indicator: show a spinner and block double clicks while saving.
function showLoading(form) {
  const button = form.querySelector('button[type="submit"]');
  if (!button) return;
  button.disabled = true;
  button.insertAdjacentHTML(
    "afterbegin",
    '<span class="spinner-border spinner-border-sm me-2" aria-hidden="true"></span>'
  );
}

// Confirmation dialog: any form with data-confirm="question" asks first.
document.addEventListener("submit", (event) => {
  const form = event.target;
  if (!form.dataset.confirm) {
    showLoading(form);
    return;
  }

  event.preventDefault();
  const dialog = document.getElementById("confirm-dialog");
  document.getElementById("confirm-text").textContent = form.dataset.confirm;
  document.getElementById("confirm-yes").onclick = () => {
    bootstrap.Modal.getInstance(dialog).hide();
    showLoading(form);
    form.submit(); // Does not fire the "submit" event, so it asks only once.
  };
  bootstrap.Modal.getOrCreateInstance(dialog).show();
});

// The browser's Back button can restore a page with its spinner still showing.
window.addEventListener("pageshow", (event) => {
  if (event.persisted) window.location.reload();
});
