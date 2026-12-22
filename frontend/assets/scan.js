const scanWorkspace = document.querySelector("#scan-workspace");
const workspaces = new Map([
  ["#home", document.querySelector("#home")],
  ["#scan", scanWorkspace],
  ["#library", document.querySelector("#library")],
  ["#revise", document.querySelector("#revise")],
]);
const workspaceLinks = [...document.querySelectorAll(".site-nav a")];
const scanMode = document.querySelector("#scan-mode");
const multipleMode = document.querySelector("#mode-multiple");
const form = document.querySelector("#scan-form");
const photoInput = document.querySelector("#photo");
const chooseButton = document.querySelector("#choose-photo");
const scanButton = document.querySelector("#scan-photo");
const dropZone = document.querySelector("#drop-zone");
const filename = document.querySelector("#filename");
const status = document.querySelector("#status");
const scanReview = document.querySelector("#scan-review");
const originalCard = document.querySelector("#original-card");
const originalSummary = document.querySelector("#original-summary");
const original = document.querySelector("#original");
const originalOutline = document.querySelector("#original-outline");
const originalPlaceholder = document.querySelector("#original-placeholder");
const cleanedCard = document.querySelector("#cleaned-card");
const cleaned = document.querySelector("#cleaned");
const documentReviewActions = document.querySelector("#document-review-actions");
const chooseNextPhoto = document.querySelector("#choose-next-photo");
const retakePhoto = document.querySelector("#retake-photo");
const downloadSinglePdf = document.querySelector("#download-single-pdf");
const singlePdfOptions = document.querySelector("#single-pdf-options");
const scanAppearanceControl = document.querySelector("#scan-appearance");
const importPhotosButton = document.querySelector("#open-import");
const download = document.querySelector("#download");
const readText = document.querySelector("#read-text");
const transcript = document.querySelector("#transcript");
const ocrStatus = document.querySelector("#ocr-status");
const transcriptInput = document.querySelector("#transcript-input");
const readOriginal = document.querySelector("#read-original");
const readUncleanedCrop = document.querySelector("#read-uncleaned-crop");
const originalOcrStatus = document.querySelector("#original-ocr-status");
const originalReading = document.querySelector("#original-reading");
const originalReadingLabel = document.querySelector("#original-reading-label");
const originalReadingText = document.querySelector("#original-reading-text");
const useOriginalReading = document.querySelector("#use-original-reading");
const downloadText = document.querySelector("#download-text");
const savePage = document.querySelector("#save-page");
const saveShortcut = document.querySelector("#save-shortcut");
const pageTitle = document.querySelector("#page-title");
const pageSubject = document.querySelector("#page-subject");
const pageTags = document.querySelector("#page-tags");
const saveStatus = document.querySelector("#save-status");
const viewLibrary = document.querySelector("#view-library");
const recallSavedScan = document.querySelector("#recall-saved-scan");
const searchLibrary = document.querySelector("#search-library");
const libraryQuery = document.querySelector("#library-query");
const libraryMode = document.querySelector("#library-mode");
const librarySubject = document.querySelector("#library-subject");
const libraryTag = document.querySelector("#library-tag");
const libraryFilters = document.querySelector("#library-filters");
const subjectOptions = document.querySelector("#subject-options");
const tagOptions = document.querySelector("#tag-options");
const pageEditor = document.querySelector("#page-editor");
const libraryStatus = document.querySelector("#library-status");
const libraryPages = document.querySelector("#library-pages");
const exportLibrary = document.querySelector("#export-library");

let selectedPhoto = null;
let selectedPhotoSource = "photo";
let documentPageKey = null;
let photoCaptureId = null;
let replacePhotoOnPick = false;
let openingPhotoPicker = false;
let originalUrl = null;
let scanUrl = null;
let cleanedUrl = null;
let scanImage = null;
let scanThumbnail = null;
let scanOriginalPreview = null;
let scanAppearance = "clean";
let photoCheckpoint = Promise.resolve();
let activeScan = null;
let activeOcr = null;
let activePreview = null;
let triedPreview = false;
let pageId = null;
let activeSearch = null;
let reopenedPage = null;
let activeReopen = null;
const adjustCrop = document.querySelector("#adjust-crop");
const rotateScan = document.querySelector("#rotate-scan");
const cropDialog = document.querySelector("#crop-dialog");
const cropImage = document.querySelector("#crop-image");
const cropPreview = document.querySelector("#crop-preview");
const cropSelection = document.querySelector("#crop-selection");
const cropStatus = document.querySelector("#crop-status");
const cropHandles = [...document.querySelectorAll(".crop-handle")];
const cancelCrop = document.querySelector("#cancel-crop");
const applyCrop = document.querySelector("#apply-crop");
const useFullFrame = document.querySelector("#use-full-frame");
const useDetectedCrop = document.querySelector("#use-detected-crop");
const restoreFullFrame = document.querySelector("#restore-full-frame");
const fullFrameCorners = [[0, 0], [1, 0], [1, 1], [0, 1]];
let scanCorners = null;
let suggestedCorners = null;
let detectedOutline = null;
let cropPoints = [];
let manualCorners = null;
let rotation = 0;

function showWorkspace(event) {
  let hash = window.location.hash.split("/")[0];
  const resumingScan = !hash && (new URLSearchParams(window.location.search).has("rescan") || readScanSession("camera"));
  if (resumingScan) {
    hash = "#scan";
    window.history.replaceState(window.history.state, "", hash);
  }
  const workspace = workspaces.get(hash || "#home") ?? scanWorkspace;
  const changed = workspace.hidden;
  for (const panel of workspaces.values()) {
    panel.hidden = panel !== workspace;
  }
  for (const link of workspaceLinks) {
    if (workspaces.get(link.hash) === workspace) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  if (event && changed) {
    if (window.location.hash === "#save-page" && !savePage.hidden) {
      savePage.focus();
      savePage.scrollIntoView({ block: "start" });
      return;
    }
    workspace.querySelector("h1, h2").focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }
}

window.addEventListener("hashchange", showWorkspace);
showWorkspace();

function syncScanMode() {
  const multiple = multipleMode.checked;
  const hasScan = pageId !== null;
  savePage.hidden = multiple || !hasScan;
  saveShortcut.hidden = multiple || !hasScan;
  scanButton.hidden = !selectedPhoto || (multiple && hasScan);
  importPhotosButton.hidden = multiple;
  documentReviewActions.hidden = !multiple;
  chooseNextPhoto.hidden = !multiple;
  retakePhoto.hidden = !multiple;
  downloadSinglePdf.hidden = multiple;
  singlePdfOptions.hidden = multiple;
  document.dispatchEvent(new Event("notelens:scan-change"));
}

scanMode.addEventListener("change", syncScanMode);
syncScanMode();

function showStatus(element, message, isError = false) {
  element.textContent = message;
  element.toggleAttribute("data-error", isError);
}

function createPageId() {
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();

  // A phone on the local HTTP server can still generate a UUID with getRandomValues.
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

async function upload(path, body, signal, fallbackMessage, method = "POST") {
  const response = await fetch(path, { method, body, signal });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(typeof error.detail === "string" ? error.detail : fallbackMessage);
  }
  return response;
}

function clearScan() {
  cleanedCard.hidden = true;
  cleaned.hidden = true;
  cleaned.removeAttribute("src");
  download.hidden = true;
  download.removeAttribute("href");
  if (scanUrl) URL.revokeObjectURL(scanUrl);
  if (cleanedUrl) URL.revokeObjectURL(cleanedUrl);
  scanUrl = null;
  cleanedUrl = null;
  scanImage = null;
  scanThumbnail = null;
  scanOriginalPreview = null;
  scanAppearance = "clean";
  scanAppearanceControl.value = scanAppearance;
  scanAppearanceControl.disabled = false;
  scanCorners = null;
  suggestedCorners = null;
  detectedOutline = null;
  drawOriginalOutline();
  manualCorners = null;
  rotation = 0;
  rotateScan.hidden = true;
  rotateScan.disabled = false;
  adjustCrop.hidden = true;
  adjustCrop.disabled = false;
  restoreFullFrame.hidden = true;
  restoreFullFrame.disabled = false;
  pageId = null;
  viewLibrary.hidden = true;
  recallSavedScan.hidden = true;
  pageSubject.value = "";
  pageTags.value = "";
  savePage.querySelector("button").disabled = false;
  savePage.querySelector("button").textContent = "Save to library";
  showStatus(saveStatus, "");

  activeOcr?.abort();
  activeOcr = null;
  readText.disabled = false;
  readText.hidden = true;
  transcript.hidden = true;
  transcriptInput.hidden = true;
  transcriptInput.value = "";
  downloadText.hidden = true;
  showStatus(ocrStatus, "");
  readOriginal.disabled = false;
  readUncleanedCrop.disabled = false;
  readUncleanedCrop.hidden = true;
  originalReading.hidden = true;
  originalReadingText.value = "";
  showStatus(originalOcrStatus, "");
  syncScanMode();
}

function usesPageCrop(corners) {
  return corners?.some((point, index) => (
    point[0] !== fullFrameCorners[index][0] || point[1] !== fullFrameCorners[index][1]
  )) ?? false;
}

function showOriginalPhoto(preview) {
  if (originalUrl) URL.revokeObjectURL(originalUrl);
  originalUrl = URL.createObjectURL(preview);
  original.src = originalUrl;
}

function drawOriginalOutline() {
  const applied = usesPageCrop(scanCorners);
  const outline = applied ? scanCorners : suggestedCorners || detectedOutline;
  originalSummary.textContent = outline
    ? (applied ? "Original photo with crop outline" : "Original photo with suggested outline")
    : "Original photo";
  const { clientWidth, clientHeight, naturalWidth, naturalHeight } = original;
  const scale = Math.min(clientWidth / naturalWidth, clientHeight / naturalHeight);
  originalOutline.hidden = !outline || !Number.isFinite(scale) || scale <= 0;
  if (originalOutline.hidden) return;

  const width = naturalWidth * scale;
  const height = naturalHeight * scale;
  const density = Math.min(window.devicePixelRatio || 1, 2);
  originalOutline.style.width = `${width}px`;
  originalOutline.style.height = `${height}px`;
  originalOutline.width = Math.round(width * density);
  originalOutline.height = Math.round(height * density);
  const context = originalOutline.getContext("2d");
  context.scale(density, density);
  const points = outline.map(([x, y]) => [Math.min(width - 3, Math.max(3, x * width)),
    Math.min(height - 3, Math.max(3, y * height))]);
  context.beginPath();
  context.moveTo(...points[0]);
  points.slice(1).forEach((point) => context.lineTo(...point));
  context.closePath();
  context.setLineDash(applied ? [] : [7, 4]);
  context.strokeStyle = "#17243ad9";
  context.lineWidth = 5;
  context.stroke();
  context.strokeStyle = applied ? "#a7d6ff" : "#ffd77c";
  context.lineWidth = 2.5;
  context.stroke();
}

new ResizeObserver(drawOriginalOutline).observe(original);
originalCard.addEventListener("toggle", drawOriginalOutline);

function displayScan({ png, corners, suggestion, originalPreview, cleanedPreview }, automatic = false) {
  scanImage = png;
  scanThumbnail = cleanedPreview || png;
  scanCorners = corners;
  suggestedCorners = suggestion;
  if (automatic) detectedOutline = suggestedCorners || (usesPageCrop(scanCorners) ? scanCorners : null);
  if (scanUrl) URL.revokeObjectURL(scanUrl);
  if (cleanedUrl) URL.revokeObjectURL(cleanedUrl);
  scanUrl = URL.createObjectURL(png);
  cleanedUrl = cleanedPreview ? URL.createObjectURL(cleanedPreview) : null;
  cleaned.src = cleanedUrl || scanUrl;
  cleaned.hidden = false;
  cleanedCard.hidden = false;
  download.href = scanUrl;
  if (originalPreview) {
    scanOriginalPreview = originalPreview;
    activePreview?.abort();
    activePreview = null;
    showOriginalPhoto(originalPreview);
  }
  adjustCrop.hidden = original.hidden;
  adjustCrop.textContent = suggestedCorners ? "Review crop" : "Adjust crop";
  restoreFullFrame.hidden = !usesPageCrop(scanCorners);
  readUncleanedCrop.hidden = restoreFullFrame.hidden;
  originalReading.hidden = true;
  originalReadingText.value = "";
  showStatus(originalOcrStatus, "");
  rotateScan.hidden = false;
  drawOriginalOutline();
}

async function requestScan(photo, corners, angle, signal, previews = false, appearance = "clean") {
  const body = new FormData();
  body.append("photo", photo);
  body.append("rotation", angle);
  if (appearance !== "clean") body.append("appearance", appearance);
  if (previews) body.append("previews", "true");
  if (corners) body.append("corners", JSON.stringify(corners));
  const response = await upload("/scan", body, signal, "The scan failed. Try again.");
  const headers = response.headers;
  const outline = {
    corners: JSON.parse(headers.get("X-Page-Corners") || "null"),
    suggestion: JSON.parse(headers.get("X-Page-Crop-Suggestion") || "null"),
  };
  if (!previews || !headers.get("content-type")?.startsWith("multipart/form-data")) {
    return { png: await response.blob(), headers, ...outline };
  }
  const files = await response.formData();
  const png = files.get("scan");
  const originalPreview = files.get("original");
  const cleanedPreview = files.get("cleaned");
  if (!(png instanceof Blob) || !(originalPreview instanceof Blob) || !(cleanedPreview instanceof Blob)) {
    throw new Error("The scan result was incomplete. Try scanning the photo again.");
  }
  return { png, originalPreview, cleanedPreview, headers, ...outline };
}

function resetPhotoSelection() {
  activeScan?.abort();
  activeScan = null;
  activePreview?.abort();
  activePreview = null;
  triedPreview = false;
  activeReopen?.abort();
  activeReopen = null;
  reopenedPage = null;
  selectedPhoto = null;
  documentPageKey = null;
  photoCaptureId = null;
  photoCheckpoint = Promise.resolve();
  if (originalUrl) URL.revokeObjectURL(originalUrl);
  originalUrl = null;
  original.removeAttribute("src");
  original.hidden = true;
  originalCard.hidden = true;
  filename.textContent = "JPEG, PNG, HEIC or WebP";
  scanButton.disabled = true;
  clearScan();
  showStatus(status, "");
}

function selectPhoto(photo, {
  source = "photo", replace = false, scan = multipleMode.checked, key, capture, checkpoint = true, review, loadPreview = true,
} = {}) {
  if (!photo) return;

  cameraRecoveryNotice.hidden = true;
  const pageKey = key || (replace ? documentPageKey : null) || createPageId();
  resetPhotoSelection();
  selectedPhoto = photo;
  selectedPhotoSource = source;
  documentPageKey = pageKey;
  photoCaptureId = capture ?? createPageId();
  filename.textContent = photo.name;
  originalCard.hidden = false;
  originalCard.open = true;
  original.hidden = true;
  originalPlaceholder.hidden = false;
  originalPlaceholder.textContent = "Loading preview…";
  photoIsCheckpointed = false;
  if (checkpoint) rememberSelectedPhoto();
  scanButton.hidden = false;
  scanButton.disabled = false;
  if (scan) scanSelectedPhoto(review);
  else if (loadPreview) photoCheckpoint.then(() => {
    if (selectedPhoto === photo && !activeScan && !scanImage) loadPhotoPreview();
  });
}

async function openPhotoPicker(replace = false) {
  if (openingPhotoPicker || (!replace && multipleMode.checked && !prepareNextDocumentPage())) return;
  if (multipleMode.checked) {
    openingPhotoPicker = true;
    const ready = await waitForDraftBeforePicker();
    openingPhotoPicker = false;
    if (!ready) return;
  }
  replacePhotoOnPick = replace;
  photoInput.click();
}

chooseButton.addEventListener("click", () => openPhotoPicker());
chooseNextPhoto.addEventListener("click", () => openPhotoPicker());
photoInput.addEventListener("change", () => {
  if (photoInput.files.length) writeScanSession("camera", null);
  selectPhoto(photoInput.files[0], { replace: replacePhotoOnPick });
  photoInput.value = "";
  replacePhotoOnPick = false;
});
photoInput.addEventListener("cancel", () => { replacePhotoOnPick = false; });

original.addEventListener("load", () => {
  original.hidden = false;
  originalPlaceholder.hidden = true;
  adjustCrop.hidden = !scanImage;
  drawOriginalOutline();
});
async function loadPhotoPreview() {
  original.hidden = true;
  originalPlaceholder.hidden = false;
  adjustCrop.hidden = true;
  if (!selectedPhoto || triedPreview) {
    originalPlaceholder.textContent = "Preview unavailable. You can still try scanning this file.";
    return;
  }

  triedPreview = true;
  const controller = new AbortController();
  activePreview = controller;
  originalPlaceholder.textContent = "Preparing preview…";
  const body = new FormData();
  body.append("photo", selectedPhoto);
  try {
    const response = await upload("/preview", body, controller.signal, "Preview unavailable.");
    const preview = await response.blob();
    if (activePreview !== controller) return;
    showOriginalPhoto(preview);
  } catch {
    if (activePreview === controller) {
      originalPlaceholder.textContent = "Preview unavailable. You can still try scanning this file.";
    }
  } finally {
    if (activePreview === controller) activePreview = null;
  }
}

original.addEventListener("error", loadPhotoPreview);

dropZone.addEventListener("dragover", (event) => {
  event.preventDefault();
  dropZone.classList.add("dragging");
});
dropZone.addEventListener("dragleave", (event) => {
  if (!dropZone.contains(event.relatedTarget)) dropZone.classList.remove("dragging");
});
dropZone.addEventListener("drop", (event) => {
  event.preventDefault();
  dropZone.classList.remove("dragging");
  const photo = event.dataTransfer.files[0];
  if (photo && (!multipleMode.checked || prepareNextDocumentPage())) {
    writeScanSession("camera", null);
    selectPhoto(photo);
  }
});

form.addEventListener("submit", (event) => {
  event.preventDefault();
  scanSelectedPhoto();
});

async function scanSelectedPhoto(review) {
  if (!selectedPhoto || activeScan) return;

  const photo = selectedPhoto;
  const prior = pageId ? reviewFields() : reopenedPage && { ...reopenedPage, text: reopenedPage.transcript };
  const appearance = review?.appearance ?? (pageId ? scanAppearance : reopenedPage?.appearance) ?? "clean";
  const controller = new AbortController();
  activeScan = controller;
  scanButton.disabled = true;
  clearScan();
  showStatus(status, "Scanning photo…");

  try {
    await photoCheckpoint;
    if (activeScan !== controller) return;
    const result = await requestScan(photo, review?.corners ?? null, review?.rotation ?? 0, controller.signal, true, appearance);
    if (activeScan !== controller) return;
    displayScan(result, !review?.corners);
    manualCorners = review?.corners ?? null;
    rotation = review?.rotation ?? 0;
    scanAppearance = appearance;
    finishReviewedScan(prior ?? review);
    if (!result.originalPreview && !originalUrl) showOriginalPhoto(photo);
    await checkpointReviewedScan();
    if (activeScan !== controller) return;
    if (review) showStatus(status, "Reviewed page recovered.");
    else if (suggestedCorners) showStatus(status, "Full photo kept. Review the crop to include all your writing.");
    else if (scanCorners) showStatus(status, "Page cropped and straightened.");
    else showStatus(status, "Full photo kept. Use Adjust crop, or retake the photo with all four page corners visible.");
    originalCard.open = window.matchMedia("(min-width: 48rem)").matches;
    if (!scanWorkspace.hidden) scanReview.focus();
  } catch (error) {
    if (activeScan === controller) showStatus(status, error.message, true);
  } finally {
    if (activeScan === controller) {
      activeScan = null;
      scanButton.disabled = false;
    }
  }
}

function finishReviewedScan(fields) {
  pageId = reopenedPage?.id ?? documentPageKey;
  const stem = selectedPhoto.name.replace(/\.[^.]+$/, "") || "notelens";
  download.download = `${stem}-scan.png`;
  download.hidden = false;
  scanAppearanceControl.value = scanAppearance;
  readText.hidden = false;
  pageTitle.value = fields?.title ?? stem.slice(0, 160);
  pageSubject.value = fields?.subject ?? "";
  pageTags.value = fields?.tags ?? "";
  const saveLabel = reopenedPage ? "Update saved page" : "Save to library";
  saveShortcut.textContent = saveLabel;
  savePage.querySelector("button").textContent = saveLabel;
  if (fields?.text || fields?.hasTranscript) {
    transcript.hidden = false;
    showTranscript(fields.text ?? "");
    showStatus(ocrStatus, "Reviewed text loaded.");
  }
  syncScanMode();
}

async function changeScanPresentation(angle, appearance, progress, confirmation) {
  if (activeScan || activeOcr || !scanImage) return;
  const controller = new AbortController();
  activeScan = controller;
  rotateScan.disabled = true;
  scanAppearanceControl.disabled = true;
  showStatus(status, progress);
  try {
    const result = await requestScan(selectedPhoto, scanCorners || fullFrameCorners, angle, controller.signal, true, appearance);
    if (activeScan !== controller) return;
    displayScan({ ...result, corners: scanCorners, suggestion: suggestedCorners });
    rotation = angle;
    scanAppearance = appearance;
    await checkpointReviewedScan();
    if (activeScan !== controller) return;
    showStatus(status, confirmation);
    showStatus(saveStatus, "");
  } catch (error) {
    if (activeScan === controller) showStatus(status, error.message, true);
  } finally {
    if (activeScan === controller) {
      activeScan = null;
      rotateScan.disabled = false;
      scanAppearanceControl.disabled = false;
      scanAppearanceControl.value = scanAppearance;
    }
  }
}

rotateScan.addEventListener("click", () => changeScanPresentation(
  (rotation + 90) % 360, scanAppearance, "Rotating scan…", "Scan rotated right.",
));
scanAppearanceControl.addEventListener("change", () => {
  const appearance = scanAppearanceControl.value;
  if (appearance === scanAppearance) return;
  if (activeScan || activeOcr) {
    scanAppearanceControl.value = scanAppearance;
    return;
  }
  changeScanPresentation(rotation, appearance, "Updating appearance…", "Scan appearance updated.");
});

function drawCrop() {
  const positions = cropPoints.map(([x, y]) => [`${100 * x}%`, `${100 * y}%`]);
  cropSelection.style.clipPath = `polygon(${positions.map((point) => point.join(" ")).join(",")})`;
  cropHandles.forEach((handle, index) => {
    [handle.style.left, handle.style.top] = positions[index];
  });
}

const clampUnit = (value) => Math.min(1, Math.max(0, value));

adjustCrop.addEventListener("click", () => {
  if (activeOcr || activeScan || !originalUrl) return;
  cropPoints = ((usesPageCrop(scanCorners) ? scanCorners : suggestedCorners || detectedOutline) || fullFrameCorners)
    .map((point) => [...point]);
  useDetectedCrop.hidden = !detectedOutline;
  cropPreview.src = originalUrl;
  drawCrop();
  showStatus(cropStatus, suggestedCorners ? "Move the corners to include the entire page before applying the crop." : "");
  cropDialog.showModal();
});

useDetectedCrop.addEventListener("click", () => {
  if (!detectedOutline || activeScan) return;
  cropPoints = detectedOutline.map((point) => [...point]);
  drawCrop();
  showStatus(cropStatus, "Detected outline selected. Check the corners before applying.");
});

cropHandles.forEach((handle, index) => {
  handle.addEventListener("pointerdown", (event) => handle.setPointerCapture(event.pointerId));
  handle.addEventListener("pointermove", (event) => {
    if (!handle.hasPointerCapture(event.pointerId)) return;
    const box = cropImage.getBoundingClientRect();
    cropPoints[index] = [
      clampUnit((event.clientX - box.left) / box.width),
      clampUnit((event.clientY - box.top) / box.height),
    ];
    drawCrop();
  });
  handle.addEventListener("keydown", (event) => {
    const directions = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
    const direction = directions[event.key];
    if (!direction || activeScan) return;
    event.preventDefault();
    const step = event.shiftKey ? 0.02 : 0.005;
    cropPoints[index] = cropPoints[index].map((value, axis) => clampUnit(value + step * direction[axis]));
    drawCrop();
  });
});

cancelCrop.addEventListener("click", () => cropDialog.close());
cropDialog.addEventListener("cancel", (event) => {
  if (activeScan) event.preventDefault();
});

async function applyPageCorners(points, confirmation) {
  if (activeScan || activeOcr || !selectedPhoto) return;
  const message = cropDialog.open ? cropStatus : status;
  const controller = new AbortController();
  activeScan = controller;
  applyCrop.disabled = true;
  cancelCrop.disabled = true;
  useFullFrame.disabled = true;
  useDetectedCrop.disabled = true;
  restoreFullFrame.disabled = true;
  cropHandles.forEach((handle) => { handle.disabled = true; });
  showStatus(message, "Updating scan…");
  try {
    const result = await requestScan(selectedPhoto, points, rotation, controller.signal, true, scanAppearance);
    if (activeScan !== controller) return;
    manualCorners = points;
    displayScan(result);
    await checkpointReviewedScan();
    if (activeScan !== controller) return;
    showStatus(status, confirmation);
    showStatus(saveStatus, "");
    if (cropDialog.open) cropDialog.close();
    else if (!adjustCrop.hidden) adjustCrop.focus();
  } catch (error) {
    if (activeScan === controller) showStatus(message, error.message, true);
  } finally {
    if (activeScan === controller) activeScan = null;
    applyCrop.disabled = false;
    cancelCrop.disabled = false;
    useFullFrame.disabled = false;
    useDetectedCrop.disabled = false;
    restoreFullFrame.disabled = false;
    cropHandles.forEach((handle) => { handle.disabled = false; });
  }
}

applyCrop.addEventListener("click", () => applyPageCorners(cropPoints, "Manual crop applied."));
const restorePhoto = () => applyPageCorners(fullFrameCorners, "Full frame restored.");
useFullFrame.addEventListener("click", restorePhoto);
restoreFullFrame.addEventListener("click", restorePhoto);

function showTranscript(text) {
  transcriptInput.value = text;
  transcriptInput.hidden = false;
  downloadText.hidden = false;
  downloadText.disabled = !text.trim();
  readText.hidden = true;
}

function handwritingBody(photo, corners, rotation = 0) {
  const body = new FormData();
  body.append("photo", photo);
  body.append("rotation", rotation);
  body.append("compare", "true");
  if (usesPageCrop(corners)) body.append("corners", JSON.stringify(corners));
  return body;
}

async function recognizeText(source) {
  if (!scanImage || !selectedPhoto || activeOcr || activeScan) return;

  const fromOriginal = source !== "scan";
  const crop = source === "crop" ? scanCorners : null;
  const sourceName = crop ? "crop without cleanup" : "original photo";
  const controller = new AbortController();
  activeOcr = controller;
  readText.disabled = true;
  readOriginal.disabled = true;
  readUncleanedCrop.disabled = true;
  adjustCrop.disabled = true;
  restoreFullFrame.disabled = true;
  transcript.hidden = false;
  const readingStatus = fromOriginal ? originalOcrStatus : ocrStatus;
  const body = fromOriginal ? new FormData() : handwritingBody(selectedPhoto, scanCorners, rotation);
  if (fromOriginal) {
    originalReading.hidden = true;
    body.append("photo", selectedPhoto);
    body.append("rotation", rotation);
    if (crop) body.append("corners", JSON.stringify(crop));
    showStatus(readingStatus, `Reading the ${sourceName}…`);
  } else {
    showStatus(readingStatus, "Reading text… The first run may take a minute.");
    transcript.scrollIntoView({ block: "nearest" });
  }

  try {
    const response = await upload("/ocr", body, controller.signal, "Text recognition failed. Try again.");
    const { text } = await response.json();
    if (activeOcr !== controller) return;
    if (fromOriginal) {
      originalReadingLabel.textContent = `Text from ${sourceName}`;
      originalReadingText.value = text;
      originalReading.hidden = !text.trim();
      showStatus(readingStatus, text.trim() ? "" : `No text was found in the ${sourceName}.`);
    } else {
      showTranscript(text);
      rememberReviewFields();
      showStatus(readingStatus, text ? "Review and edit the text below." : "You can type a transcript below.");
    }
  } catch (error) {
    if (activeOcr === controller) showStatus(readingStatus, error.message, true);
  } finally {
    if (activeOcr === controller) {
      activeOcr = null;
      readText.disabled = false;
      readOriginal.disabled = false;
      readUncleanedCrop.disabled = false;
      adjustCrop.disabled = false;
      restoreFullFrame.disabled = false;
    }
  }
}

readText.addEventListener("click", () => recognizeText("scan"));
readOriginal.addEventListener("click", () => recognizeText("original"));
readUncleanedCrop.addEventListener("click", () => recognizeText("crop"));
useOriginalReading.addEventListener("click", () => {
  showTranscript(originalReadingText.value);
  rememberReviewFields();
  showStatus(ocrStatus, "Transcript replaced with the alternate reading.");
  showStatus(saveStatus, "");
  transcriptInput.focus();
});

transcriptInput.addEventListener("input", () => {
  downloadText.disabled = !transcriptInput.value.trim();
});

downloadText.addEventListener("click", () => {
  const url = URL.createObjectURL(new Blob([transcriptInput.value], { type: "text/plain;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  const stem = selectedPhoto.name.replace(/\.[^.]+$/, "") || "notelens";
  link.download = `${stem}-transcript.txt`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});

function editPage(page) {
  const editor = pageEditor.content.cloneNode(true);
  const form = editor.querySelector("form");
  const button = form.querySelector("button");
  const message = form.querySelector("p");
  for (const field of ["title", "subject", "tags", "transcript"]) {
    form.elements.namedItem(field).value = page[field] ?? "";
  }
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    button.disabled = true;
    showStatus(message, "Saving changes…");
    try {
      await upload(`/pages/${page.id}`, new FormData(form), undefined, "The changes could not be saved.", "PATCH");
      await refreshLibrary(page.id);
    } catch (error) {
      showStatus(message, error.message, true);
    } finally {
      button.disabled = false;
    }
  });
  return editor;
}

function removePageButton(page) {
  const button = document.createElement("button");
  button.className = "read-text";
  button.type = "button";
  button.textContent = "Remove saved page";
  button.addEventListener("click", async () => {
    if (!window.confirm(`Remove “${page.title}” from the library, including its images, transcript, and linked study cards?`)) return;
    button.disabled = true;
    try {
      const response = await fetch(`/pages/${page.id}`, { method: "DELETE" });
      if (!response.ok) throw new Error("The saved page could not be removed.");
      if (pageId === page.id) {
        viewLibrary.hidden = true;
        recallSavedScan.hidden = true;
        showStatus(saveStatus, "Removed from library.");
      }
      forgetPdfPage(page.id);
      await refreshLibrary();
    } catch (error) {
      showStatus(libraryStatus, error.message, true);
    } finally {
      button.disabled = false;
    }
  });
  return button;
}

async function refreshLibrary(expandedId) {
  activeSearch?.abort();
  const controller = new AbortController();
  activeSearch = controller;
  const query = libraryQuery.value.trim();
  const subject = librarySubject.value.trim();
  const tag = libraryTag.value.trim();
  const params = new URLSearchParams({ q: query, subject, tag, mode: libraryMode.value });
  showStatus(libraryStatus, "Searching…");
  try {
    const [pagesResponse, subjectsResponse, tagsResponse] = await Promise.all([
      fetch(`/pages?${params}`, { signal: controller.signal }),
      fetch("/subjects", { signal: controller.signal }),
      fetch("/tags", { signal: controller.signal }),
    ]);
    if (!pagesResponse.ok || !subjectsResponse.ok || !tagsResponse.ok) {
      const error = await pagesResponse.json().catch(() => ({}));
      throw new Error(typeof error.detail === "string" ? error.detail : "The library could not be loaded.");
    }
    const [pages, subjects, tags] = await Promise.all([pagesResponse.json(), subjectsResponse.json(), tagsResponse.json()]);
    if (activeSearch !== controller) return;
    subjectOptions.replaceChildren(...subjects.map((name) => new Option(name, name)));
    tagOptions.replaceChildren(...tags.map((name) => new Option(name, name)));
    libraryPages.replaceChildren();
    setPdfDownload(exportLibrary, `/library.pdf?${params}`);
    exportLibrary.hidden = pages.length === 0;

    for (const page of pages) {
      const item = document.createElement("li");
      const details = document.createElement("details");
      details.open = page.id === expandedId;
      const title = document.createElement("summary");
      title.textContent = page.title;
      if (page.subject) title.append(` · ${page.subject}`);
      const text = document.createElement("p");
      text.textContent = page.transcript || "No transcript saved.";
      const link = document.createElement("a");
      link.className = "download";
      link.href = `/pages/${page.id}/image`;
      link.target = "_blank";
      link.rel = "noopener";
      const thumbnail = document.createElement("img");
      thumbnail.alt = "";
      thumbnail.decoding = "async";
      const loadThumbnail = () => {
        if (details.open && !thumbnail.hasAttribute("src")) thumbnail.src = `/revision/pages/${page.id}/preview?small=true`;
      };
      details.addEventListener("toggle", loadThumbnail);
      loadThumbnail();
      link.append(thumbnail, "Open scan PNG");
      const reading = document.createElement("div");
      reading.className = "library-page-reading";
      reading.append(link, text);
      const pdf = document.createElement("a");
      pdf.className = "download";
      setPdfDownload(pdf, `/pages/${page.id}/pdf`);
      pdf.setAttribute("download", "");
      pdf.textContent = "Download PDF";
      const exports = document.createElement("div");
      exports.className = "scan-actions";
      const recall = document.createElement("button");
      recall.className = "button button-secondary";
      recall.type = "button";
      recall.textContent = "Hide & Recall";
      recall.addEventListener("click", () => openHideRecall(page));
      exports.append(recall, pdf);
      if (page.original_format) {
        const originalPhoto = document.createElement("a");
        originalPhoto.className = "download";
        originalPhoto.href = `/pages/${page.id}/original`;
        originalPhoto.setAttribute("download", "");
        originalPhoto.textContent = "Download original";
        const rescan = document.createElement("a");
        rescan.className = "download";
        rescan.href = `/?rescan=${encodeURIComponent(page.id)}#scan`;
        rescan.target = "_blank";
        rescan.rel = "noopener";
        rescan.textContent = "Rescan original";
        exports.append(originalPhoto, rescan);
      }
      exports.append(removePageButton(page));
      details.append(title);
      if (page.tags) {
        const tagList = document.createElement("div");
        tagList.className = "page-tags";
        for (const label of page.tags.split(", ")) {
          const button = document.createElement("button");
          button.type = "button";
          button.className = "read-text";
          button.textContent = label;
          button.setAttribute("aria-label", `Filter by tag ${label}`);
          button.addEventListener("click", () => {
            libraryTag.value = label;
            libraryFilters.open = true;
            libraryTag.focus();
            refreshLibrary(page.id);
          });
          tagList.append(button);
        }
        details.append(tagList);
      }
      details.append(reading, exports, editPage(page));
      item.append(pdfPageSelector(page), details);
      libraryPages.append(item);
    }
    renderPdfSelection();

    const emptyMessage = query || subject || tag ? "No matching pages." : "No saved pages yet.";
    showStatus(libraryStatus, pages.length ? "" : emptyMessage);
  } catch (error) {
    if (activeSearch === controller) showStatus(libraryStatus, error.message, true);
  }
}

savePage.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (multipleMode.checked || !scanImage || !pageId || activeScan) return;

  const id = pageId;
  const previous = reopenedPage;
  const submitted = reviewFields();
  const submittedScan = scanImage;
  const button = savePage.querySelector("button");
  const body = new FormData(savePage);
  body.append("scan", scanImage, "scan.png");
  if (previous) body.append("updated_at", previous.updated_at);
  else body.append("original", selectedPhoto);
  body.append("transcript", transcriptInput.value);
  body.append("appearance", scanAppearance);
  button.disabled = true;
  showStatus(saveStatus, "Saving page…");
  try {
    const path = previous ? `/pages/${id}/scan` : `/pages/${id}`;
    const response = await upload(path, body, undefined, "The page could not be saved.", "PUT");
    const saved = previous ? await response.json() : null;
    if (id === pageId) {
      if (saved) reopenedPage.updated_at = saved.updated_at;
      const unchanged = submittedScan === scanImage && JSON.stringify(submitted) === JSON.stringify(reviewFields());
      if (unchanged && !activeScan) await clearReviewedScan();
      else await checkpointReviewedScan();
      if (id !== pageId) return;
      showStatus(saveStatus, unchanged ? "Saved to library." : "Earlier version saved. Save again to include your latest edits.");
      viewLibrary.hidden = false;
      recallSavedScan.hidden = false;
      recallSavedScan.onclick = () => openHideRecall({ id, title: body.get("title"), subject: body.get("subject") });
    }
    await refreshLibrary();
  } catch (error) {
    if (id === pageId) showStatus(saveStatus, error.message, true);
  } finally {
    if (id === pageId) button.disabled = false;
  }
});

searchLibrary.addEventListener("submit", (event) => {
  event.preventDefault();
  refreshLibrary();
});

refreshLibrary();

async function reopenOriginal(id) {
  const controller = new AbortController();
  activeReopen = controller;
  showStatus(status, "Loading saved page…");
  const path = `/pages/${encodeURIComponent(id)}`;
  try {
    const [details, source] = await Promise.all([
      fetch(path, { signal: controller.signal }),
      fetch(`${path}/original`, { signal: controller.signal }),
    ]);
    if (!details.ok || !source.ok) throw new Error("The original photo could not be opened.");
    const [page, blob] = await Promise.all([details.json(), source.blob()]);
    if (activeReopen !== controller) return;
    const extensions = { JPEG: "jpg", HEIF: "heic", PNG: "png", WEBP: "webp" };
    selectPhoto(new File([blob], `${page.title}.${extensions[page.original_format]}`, { type: blob.type }), {
      scan: false, checkpoint: false,
    });
    reopenedPage = page;
    scanSelectedPhoto();
  } catch (error) {
    if (activeReopen === controller) showStatus(status, error.message, true);
  } finally {
    if (activeReopen === controller) activeReopen = null;
  }
}
