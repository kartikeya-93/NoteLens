const recoveryStore = "drafts";
const recoveryLifetime = 24 * 60 * 60 * 1000;
const cameraRecoveryNotice = document.querySelector("#camera-recovery");
let recoveryDatabase;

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

document.addEventListener("DOMContentLoaded", async () => {
  scanMode.addEventListener("change", () => writeScanSession("multiple", multipleMode.checked));
  if (new URLSearchParams(window.location.search).has("rescan")) return;

  if (readScanSession("multiple") === true) {
    multipleMode.checked = true;
    syncScanMode();
  }
  const [photo, pdf] = await Promise.all([readScanRecovery("photo"), readScanRecovery("pdf")]);
  if (pdf && !draftPages.length) restoreScanPdf(pdf);
  if (nativeCamera.files.length) {
    await acceptNativeCameraPhoto();
  } else if (photo && !selectedPhoto && !receivingCameraPhoto) {
    const review = pdf?.find((page) => page.key === photo.key);
    selectPhoto(photo.photo, {
      key: photo.key, source: photo.source, scan: !scanWorkspace.hidden, checkpoint: false, review,
    });
  }
  if (readScanSession("camera") && !receivingCameraPhoto) cameraRecoveryNotice.hidden = false;
});
