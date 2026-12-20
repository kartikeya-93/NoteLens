const openImport = document.querySelector("#open-import");
const importDialog = document.querySelector("#import-dialog");
const importForm = document.querySelector("#import-form");
const importFiles = document.querySelector("#import-files");
const importSubject = document.querySelector("#import-subject");
const importTags = document.querySelector("#import-tags");
const importOcr = document.querySelector("#import-ocr");
const importStatus = document.querySelector("#import-status");
const importQueue = document.querySelector("#import-queue");
const closeImport = document.querySelector("#close-import");
const stopImport = document.querySelector("#stop-import");
const startImport = document.querySelector("#start-import");

let importJobs = [];
let importing = false;
let stopRequested = false;

function updateImportControls() {
  const pending = importJobs.some((job) => job.state === "pending");
  const failed = importJobs.some((job) => job.state === "failed");
  importFiles.disabled = importing;
  importSubject.disabled = importing;
  importTags.disabled = importing;
  importOcr.disabled = importing;
  closeImport.disabled = importing;
  stopImport.hidden = !importing;
  stopImport.disabled = stopRequested;
  startImport.disabled = importing || (!pending && !failed);
  if (importing) startImport.textContent = "Importing…";
  else if (pending) startImport.textContent = importJobs.some((job) => job.state !== "pending")
    ? "Continue import" : "Import and save";
  else startImport.textContent = failed ? "Retry failed photos" : "Import and save";
}

openImport.addEventListener("click", () => importDialog.showModal());
closeImport.addEventListener("click", () => importDialog.close());
importDialog.addEventListener("cancel", (event) => {
  if (importing) event.preventDefault();
});

importFiles.addEventListener("change", () => {
  importJobs = Array.from(importFiles.files, (photo) => {
    const row = document.createElement("li");
    const name = document.createElement("strong");
    const result = document.createElement("span");
    name.textContent = photo.name;
    result.textContent = "Ready";
    row.append(name, result);
    const title = photo.name.replace(/\.[^.]+$/, "").trim().slice(0, 160) || "Untitled scan";
    return { id: createPageId(), photo, title, row, result, state: "pending" };
  });
  importQueue.replaceChildren(...importJobs.map((job) => job.row));
  importQueue.hidden = importJobs.length === 0;
  showStatus(importStatus, "");
  updateImportControls();
});

stopImport.addEventListener("click", () => {
  stopRequested = true;
  updateImportControls();
  showStatus(importStatus, "Stopping after the current photo.");
});

async function importPhoto(job, subject, tags, shouldRead) {
  if (job.savedMessage) {
    showStatus(job.result, "Checking saved page…");
    const existing = await fetch(`/pages/${job.id}`, { cache: "no-store" });
    if (existing.ok) {
      job.state = "saved";
      showStatus(job.result, job.savedMessage);
      return;
    }
    if (existing.status !== 404) throw new Error("The page could not be checked. Try again.");
  }

  showStatus(job.result, "Scanning…");
  const { png, headers } = await requestScan(job.photo, null, 0);
  const scanFile = new File([png], "scan.png", { type: "image/png" });
  const body = new FormData();
  body.append("title", job.title);
  body.append("subject", subject);
  body.append("tags", tags);
  body.append("scan", scanFile);
  body.append("original", job.photo);
  let textStatus = "";

  if (shouldRead) {
    showStatus(job.result, "Reading text…");
    const corners = JSON.parse(headers.get("X-Page-Corners") || "null");
    const ocrBody = handwritingBody(job.photo, corners);
    try {
      const response = await upload("/ocr", ocrBody, undefined, "Text recognition failed.");
      const { text } = await response.json();
      body.append("transcript", text);
      textStatus = text.trim() ? "" : " · no text found";
    } catch {
      textStatus = " · text recognition unavailable";
    }
  }

  showStatus(job.result, "Saving…");
  const crop = headers.get("X-Page-Detected") === "true" ? "" : " · full frame";
  job.savedMessage = `Saved${crop}${textStatus}`;
  await upload(`/pages/${job.id}`, body, undefined, "The page could not be saved.", "PUT");
  job.state = "saved";
  showStatus(job.result, job.savedMessage);
}

importForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (importing || startImport.disabled) return;

  const subject = importSubject.value.trim();
  const tags = importTags.value.trim();
  const shouldRead = importOcr.checked;
  importing = true;
  stopRequested = false;
  updateImportControls();
  showStatus(importStatus, "Import in progress.");

  try {
    for (const job of importJobs) {
      if (stopRequested) break;
      if (job.state === "saved") continue;
      try {
        await importPhoto(job, subject, tags, shouldRead);
      } catch (error) {
        job.state = "failed";
        showStatus(job.result, error.message, true);
      }
    }
    const saved = importJobs.filter((job) => job.state === "saved").length;
    const failed = importJobs.filter((job) => job.state === "failed").length;
    const pending = importJobs.length - saved - failed;
    const summary = [`${saved} saved`];
    if (failed) summary.push(`${failed} failed`);
    if (pending) summary.push(`${pending} waiting`);
    showStatus(importStatus, `${summary.join(", ")}.`);
    if (saved) await refreshLibrary();
  } finally {
    importing = false;
    stopRequested = false;
    updateImportControls();
  }
});
