const openCamera = document.querySelector("#open-camera");
const nativeCamera = document.querySelector("#native-camera");
const cameraDialog = document.querySelector("#camera-dialog");
const cameraTitle = document.querySelector("#camera-title");
const cameraFrame = document.querySelector("#camera-frame");
const cameraPreview = document.querySelector("#camera-preview");
const cameraStatus = document.querySelector("#camera-status");
const closeCamera = document.querySelector("#close-camera");
const capturePhoto = document.querySelector("#capture-photo");
const cameraSample = document.createElement("canvas");
const cameraSampleContext = cameraSample.getContext("2d", { willReadFrequently: true });

let cameraAttempt = null;
let cameraStream = null;
let replaceCameraPhoto = false;
let receivingCameraPhoto = false;
let openingNativeCamera = false;
let cameraTimer = null;

function pageTouchesFrame(luminance, width, height, brightness) {
  const light = Math.max(110, brightness - 32);
  const visited = new Uint8Array(luminance.length);
  const queue = new Int32Array(luminance.length);

  for (let seed = 0; seed < luminance.length; seed++) {
    if (visited[seed] || luminance[seed] < light) continue;
    let size = 0;
    function enqueue(pixel) {
      if (visited[pixel] || luminance[pixel] < light) return;
      visited[pixel] = 1;
      queue[size++] = pixel;
    }

    const borders = { left: 0, right: 0, top: 0, bottom: 0 };
    let left = width;
    let right = 0;
    let top = height;
    let bottom = 0;
    enqueue(seed);
    for (let head = 0; head < size; head++) {
      const pixel = queue[head];
      const x = pixel % width;
      const y = Math.floor(pixel / width);
      left = Math.min(left, x);
      right = Math.max(right, x);
      top = Math.min(top, y);
      bottom = Math.max(bottom, y);
      if (x === 0) borders.left++;
      else enqueue(pixel - 1);
      if (x === width - 1) borders.right++;
      else enqueue(pixel + 1);
      if (y === 0) borders.top++;
      else enqueue(pixel - width);
      if (y === height - 1) borders.bottom++;
      else enqueue(pixel + width);
    }

    const regionWidth = right - left + 1;
    const regionHeight = bottom - top + 1;
    // Require a large, nearly rectangular light region and some visible background.
    if (size < 0.15 * luminance.length || size > 0.90 * luminance.length
      || regionWidth < 0.30 * width || regionHeight < 0.30 * height
      || size < 0.65 * regionWidth * regionHeight) continue;
    if (Math.max(borders.left, borders.right) >= 0.18 * height
      || Math.max(borders.top, borders.bottom) >= 0.18 * width) return true;
  }
  return false;
}

function frameWarning(pixels, width, height) {
  const luminance = new Float32Array(width * height);
  for (let i = 0; i < luminance.length; i++) {
    const offset = i * 4;
    luminance[i] = 0.2126 * pixels[offset] + 0.7152 * pixels[offset + 1] + 0.0722 * pixels[offset + 2];
  }

  // Judge lighting and detail in the central part of the frame, where the notes sit.
  const left = Math.max(1, Math.floor(width * 0.15));
  const top = Math.max(1, Math.floor(height * 0.15));
  const right = width - left;
  const bottom = height - top;
  const sampleArea = (right - left) * (bottom - top);
  let brightness = 0;
  let edgeEnergy = 0;
  for (let y = top; y < bottom; y++) {
    for (let x = left; x < right; x++) {
      const i = y * width + x;
      brightness += luminance[i];
      const detail = luminance[i - 1] + luminance[i + 1]
        + luminance[i - width] + luminance[i + width] - 4 * luminance[i];
      edgeEnergy += detail * detail;
    }
  }
  const average = brightness / sampleArea;
  if (average < 55) return "The photo looks dark. Add light if you can.";
  if (pageTouchesFrame(luminance, width, height, average)) {
    return "The page may be cut off. Move back until all edges are visible.";
  }
  if (edgeEnergy / sampleArea < 24) {
    return "Fine detail is hard to see. Hold steady or move closer.";
  }
  return "";
}

function checkCameraFrame() {
  if (cameraPreview.readyState < 2) return;
  const { videoWidth: width, videoHeight: height } = cameraPreview;
  const scale = 160 / Math.max(width, height);
  const sampleWidth = Math.round(width * scale);
  const sampleHeight = Math.round(height * scale);
  if (Math.min(sampleWidth, sampleHeight) < 3) return;
  if (cameraSample.width !== sampleWidth) cameraSample.width = sampleWidth;
  if (cameraSample.height !== sampleHeight) cameraSample.height = sampleHeight;
  cameraSampleContext.drawImage(cameraPreview, 0, 0, sampleWidth, sampleHeight);
  const pixels = cameraSampleContext.getImageData(0, 0, sampleWidth, sampleHeight).data;
  const message = frameWarning(pixels, sampleWidth, sampleHeight);
  if (message !== cameraStatus.textContent) showStatus(cameraStatus, message);
}

function stopCamera() {
  cameraAttempt = null;
  clearInterval(cameraTimer);
  cameraStream?.getTracks().forEach((track) => track.stop());
  cameraStream = null;
  cameraPreview.srcObject = null;
  cameraFrame.hidden = true;
  capturePhoto.disabled = true;
}

async function openScanCamera(replace = false) {
  if (cameraDialog.open || openingNativeCamera
      || (!replace && multipleMode.checked && !prepareNextDocumentPage())) return;
  cameraRecoveryNotice.hidden = true;
  replaceCameraPhoto = replace;
  if (!navigator.mediaDevices?.getUserMedia) {
    if (multipleMode.checked) {
      openingNativeCamera = true;
      const ready = await waitForDraftBeforePicker();
      openingNativeCamera = false;
      if (!ready) return;
    }
    writeScanSession("camera", { replace, key: replace ? documentPageKey : null });
    nativeCamera.click();
    return;
  }
  const attempt = Symbol();
  cameraAttempt = attempt;
  showStatus(cameraStatus, "Starting camera…");
  const pageNumber = replace ? currentDocumentPageNumber() : draftPages.length + 1;
  cameraTitle.textContent = multipleMode.checked ? `Capture page ${pageNumber}` : "Capture a notebook page";
  cameraDialog.showModal();
  let previewTimeout;
  try {
    const stream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: { ideal: "environment" }, width: { ideal: 1600 } }, audio: false,
    });
    if (cameraAttempt !== attempt) {
      stream.getTracks().forEach((track) => track.stop());
      return;
    }
    cameraStream = stream;
    cameraFrame.hidden = false;
    cameraPreview.srcObject = stream;
    await Promise.race([
      cameraPreview.play(),
      new Promise((_, reject) => {
        previewTimeout = setTimeout(() => reject(new Error("Camera preview did not start.")), 8000);
      }),
    ]);
    if (cameraAttempt !== attempt) return;

    capturePhoto.disabled = false;
    showStatus(cameraStatus, "");
    checkCameraFrame();
    cameraTimer = setInterval(checkCameraFrame, 700);
  } catch {
    if (cameraAttempt !== attempt) return;
    stopCamera();
    showStatus(cameraStatus, "Camera unavailable. Close this window and choose a photo.", true);
  } finally {
    clearTimeout(previewTimeout);
  }
}

openCamera.addEventListener("click", () => openScanCamera());
document.querySelector("#scan-next-page").addEventListener("click", () => openScanCamera());
retakePhoto.addEventListener("click", () => {
  if (selectedPhotoSource === "camera") openScanCamera(true);
  else openPhotoPicker(true);
});

function scanCameraPhoto(photo, attempt) {
  selectPhoto(photo, {
    source: "camera", replace: attempt?.replace ?? replaceCameraPhoto, key: attempt?.key, scan: true,
  });
  replaceCameraPhoto = false;
}

async function acceptNativeCameraPhoto() {
  const file = nativeCamera.files[0];
  if (!file || receivingCameraPhoto) return;
  receivingCameraPhoto = true;
  const attempt = readScanSession("camera");
  cameraRecoveryNotice.hidden = true;
  showStatus(status, "Opening camera photo…");
  try {
    if (!file.size) throw new Error("The camera returned an empty photo.");
    if (file.size > 20 * 1024 * 1024) {
      throw new Error("Choose a camera photo no larger than 20 MiB.");
    }
    // Copy the temporary Android camera file before clearing the picker.
    const photo = new File([await file.arrayBuffer()], file.name, { type: file.type, lastModified: file.lastModified });
    scanCameraPhoto(photo, attempt);
    await photoCheckpoint;
  } catch (error) {
    showStatus(status, error.message || "The camera photo could not be opened.", true);
    cameraRecoveryNotice.hidden = false;
  } finally {
    writeScanSession("camera", null);
    nativeCamera.value = "";
    receivingCameraPhoto = false;
  }
}

nativeCamera.addEventListener("change", acceptNativeCameraPhoto);
nativeCamera.addEventListener("cancel", () => {
  replaceCameraPhoto = false;
  writeScanSession("camera", null);
});
window.addEventListener("pageshow", acceptNativeCameraPhoto);
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) acceptNativeCameraPhoto();
});

closeCamera.addEventListener("click", () => {
  stopCamera();
  cameraDialog.close();
});
cameraDialog.addEventListener("cancel", stopCamera);
window.addEventListener("pagehide", stopCamera);

capturePhoto.addEventListener("click", () => {
  if (!cameraStream || !cameraPreview.videoWidth) return;
  capturePhoto.disabled = true;
  const frame = document.createElement("canvas");
  const { videoWidth: width, videoHeight: height } = cameraPreview;
  const scale = Math.min(1, 1920 / Math.max(width, height));
  frame.width = Math.round(width * scale);
  frame.height = Math.round(height * scale);
  frame.getContext("2d").drawImage(cameraPreview, 0, 0, frame.width, frame.height);
  const attempt = cameraAttempt;
  frame.toBlob((blob) => {
    if (cameraAttempt !== attempt) return;
    if (!blob) {
      showStatus(cameraStatus, "The photo could not be captured. Try again.", true);
      capturePhoto.disabled = false;
      return;
    }
    stopCamera();
    cameraDialog.close();
    scanCameraPhoto(new File([blob], "Camera capture.jpg", { type: "image/jpeg" }));
  }, "image/jpeg", 0.93);
});
