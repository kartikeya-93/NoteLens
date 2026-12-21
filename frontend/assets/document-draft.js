const openDraft = document.querySelector("#open-draft");
const draftDialog = document.querySelector("#draft-dialog");
const draftList = document.querySelector("#draft-pages");
const draftOptions = document.querySelector("#draft-include-text");
const draftStatus = document.querySelector("#draft-status");
const closeDraft = document.querySelector("#close-draft");
const downloadDraft = document.querySelector("#download-draft");
const draftNextCamera = document.querySelector("#draft-next-camera");
const draftNextPhoto = document.querySelector("#draft-next-photo");
const draftPages = [];
const maxDraftPages = 20;
const maxDraftBytes = 64 * 1024 * 1024;

function renderDraft() {
  openDraft.hidden = draftPages.length === 0;
  openDraft.textContent = `PDF pages (${draftPages.length})`;
  downloadDraft.disabled = draftPages.length === 0 || draftList.inert;
  draftOptions.closest("label").hidden = !draftPages.some((page) => page.text.trim());
  addDraft.textContent = draftPages.some((page) => page.id === pageId) ? "Update PDF page" : "Add to PDF";

  draftList.replaceChildren();
  draftPages.forEach((page, index) => {
    const row = document.createElement("li");
    const thumbnail = document.createElement("img");
    thumbnail.src = page.url;
    thumbnail.alt = "";
    thumbnail.loading = "lazy";
    const label = document.createElement("strong");
    label.textContent = `${index + 1}. ${page.title}`;
    const actions = document.createElement("div");
    actions.className = "scan-actions";

    for (const [text, step] of [["Move up", -1], ["Move down", 1]]) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "read-text";
      button.textContent = text;
      button.dataset.step = step;
      button.setAttribute("aria-label", `${text}: page ${index + 1}`);
      const target = index + step;
      button.disabled = target < 0 || target >= draftPages.length;
      button.addEventListener("click", () => {
        [draftPages[index], draftPages[target]] = [draftPages[target], draftPages[index]];
        renderDraft();
        const moved = draftList.children[target];
        (moved.querySelector(`[data-step="${step}"]:enabled`) || moved.querySelector("button:enabled")).focus();
        showStatus(draftStatus, `Page moved to position ${target + 1}.`);
      });
      actions.append(button);
    }

    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "read-text";
    remove.textContent = "Remove";
    remove.setAttribute("aria-label", `Remove page ${index + 1} from PDF`);
    remove.addEventListener("click", () => {
      URL.revokeObjectURL(page.url);
      draftPages.splice(index, 1);
      renderDraft();
      const next = draftList.children[Math.min(index, draftPages.length - 1)];
      (next?.querySelector("button:enabled") || closeDraft).focus();
      showStatus(draftStatus, draftPages.length ? "Page removed." : "Add a reviewed scan to start a PDF.");
    });
    actions.append(remove);
    row.append(thumbnail, label, actions);
    draftList.append(row);
  });
}

addDraft.addEventListener("click", () => {
  if (activeScan || !scanImage || !pageId || draftList.inert) return;

  const index = draftPages.findIndex((page) => page.id === pageId);
  const remainingBytes = draftPages.reduce((total, page) => total + page.scan.size, 0)
    - (draftPages[index]?.scan.size ?? 0);
  if (index < 0 && draftPages.length >= maxDraftPages) {
    showStatus(draftStatus, "A PDF can hold up to 20 scans. Download it or remove a page.", true);
  } else if (remainingBytes + scanImage.size > maxDraftBytes) {
    showStatus(draftStatus, "Keep the PDF’s scans under 64 MiB in total.", true);
  } else {
    const page = {
      id: pageId, title: pageTitle.value.trim() || "Untitled scan", text: transcriptInput.value,
      scan: scanImage, url: URL.createObjectURL(scanImage),
    };
    if (index >= 0) {
      URL.revokeObjectURL(draftPages[index].url);
      draftPages[index] = page;
    } else {
      draftPages.push(page);
    }
    showStatus(draftStatus, index < 0 ? "Page added to PDF." : "PDF page updated.");
  }
  renderDraft();
  draftDialog.showModal();
});

openDraft.addEventListener("click", () => draftDialog.showModal());
closeDraft.addEventListener("click", () => draftDialog.close());
draftNextCamera.addEventListener("click", () => {
  draftDialog.close();
  document.querySelector("#open-camera").click();
});
draftNextPhoto.addEventListener("click", () => {
  draftDialog.close();
  chooseButton.focus();
  chooseButton.click();
});

downloadDraft.addEventListener("click", async () => {
  if (!draftPages.length || downloadDraft.disabled) return;

  const body = new FormData();
  for (const page of draftPages) {
    body.append("scans", page.scan, "scan.png");
    if (draftOptions.checked) body.append("transcripts", page.text);
  }
  draftList.inert = true;
  addDraft.disabled = true;
  draftOptions.disabled = true;
  downloadDraft.disabled = true;
  showStatus(draftStatus, "Preparing PDF…");
  try {
    const response = await upload(
      `/scan/document.pdf?include_text=${draftOptions.checked}`, body, undefined, "The PDF could not be downloaded.",
    );
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement("a");
    link.href = url;
    link.download = "notelens-document.pdf";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    showStatus(draftStatus, "PDF ready.");
  } catch (error) {
    showStatus(draftStatus, error.message, true);
  } finally {
    draftList.inert = false;
    addDraft.disabled = false;
    draftOptions.disabled = false;
    downloadDraft.disabled = false;
  }
});
