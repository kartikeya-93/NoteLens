const form = document.querySelector("#scan-form");
const photoInput = document.querySelector("#photo");
const chooseButton = document.querySelector("#choose-photo");
const scanButton = document.querySelector("#scan-photo");
const dropZone = document.querySelector("#drop-zone");
const filename = document.querySelector("#filename");
const status = document.querySelector("#status");
const original = document.querySelector("#original");
const originalPlaceholder = document.querySelector("#original-placeholder");
const cleaned = document.querySelector("#cleaned");
const cleanedPlaceholder = document.querySelector("#cleaned-placeholder");
const download = document.querySelector("#download");

let selectedPhoto = null;
let originalUrl = null;
let scanUrl = null;
let activeScan = null;

function showStatus(message, isError = false) {
  status.textContent = message;
  status.toggleAttribute("data-error", isError);
}

function clearScan() {
  cleaned.hidden = true;
  cleaned.removeAttribute("src");
  cleanedPlaceholder.hidden = false;
  download.hidden = true;
  download.removeAttribute("href");
  if (scanUrl) URL.revokeObjectURL(scanUrl);
  scanUrl = null;
}

function selectPhoto(photo) {
  if (!photo) return;

  activeScan?.abort();
  activeScan = null;
  clearScan();
  showStatus("");

  selectedPhoto = photo;
  filename.textContent = photo.name;
  original.hidden = true;
  originalPlaceholder.hidden = false;
  originalPlaceholder.textContent = "Loading preview…";
  if (originalUrl) URL.revokeObjectURL(originalUrl);
  originalUrl = URL.createObjectURL(photo);
  original.src = originalUrl;
  scanButton.disabled = false;
}

chooseButton.addEventListener("click", () => photoInput.click());
photoInput.addEventListener("change", () => {
  selectPhoto(photoInput.files[0]);
  photoInput.value = "";
});

original.addEventListener("load", () => {
  original.hidden = false;
  originalPlaceholder.hidden = true;
});
original.addEventListener("error", () => {
  original.hidden = true;
  originalPlaceholder.hidden = false;
  originalPlaceholder.textContent = "Preview unavailable. You can still scan this file.";
});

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
  selectPhoto(event.dataTransfer.files[0]);
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!selectedPhoto || activeScan) return;

  const photo = selectedPhoto;
  const controller = new AbortController();
  activeScan = controller;
  const body = new FormData();
  body.append("photo", photo);
  scanButton.disabled = true;
  clearScan();
  showStatus("Scanning photo…");

  try {
    const response = await fetch("/scan", { method: "POST", body, signal: controller.signal });
    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      const message = typeof error.detail === "string" ? error.detail : "The scan failed. Try again.";
      throw new Error(message);
    }

    const png = await response.blob();
    if (activeScan !== controller) return;
    scanUrl = URL.createObjectURL(png);
    cleaned.src = scanUrl;
    cleaned.hidden = false;
    cleanedPlaceholder.hidden = true;
    download.href = scanUrl;
    const stem = photo.name.replace(/\.[^.]+$/, "") || "notelens";
    download.download = `${stem}-clean.png`;
    download.hidden = false;
    showStatus(response.headers.get("X-Page-Detected") === "true"
      ? "Page cropped and straightened."
      : "Full frame cleaned.");
  } catch (error) {
    if (activeScan === controller) showStatus(error.message, true);
  } finally {
    if (activeScan === controller) {
      activeScan = null;
      scanButton.disabled = false;
    }
  }
});
