const recoveryStore = "drafts";
const recoveryLifetime = 24 * 60 * 60 * 1000;
const cameraRecoveryNotice = document.querySelector("#camera-recovery");
let recoveryDatabase;
let photoIsCheckpointed = false;

function readScanSession(key) {
  try {
    return JSON.parse(sessionStorage.getItem(`notelens-${key}`));
  } catch {
    return null;
  }
}

function writeScanSession(key, value) {
  try {
    if (value === null) sessionStorage.removeItem(`notelens-${key}`);
    else sessionStorage.setItem(`notelens-${key}`, JSON.stringify(value));
    return true;
  } catch {
    return false;
  }
}

function openScanRecovery() {
  if (!recoveryDatabase) {
    recoveryDatabase = new Promise((resolve) => {
      try {
        const request = indexedDB.open("notelens-scan-recovery", 1);
        request.onupgradeneeded = () => {
          request.result.createObjectStore(recoveryStore).createIndex("expires", "expires");
        };
        request.onsuccess = () => {
          const db = request.result;
          const store = db.transaction(recoveryStore, "readwrite").objectStore(recoveryStore);
          const expired = store.index("expires").openKeyCursor(IDBKeyRange.upperBound(Date.now()));
          expired.onsuccess = () => {
            const cursor = expired.result;
            if (cursor) {
              store.delete(cursor.primaryKey);
              cursor.continue();
            }
          };
          resolve(db);
        };
        request.onerror = request.onblocked = () => resolve(null);
      } catch {
        resolve(null);
      }
    });
  }
  return recoveryDatabase;
}

async function accessScanRecovery(section, mode, action) {
  let tab = readScanSession("tab");
  if (!tab) {
    tab = createPageId();
    if (!writeScanSession("tab", tab)) return null;
  }
  const db = await openScanRecovery();
  if (!db) return null;
  return new Promise((resolve) => {
    try {
      const transaction = db.transaction(recoveryStore, mode);
      const request = action(transaction.objectStore(recoveryStore), `${tab}/${section}`);
      transaction.oncomplete = () => resolve(request.result);
      transaction.onabort = transaction.onerror = () => resolve(null);
    } catch {
      resolve(null);
    }
  });
}

async function readScanRecovery(section) {
  const record = await accessScanRecovery(section, "readonly", (store, key) => store.get(key));
  return record?.expires > Date.now() ? record.value : null;
}

function writeScanRecovery(section, value) {
  return accessScanRecovery(section, "readwrite", (store, key) => (
    value === null ? store.delete(key) : store.put({ expires: Date.now() + recoveryLifetime, value }, key)
  ));
}

function rememberSelectedPhoto() {
  const key = documentPageKey;
  const capture = photoCaptureId;
  const record = selectedPhoto?.size <= 20 * 1024 * 1024 ? { photo: selectedPhoto, source: selectedPhotoSource, key, capture } : null;
  photoIsCheckpointed = !!record;
  photoCheckpoint = writeScanRecovery("photo", record).then((stored) => {
    if (photoCaptureId === capture && !stored) photoIsCheckpointed = false;
    return !!stored && !!record;
  });
}

function reviewFields() {
  return {
    key: documentPageKey, capture: photoCaptureId, title: pageTitle.value, subject: pageSubject.value, tags: pageTags.value,
    text: transcriptInput.value, hasTranscript: !transcriptInput.hidden,
  };
}

function checkpointReviewedScan() {
  if (!scanImage || !selectedPhoto || !documentPageKey) return Promise.resolve();
  if (!photoIsCheckpointed) rememberSelectedPhoto();
  writeScanSession("review-fields", reviewFields());
  const reviewed = writeScanRecovery("review", {
    key: documentPageKey, capture: photoCaptureId,
    png: scanImage, cleanedPreview: scanThumbnail, originalPreview: scanOriginalPreview,
    corners: scanCorners, suggestion: suggestedCorners, manualCorners, detectedOutline, rotation, appearance: scanAppearance,
    reopened: reopenedPage ? { id: reopenedPage.id, updated_at: reopenedPage.updated_at, appearance: scanAppearance } : null,
  });
  return Promise.all([photoCheckpoint, reviewed]);
}

function rememberReviewFields() {
  if (!scanImage) return;
  if (photoIsCheckpointed) writeScanSession("review-fields", reviewFields());
  else checkpointReviewedScan();
}

function clearReviewedScan() {
  photoIsCheckpointed = false;
  writeScanSession("review-fields", null);
  return Promise.all([writeScanRecovery("photo", null), writeScanRecovery("review", null)]);
}

function restoreReviewedScan(photo, review) {
  selectPhoto(photo.photo, { key: photo.key, capture: photo.capture, source: photo.source,
    scan: false, checkpoint: false, loadPreview: false });
  photoIsCheckpointed = true;
  reopenedPage = review.reopened;
  displayScan(review);
  manualCorners = review.manualCorners;
  detectedOutline = review.detectedOutline;
  rotation = review.rotation;
  scanAppearance = review.appearance;
  const fields = readScanSession("review-fields");
  finishReviewedScan(fields?.capture === photo.capture ? fields : undefined);
  if (!review.originalPreview) showOriginalPhoto(photo.photo);
  originalCard.open = window.matchMedia("(min-width: 48rem)").matches;
  showStatus(status, "Reviewed page recovered.");
}

document.addEventListener("DOMContentLoaded", async () => {
  scanMode.addEventListener("change", () => writeScanSession("multiple", multipleMode.checked));
  for (const field of [pageTitle, pageSubject, pageTags, transcriptInput]) {
    field.addEventListener("input", rememberReviewFields);
  }
  const rescan = new URLSearchParams(window.location.search).get("rescan");
  if (!rescan && readScanSession("multiple") === true) {
    multipleMode.checked = true;
    syncScanMode();
  }
  const [photo, pdf, review] = await Promise.all([readScanRecovery("photo"), readScanRecovery("pdf"), readScanRecovery("review")]);
  const hasReview = photo?.capture && review?.capture === photo.capture && review.png instanceof Blob;
  if (rescan) {
    if (hasReview && review.reopened?.id === rescan && !selectedPhoto) restoreReviewedScan(photo, review);
    else reopenOriginal(rescan);
    return;
  }

  if (pdf && !draftPages.length) restoreScanPdf(pdf);
  if (nativeCamera.files.length) {
    await acceptNativeCameraPhoto();
  } else if (photo && !selectedPhoto && !receivingCameraPhoto) {
    if (hasReview && !review.reopened) restoreReviewedScan(photo, review);
    else {
      const draftPage = pdf?.find((page) => page.key === photo.key && page.capture === photo.capture);
      selectPhoto(photo.photo, { key: photo.key, capture: photo.capture, source: photo.source, scan: !scanWorkspace.hidden,
        checkpoint: false, review: draftPage });
      photoIsCheckpointed = !!photo.capture;
    }
  }
  if (readScanSession("camera") && !receivingCameraPhoto) cameraRecoveryNotice.hidden = false;
});
