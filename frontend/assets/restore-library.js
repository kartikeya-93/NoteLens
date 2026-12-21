const openRestore = document.querySelector("#open-restore");
const restoreDialog = document.querySelector("#restore-dialog");
const restoreForm = document.querySelector("#restore-form");
const restoreFile = document.querySelector("#restore-file");
const restoreStatus = document.querySelector("#restore-status");
const restoreBackup = document.querySelector("#restore-backup");
const closeRestore = document.querySelector("#close-restore");

openRestore.addEventListener("click", () => {
  restoreForm.reset();
  restoreBackup.disabled = true;
  showStatus(restoreStatus, "");
  restoreDialog.showModal();
});

restoreFile.addEventListener("change", () => {
  restoreBackup.disabled = !restoreFile.files.length;
  showStatus(restoreStatus, "");
});

closeRestore.addEventListener("click", () => restoreDialog.close());
restoreDialog.addEventListener("cancel", (event) => {
  if (closeRestore.disabled) event.preventDefault();
});

restoreForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (restoreBackup.disabled || !restoreFile.files.length) return;

  const file = restoreFile.files[0];
  const body = file.slice(0, file.size, "application/vnd.sqlite3");
  restoreFile.disabled = true;
  restoreBackup.disabled = true;
  closeRestore.disabled = true;
  showStatus(restoreStatus, "Uploading and checking your backup…");

  try {
    const response = await upload("/library/restore", body, undefined, "The backup could not be restored.");
    const { added, skipped } = await response.json();
    showStatus(restoreStatus, `${added} added. ${skipped} already in your library.`);
    restoreForm.reset();
    if (added) await refreshLibrary();
  } catch (error) {
    showStatus(restoreStatus, error.message, true);
  } finally {
    restoreFile.disabled = false;
    closeRestore.disabled = false;
    restoreBackup.disabled = !restoreFile.files.length;
  }
});
