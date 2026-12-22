const recallUi = Object.fromEntries([
  "hide-recall", "hide-recall-close", "hide-recall-page", "hide-recall-viewport", "hide-recall-stage",
  "hide-recall-image", "hide-recall-mask", "hide-recall-zoom", "hide-recall-pan", "hide-recall-clear",
  "hide-recall-form", "hide-recall-topic", "hide-recall-topic-name", "hide-recall-name-label",
  "hide-recall-prompt", "hide-recall-save", "hide-recall-status",
].map((id) => [id, document.getElementById(id)]));

const minimumRecallBox = 0.008;
const recallArrowDirections = new Map([
  ["ArrowLeft", [-1, 0]], ["ArrowRight", [1, 0]], ["ArrowUp", [0, -1]], ["ArrowDown", [0, 1]],
]);
let recallEditor = null;

function positionRecallMask(element, { x, y, width, height }) {
  element.style.left = `${x * 100}%`;
  element.style.top = `${y * 100}%`;
  element.style.width = `${width * 100}%`;
  element.style.height = `${height * 100}%`;
}

function refreshRecallEditor() {
  const editor = recallEditor;
  const ready = !!editor?.revision;
  const busy = !!editor?.busy;
  const creating = recallUi["hide-recall-topic"].value === "new";
  const topicName = recallUi["hide-recall-topic-name"];
  topicName.hidden = !creating;
  topicName.required = creating;
  recallUi["hide-recall-name-label"].hidden = !creating;
  recallUi["hide-recall-form"].querySelectorAll("input, select").forEach((element) => { element.disabled = !ready || busy; });
  recallUi["hide-recall-close"].disabled = busy;
  recallUi["hide-recall-zoom"].disabled = !ready || busy;
  recallUi["hide-recall-pan"].disabled = !ready || busy;
  recallUi["hide-recall-clear"].disabled = !editor?.mask || busy;
  recallUi["hide-recall-save"].disabled = !ready || busy || !!editor.drag || !editor.mask;
  const mask = recallUi["hide-recall-mask"];
  mask.hidden = !editor?.mask;
  if (editor?.mask) positionRecallMask(mask, editor.mask);
}

async function openHideRecall(page) {
  if (recallUi["hide-recall"].open) return;
  if (recallEditor?.url) URL.revokeObjectURL(recallEditor.url);
  const editor = { page, controller: new AbortController(), revision: null, mask: null, pan: false, zoom: false };
  recallEditor = editor;
  recallUi["hide-recall-page"].textContent = page.title;
  recallUi["hide-recall-form"].reset();
  recallUi["hide-recall-topic"].replaceChildren();
  recallUi["hide-recall-viewport"].hidden = true;
  recallUi["hide-recall-stage"].classList.remove("recall-panning", "recall-zoomed");
  recallUi["hide-recall-pan"].setAttribute("aria-pressed", "false");
  recallUi["hide-recall-zoom"].textContent = "Zoom in";
  recallUi["hide-recall-zoom"].setAttribute("aria-pressed", "false");
  refreshRecallEditor();
  showStatus(recallUi["hide-recall-status"], "Opening saved scan…");
  recallUi["hide-recall"].showModal();

  const { signal } = editor.controller;
  try {
    const [response, topics] = await Promise.all([
      fetch(`/revision/pages/${page.id}/preview`, { signal, cache: "no-store" }),
      revisionRequest("/topics", { signal }),
    ]);
    if (!response.ok) throw new Error("This saved scan could not be opened.");
    const revision = response.headers.get("X-Page-Revision");
    if (!revision) throw new Error("The scan revision is unavailable. Reopen the scan and try again.");
    const image = await response.blob();
    if (signal.aborted) return;
    editor.url = URL.createObjectURL(image);
    recallUi["hide-recall-image"].src = editor.url;
    await recallUi["hide-recall-image"].decode();
    if (signal.aborted) return;
    const imageElement = recallUi["hide-recall-image"];
    recallStage.style.setProperty("--recall-image-ratio", String(imageElement.naturalWidth / imageElement.naturalHeight));
    const choice = recallUi["hide-recall-topic"];
    choice.replaceChildren(...topics.map((topic) => new Option(
      topic.subject ? `${topic.name} · ${topic.subject}` : topic.name, topic.id,
    )), new Option("New topic…", "new"));
    choice.value = topics.find((topic) => topic.id === currentRevisionTopic?.id)?.id
      ?? topics.find((topic) => page.subject && topic.subject === page.subject)?.id ?? "new";
    editor.revision = revision;
    recallUi["hide-recall-viewport"].hidden = false;
    refreshRecallEditor();
    showStatus(recallUi["hide-recall-status"], "");
  } catch (error) {
    if (!signal.aborted) showStatus(recallUi["hide-recall-status"], error.message, true);
  }
}

function recallPoint(event) {
  const bounds = recallUi["hide-recall-stage"].getBoundingClientRect();
  return {
    x: Math.max(0, Math.min(1, (event.clientX - bounds.left) / bounds.width)),
    y: Math.max(0, Math.min(1, (event.clientY - bounds.top) / bounds.height)),
  };
}

const recallStage = recallUi["hide-recall-stage"];
recallStage.addEventListener("pointerdown", (event) => {
  const editor = recallEditor;
  if (!editor?.revision || editor.pan || editor.busy || editor.drag || event.button !== 0) return;
  const start = recallPoint(event);
  editor.drag = { pointer: event.pointerId, start, previous: editor.mask };
  recallStage.setPointerCapture(event.pointerId);
  editor.mask = { ...start, width: 0, height: 0 };
  refreshRecallEditor();
});

function updateRecallDrag(event) {
  const drag = recallEditor?.drag;
  if (drag?.pointer !== event.pointerId) return;
  const end = recallPoint(event);
  recallEditor.mask = {
    x: Math.min(drag.start.x, end.x), y: Math.min(drag.start.y, end.y),
    width: Math.abs(drag.start.x - end.x), height: Math.abs(drag.start.y - end.y),
  };
  refreshRecallEditor();
}

recallStage.addEventListener("pointermove", updateRecallDrag);
recallStage.addEventListener("pointerup", (event) => {
  const editor = recallEditor;
  if (editor?.drag?.pointer !== event.pointerId) return;
  updateRecallDrag(event);
  if (editor.mask.width < minimumRecallBox || editor.mask.height < minimumRecallBox) {
    editor.mask = editor.drag.previous;
    showStatus(recallUi["hide-recall-status"], "Drag a larger box around the answer.");
  } else {
    showStatus(recallUi["hide-recall-status"], "Answer selected.");
  }
  editor.drag = null;
  refreshRecallEditor();
});

recallStage.addEventListener("lostpointercapture", (event) => {
  const editor = recallEditor;
  if (editor?.drag?.pointer !== event.pointerId) return;
  editor.mask = editor.drag.previous;
  editor.drag = null;
  refreshRecallEditor();
});

recallStage.addEventListener("keydown", (event) => {
  const editor = recallEditor;
  if (!editor?.revision || editor.busy || editor.drag) return;
  const direction = recallArrowDirections.get(event.key);
  if (!editor.mask && (event.key === "Enter" || event.key === " ")) {
    editor.mask = { x: 0.35, y: 0.45, width: 0.3, height: 0.1 };
  } else if (editor.mask && direction) {
    const [dx, dy] = direction.map((value) => value * 0.015);
    const { x, y, width, height } = editor.mask;
    editor.mask = event.shiftKey ? {
      x, y, width: Math.min(1 - x, Math.max(minimumRecallBox, width + dx)),
      height: Math.min(1 - y, Math.max(minimumRecallBox, height + dy)),
    } : { x: Math.min(1 - width, Math.max(0, x + dx)), y: Math.min(1 - height, Math.max(0, y + dy)), width, height };
  } else {
    return;
  }
  event.preventDefault();
  refreshRecallEditor();
});

recallUi["hide-recall-pan"].addEventListener("click", (event) => {
  recallEditor.pan = !recallEditor.pan;
  event.currentTarget.setAttribute("aria-pressed", String(recallEditor.pan));
  recallStage.classList.toggle("recall-panning", recallEditor.pan);
});

recallUi["hide-recall-zoom"].addEventListener("click", (event) => {
  const editor = recallEditor;
  editor.zoom = !editor.zoom;
  event.currentTarget.setAttribute("aria-pressed", String(editor.zoom));
  event.currentTarget.textContent = editor.zoom ? "Fit scan" : "Zoom in";
  recallStage.classList.toggle("recall-zoomed", editor.zoom);
  const viewport = recallUi["hide-recall-viewport"];
  const centerX = editor.mask ? editor.mask.x + editor.mask.width / 2 : 0.5;
  const centerY = editor.mask ? editor.mask.y + editor.mask.height / 2 : 0.5;
  viewport.scrollTo(
    editor.zoom ? centerX * recallStage.clientWidth - viewport.clientWidth / 2 : 0,
    editor.zoom ? centerY * recallStage.clientHeight - viewport.clientHeight / 2 : 0,
  );
});

recallUi["hide-recall-clear"].addEventListener("click", () => {
  recallEditor.mask = null;
  showStatus(recallUi["hide-recall-status"], "");
  refreshRecallEditor();
});
recallUi["hide-recall-topic"].addEventListener("change", refreshRecallEditor);
recallUi["hide-recall-close"].addEventListener("click", () => recallUi["hide-recall"].close());
recallUi["hide-recall"].addEventListener("cancel", (event) => { if (recallEditor?.busy) event.preventDefault(); });
recallUi["hide-recall"].addEventListener("close", () => {
  if (recallUi["hide-recall"].open) return;
  recallEditor?.controller.abort();
  if (recallEditor?.url) URL.revokeObjectURL(recallEditor.url);
  recallUi["hide-recall-image"].removeAttribute("src");
  recallEditor = null;
});

recallUi["hide-recall-form"].addEventListener("submit", async (event) => {
  event.preventDefault();
  const editor = recallEditor;
  if (!editor?.mask || !editor.revision || editor.busy || editor.drag) return;
  const choice = recallUi["hide-recall-topic"].value;
  const body = {
    page_id: editor.page.id, revision: editor.revision, mask: editor.mask,
    prompt: recallUi["hide-recall-prompt"].value.trim(),
  };
  if (choice === "new") {
    body.new_topic = { name: recallUi["hide-recall-topic-name"].value.trim(), subject: editor.page.subject ?? "" };
  } else {
    body.topic_id = choice;
  }
  const signature = JSON.stringify(body);
  if (signature !== editor.signature) {
    editor.signature = signature;
    editor.id = createPageId();
  }
  body.id = editor.id;
  editor.busy = true;
  refreshRecallEditor();
  showStatus(recallUi["hide-recall-status"], "Saving card…");
  try {
    const saved = await revisionRequest("/image-cards", { method: "POST", body });
    recallUi["hide-recall"].close();
    const hash = `#revise/${saved.topic_id}`;
    if (window.location.hash === hash) openRevisionWorkspace();
    else window.location.hash = hash;
  } catch (error) {
    showStatus(recallUi["hide-recall-status"], error.message, true);
  } finally {
    editor.busy = false;
    if (recallUi["hide-recall"].open) refreshRecallEditor();
  }
});
