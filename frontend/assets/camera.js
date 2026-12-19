const openCamera = document.querySelector("#open-camera");
const nativeCamera = document.querySelector("#native-camera");
const cameraDialog = document.querySelector("#camera-dialog");
const cameraFrame = document.querySelector("#camera-frame");
const cameraPreview = document.querySelector("#camera-preview");
const cameraStatus = document.querySelector("#camera-status");
const closeCamera = document.querySelector("#close-camera");
const capturePhoto = document.querySelector("#capture-photo");
const cameraSample = document.createElement("canvas");
cameraSample.width = 160;
cameraSample.height = 120;
const cameraSampleContext = cameraSample.getContext("2d", { willReadFrequently: true });

let cameraAttempt = null;
let cameraStream = null;
let cameraTimer = null;

function frameWarning(pixels, width, height) {
  const luminance = new Float32Array(width * height);
  let brightness = 0;
  for (let i = 0; i < luminance.length; i++) {
    const offset = i * 4;
    luminance[i] = 0.2126 * pixels[offset] + 0.7152 * pixels[offset + 1] + 0.0722 * pixels[offset + 2];
    brightness += luminance[i];
  }
  if (brightness / luminance.length < 55) return "The photo looks dark. Add light if you can.";

  let edgeEnergy = 0;
  for (let y = 1; y < height - 1; y++) {
    for (let x = 1; x < width - 1; x++) {
      const i = y * width + x;
      const detail = luminance[i - 1] + luminance[i + 1]
        + luminance[i - width] + luminance[i + width] - 4 * luminance[i];
      edgeEnergy += detail * detail;
    }
  }
  if (edgeEnergy / ((width - 2) * (height - 2)) < 24) {
    return "Fine detail is hard to see. Hold steady or move closer.";
  }
  return "";
}

function checkCameraFrame() {
  if (cameraPreview.readyState < 2) return;
  const { videoWidth: width, videoHeight: height } = cameraPreview;
  const { width: sampleWidth, height: sampleHeight } = cameraSample;
  cameraSampleContext.drawImage(
    cameraPreview, width * 0.15, height * 0.15, width * 0.7, height * 0.7,
    0, 0, sampleWidth, sampleHeight,
  );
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

openCamera.addEventListener("click", async () => {
  if (!navigator.mediaDevices?.getUserMedia) {
    nativeCamera.click();
    return;
  }
  if (cameraDialog.open) return;
  const attempt = Symbol();
  cameraAttempt = attempt;
  showStatus(cameraStatus, "Starting camera…");
  cameraDialog.showModal();
  try {
    const stream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: { ideal: "environment" }, width: { ideal: 1600 } }, audio: false,
    });
    if (cameraAttempt !== attempt) {
      stream.getTracks().forEach((track) => track.stop());
      return;
    }
    cameraStream = stream;
    cameraPreview.srcObject = stream;
    await cameraPreview.play();
    if (cameraAttempt !== attempt) return;

    cameraFrame.hidden = false;
    capturePhoto.disabled = false;
    showStatus(cameraStatus, "");
    checkCameraFrame();
    cameraTimer = setInterval(checkCameraFrame, 700);
  } catch {
    if (cameraAttempt !== attempt) return;
    stopCamera();
    showStatus(cameraStatus, "Camera unavailable. Close this window and choose a photo.", true);
  }
});

nativeCamera.addEventListener("change", () => {
  selectPhoto(nativeCamera.files[0]);
  nativeCamera.value = "";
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
    selectPhoto(new File([blob], "Camera capture.jpg", { type: "image/jpeg" }));
  }, "image/jpeg", 0.93);
});
