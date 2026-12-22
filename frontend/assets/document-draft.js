const openDraft = document.querySelector("#open-draft");
const draftDialog = document.querySelector("#draft-dialog");
const draftList = document.querySelector("#draft-pages");
const draftOptions = document.querySelector("#draft-include-text");
const draftCompact = document.querySelector("#draft-compact");
const draftName = document.querySelector("#draft-name");
const singlePdfCompact = document.querySelector("#single-pdf-compact");
const draftStatus = document.querySelector("#draft-status");
const closeDraft = document.querySelector("#close-draft");
const downloadDraft = document.querySelector("#download-draft");
const finishDocument = document.querySelector("#finish-document");
const newDraft = document.querySelector("#new-draft");
const cleanedTitle = document.querySelector("#cleaned-title");
const draftPages = [];
const maxDraftPages = 20;
const maxDraftBytes = 64 * 1024 * 1024;
let excludedPhoto = null;
let draftCheckpoint = Promise.resolve();

draftName.value = readScanSession("draft-name") ?? "";
draftName.addEventListener("input", () => writeScanSession("draft-name", draftName.value));
draftOptions.checked = readScanSession("draft-text") ?? true;
draftCompact.checked = readScanSession("draft-compact") ?? false;
draftOptions.addEventListener("change", () => writeScanSession("draft-text", draftOptions.checked));
draftCompact.addEventListener("change", () => writeScanSession("draft-compact", draftCompact.checked));

function currentDocumentPageNumber() {
  const index = draftPages.findIndex((page) => page.key === documentPageKey);
  return index < 0 ? draftPages.length + 1 : index + 1;
}

function syncDraftControls() {
  if (excludedPhoto !== selectedPhoto) excludedPhoto = null;
  openDraft.hidden = !multipleMode.checked || draftPages.length === 0;
  openDraft.textContent = `PDF pages (${draftPages.length})`;
  cleanedTitle.textContent = multipleMode.checked ? `Review page ${currentDocumentPageNumber()}` : "Cleaned scan";
  downloadDraft.disabled = draftPages.length === 0 || draftList.inert;
  draftOptions.closest("label").hidden = !draftPages.some((page) => page.text.trim());
}

document.addEventListener("notelens:scan-change", syncDraftControls);
syncDraftControls();

function renderDraft(checkpoint = true) {
  syncDraftControls();
  if (checkpoint) {
    const pages = draftPages.map(({ url, ...page }) => page);
    draftCheckpoint = writeScanRecovery("pdf", pages.length ? pages : null);
  }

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
        newDraft.hidden = true;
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
      if (page.key === documentPageKey) excludedPhoto = selectedPhoto;
      draftPages.splice(index, 1);
      newDraft.hidden = true;
      renderDraft();
      const next = draftList.children[Math.min(index, draftPages.length - 1)];
      (next?.querySelector("button:enabled") || closeDraft).focus();
      showStatus(draftStatus, draftPages.length ? "Page removed." : "Scan another page to start a PDF.");
    });
    actions.append(remove);
    row.append(thumbnail, label, actions);
    draftList.append(row);
  });
}

function restoreScanPdf(pages) {
  draftPages.push(...pages.map((page) => ({
    ...page, url: URL.createObjectURL(page.thumbnail || page.scan),
  })));
  renderDraft(false);
}

function currentScan() {
  return {
    key: documentPageKey,
    capture: photoCaptureId,
    title: pageTitle.value.trim() || "Untitled scan",
    text: transcriptInput.value,
    scan: scanImage,
    thumbnail: scanThumbnail,
    corners: manualCorners,
    rotation,
    appearance: scanAppearance,
  };
}

function queueCurrentScan() {
  if (activeScan || activeOcr || draftList.inert) {
    showStatus(status, "Wait for the current operation to finish.");
    return false;
  }
  if (!scanImage || !documentPageKey || excludedPhoto === selectedPhoto) return true;

  const index = draftPages.findIndex((page) => page.key === documentPageKey);
  const previous = draftPages[index];
  const page = currentScan();
  if (previous?.scan === page.scan && previous.text === page.text && previous.title === page.title) return true;
  const remainingBytes = draftPages.reduce((total, page) => total + page.scan.size, 0)
    - (previous?.scan.size ?? 0);
  if (index < 0 && draftPages.length >= maxDraftPages) {
    showStatus(status, "This PDF already has 20 pages. Open PDF pages to finish it.", true);
    return false;
  }
  if (remainingBytes + scanImage.size > maxDraftBytes) {
    showStatus(status, "This page would put the PDF over 64 MiB. Open PDF pages or retake the photo.", true);
    return false;
  }
  page.url = URL.createObjectURL(page.thumbnail);
  if (previous) {
    URL.revokeObjectURL(previous.url);
    draftPages[index] = page;
  } else {
    draftPages.push(page);
  }
  newDraft.hidden = true;
  showStatus(draftStatus, "");
  renderDraft();
  return true;
}

function prepareNextDocumentPage() {
  if (!queueCurrentScan()) return false;
  if (draftPages.length < maxDraftPages) return true;
  showStatus(draftStatus, "This PDF has 20 pages and is ready to download.");
  draftDialog.showModal();
  return false;
}

async function waitForDraftBeforePicker() {
  await draftCheckpoint;
  if (navigator.userActivation?.isActive === false) {
    showStatus(status, "Your pages are ready. Tap the camera or photo button again.");
    return false;
  }
  return true;
}

finishDocument.addEventListener("click", () => {
  if (queueCurrentScan()) draftDialog.showModal();
});

openDraft.addEventListener("click", () => draftDialog.showModal());
closeDraft.addEventListener("click", () => draftDialog.close());
newDraft.addEventListener("click", () => {
  draftPages.forEach((page) => URL.revokeObjectURL(page.url));
  draftPages.length = 0;
  newDraft.hidden = true;
  showStatus(draftStatus, "");
  draftDialog.close();
  draftName.value = "";
  writeScanSession("draft-name", null);
  clearReviewedScan();
  resetPhotoSelection();
  renderDraft();
  document.querySelector("#open-camera").focus();
});

function pdfFileName(title, fallback) {
  const stem = title.trim().replace(/\.pdf$/i, "").replace(/[\\/:*?"<>|]/g, "-").trim();
  return `${stem || fallback}.pdf`;
}

async function downloadScanPdf(pages, { includeText, compact, name }) {
  const body = new FormData();
  for (const page of pages) {
    body.append("scans", page.scan, "scan.png");
    if (includeText) body.append("transcripts", page.text);
  }
  const response = await upload(
    `/scan/document.pdf?include_text=${includeText}&compact=${compact}`, body, undefined, "The PDF could not be downloaded.",
  );
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

downloadDraft.addEventListener("click", async () => {
  if (!draftPages.length || downloadDraft.disabled) return;

  draftList.inert = true;
  draftOptions.disabled = true;
  draftCompact.disabled = true;
  draftName.disabled = true;
  downloadDraft.disabled = true;
  newDraft.disabled = true;
  showStatus(draftStatus, "Preparing PDF…");
  try {
    await downloadScanPdf(draftPages, {
      includeText: draftOptions.checked, compact: draftCompact.checked, name: pdfFileName(draftName.value, "notelens-document"),
    });
    newDraft.hidden = false;
    showStatus(draftStatus, "PDF ready.");
  } catch (error) {
    showStatus(draftStatus, error.message, true);
  } finally {
    draftList.inert = false;
    draftOptions.disabled = false;
    draftCompact.disabled = false;
    draftName.disabled = false;
    downloadDraft.disabled = false;
    newDraft.disabled = false;
  }
});

downloadSinglePdf.addEventListener("click", async () => {
  if (activeScan || activeOcr || !scanImage) return;
  const page = currentScan();
  downloadSinglePdf.disabled = true;
  try {
    await downloadScanPdf([page], {
      includeText: Boolean(page.text.trim()), compact: singlePdfCompact.checked, name: pdfFileName(page.title, "notelens-page"),
    });
    if (page.scan === scanImage) showStatus(status, "PDF ready.");
  } catch (error) {
    if (page.scan === scanImage) showStatus(status, error.message, true);
  } finally {
    downloadSinglePdf.disabled = false;
  }
});
