const revisionUi = Object.fromEntries([
  "revise", "revision-status", "revision-topic", "revision-empty", "active-topic-name", "active-topic-subject",
  "revision-topics-panel", "revision-subject", "revision-topics-list", "revision-topics-status",
  "new-topic", "edit-topic", "topic-dialog", "topic-dialog-title", "topic-form", "topic-name", "topic-subject",
  "topic-dialog-status", "close-topic", "save-topic", "remove-topic",
  "show-find-passages", "show-saved-passages", "revision-find", "revision-saved", "revision-search",
  "revision-query", "revision-mode", "revision-search-status", "revision-results", "revision-saved-list",
  "revision-saved-status", "revision-passage-card",
  "revision-source", "revision-source-title", "close-revision-source", "revision-source-excerpt",
  "locate-revision-source", "revision-full-scan", "revision-original", "revision-source-status",
  "revision-source-figure", "revision-source-image", "revision-source-marks",
  "revision-unread", "revision-unread-status", "read-revision-scans", "stop-reading-scans",
].map((id) => [id, document.getElementById(id)]));

let availableRevisionTopics = [];
let currentRevisionTopic = null;
let lastRevisionTopic = null;
let revisionMatches = [];
let revisionRouteController = null;
let revisionSearchController = null;
let revisionRefresh = 0;
let editingRevisionTopic = null;
let revisionSource = null;
let revisionSourceUrl = null;
let revisionSourceController = null;
let unreadRevisionPages = [];
let readingRevisionScans = false;
let stopReadingScans = false;

async function revisionRequest(path, { method = "GET", body, signal } = {}) {
  const response = await fetch(`/revision${path}`, {
    method, signal, cache: "no-store",
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(typeof error.detail === "string" ? error.detail : "NoteLens could not finish that request.");
  }
  return response.status === 204 ? null : response.json();
}

function renderRevisionTopics() {
  const filter = revisionUi["revision-subject"];
  const subject = filter.value;
  const subjects = [...new Set(availableRevisionTopics.map((topic) => topic.subject).filter(Boolean))];
  filter.replaceChildren(new Option("All subjects", ""), ...subjects.map((name) => new Option(name, name)));
  filter.value = subjects.includes(subject) ? subject : "";
  const visible = availableRevisionTopics.filter((topic) => !filter.value || topic.subject === filter.value);
  revisionUi["revision-topics-list"].replaceChildren(...visible.map((topic) => {
    const row = document.createElement("li");
    const link = document.createElement("a");
    const title = document.createElement("strong");
    const summary = document.createElement("small");
    link.href = `#revise/${topic.id}`;
    if (topic.id === currentRevisionTopic?.id) link.setAttribute("aria-current", "true");
    title.textContent = topic.name;
    const count = topic.matching_pages;
    const coverage = count ? `${count} ${count === 1 ? "page" : "pages"} with keyword matches` : "No keyword matches";
    summary.textContent = [topic.subject, `${topic.saved_count} saved`, coverage].filter(Boolean).join(" · ");
    link.append(title, summary);
    row.append(link);
    return row;
  }));
  showStatus(revisionUi["revision-topics-status"], visible.length ? "" : "Add a topic from your syllabus.");
}

function renderUnreadScans(message) {
  const count = unreadRevisionPages.length;
  revisionUi["revision-unread"].hidden = !count && !message && !readingRevisionScans;
  revisionUi["read-revision-scans"].hidden = readingRevisionScans || !count;
  revisionUi["stop-reading-scans"].hidden = !readingRevisionScans;
  revisionUi["stop-reading-scans"].disabled = stopReadingScans;
  showStatus(revisionUi["revision-unread-status"], message ?? `${count} saved ${count === 1 ? "scan needs" : "scans need"} text for passage search.`);
}

function showRevisionPanel(saved) {
  revisionUi["revision-find"].hidden = saved;
  revisionUi["revision-saved"].hidden = !saved;
  revisionUi["show-find-passages"].setAttribute("aria-pressed", String(!saved));
  revisionUi["show-saved-passages"].setAttribute("aria-pressed", String(saved));
}

function passageKey(item) {
  return `${item.page_id}/${item.excerpt}`;
}

function fillExcerpt(element, text, matches = []) {
  const highlighted = new Set(matches);
  let previous = 0;
  for (const word of text.matchAll(/[\p{L}\p{N}]+/gu)) {
    if (!highlighted.has(word[0].toLowerCase())) continue;
    element.append(text.slice(previous, word.index));
    const mark = document.createElement("mark");
    mark.textContent = word[0];
    element.append(mark);
    previous = word.index + word[0].length;
  }
  element.append(text.slice(previous));
}

function renderRevisionCards(list, items, saved) {
  const pins = new Set((currentRevisionTopic?.passages ?? []).map(passageKey));
  list.replaceChildren(...items.map((item) => {
    const card = revisionUi["revision-passage-card"].content.firstElementChild.cloneNode(true);
    const image = card.querySelector("img");
    image.src = `/revision/pages/${item.page_id}/preview?small=true`;
    card.querySelector("h4").textContent = item.title;
    card.querySelector(".revision-page-subject").textContent = item.subject;
    fillExcerpt(card.querySelector(".revision-excerpt"), item.excerpt || "Whole scan", item.matches);
    if (item.excerpt_changed) {
      const notice = card.querySelector(".revision-excerpt-note");
      notice.textContent = "Saved from an earlier transcript.";
      notice.hidden = false;
    }
    for (const button of card.querySelectorAll(".revision-thumb, .revision-view-source")) {
      button.setAttribute("aria-label", `View source scan: ${item.title}`);
      button.addEventListener("click", () => openRevisionSource(item));
    }
    const collect = card.querySelector(".revision-collect");
    const pinned = !saved && pins.has(passageKey(item));
    collect.textContent = saved ? "Remove from topic" : pinned ? "Saved to topic" : item.excerpt ? "Save passage" : "Save scan";
    collect.disabled = pinned;
    collect.addEventListener("click", () => changeSavedPassage(item, saved, collect));
    return card;
  }));
}

function renderRevisionPassages() {
  const saved = currentRevisionTopic?.passages ?? [];
  renderRevisionCards(revisionUi["revision-saved-list"], saved, true);
  renderRevisionCards(revisionUi["revision-results"], revisionMatches, false);
  revisionUi["show-saved-passages"].textContent = `Saved passages (${saved.length})`;
  showStatus(revisionUi["revision-saved-status"], saved.length ? "" : "Save passages from your search to review them here.");
}

async function openRevisionWorkspace() {
  revisionRouteController?.abort();
  revisionSearchController?.abort();
  if (revisionUi.revise.hidden) return;

  const controller = new AbortController();
  revisionRouteController = controller;
  const hashTopic = window.location.hash.split("/")[1];
  const id = hashTopic || lastRevisionTopic;
  currentRevisionTopic = null;
  revisionMatches = [];
  revisionUi["revision-topic"].hidden = true;
  revisionUi["revision-empty"].hidden = true;
  showStatus(revisionUi["revision-status"], "Loading topics…");
  showStatus(revisionUi["revision-search-status"], "");

  try {
    const [topics, unread] = await Promise.all([
      revisionRequest("/topics", { signal: controller.signal }),
      revisionRequest("/unread", { signal: controller.signal }),
    ]);
    if (controller.signal.aborted) return;
    availableRevisionTopics = topics;
    unreadRevisionPages = unread;
    if (!readingRevisionScans) renderUnreadScans();
    if (id && availableRevisionTopics.some((topic) => topic.id === id)) {
      const topic = await revisionRequest(`/topics/${id}`, { signal: controller.signal });
      if (controller.signal.aborted) return;
      currentRevisionTopic = topic;
      lastRevisionTopic = id;
      revisionUi["active-topic-name"].textContent = currentRevisionTopic.name;
      revisionUi["active-topic-subject"].textContent = currentRevisionTopic.subject || "All subjects";
      revisionUi["revision-query"].value = currentRevisionTopic.name;
      revisionUi["revision-topic"].hidden = false;
      renderRevisionPassages();
      const saved = currentRevisionTopic.passages.length > 0;
      showRevisionPanel(saved);
      if (window.matchMedia("(max-width: 47.99rem)").matches) revisionUi["revision-topics-panel"].open = false;
      revisionUi["active-topic-name"].focus();
      if (!saved) searchRevisionPassages();
    } else {
      lastRevisionTopic = null;
      revisionUi["revision-empty"].hidden = false;
      revisionUi["revision-topics-panel"].open = true;
    }
    renderRevisionTopics();
    showStatus(revisionUi["revision-status"], "");
  } catch (error) {
    if (!controller.signal.aborted) showStatus(revisionUi["revision-status"], error.message, true);
  }
}

async function searchRevisionPassages() {
  if (!currentRevisionTopic) return;
  const input = revisionUi["revision-query"];
  const query = input.value.trim();
  if (!query) {
    showStatus(revisionUi["revision-search-status"], "Enter a concept or question.", true);
    input.focus();
    return;
  }
  revisionSearchController?.abort();
  const controller = new AbortController();
  revisionSearchController = controller;
  const mode = revisionUi["revision-mode"].value;
  const params = new URLSearchParams({ q: query, subject: currentRevisionTopic.subject, mode });
  revisionMatches = [];
  revisionUi["revision-results"].replaceChildren();
  showStatus(revisionUi["revision-search-status"], "Looking through your scans…");

  try {
    const result = await revisionRequest(`/search?${params}`, { signal: controller.signal });
    if (controller.signal.aborted) return;
    revisionMatches = result.results;
    renderRevisionPassages();
    const count = revisionMatches.length;
    const outcome = count ? `${count} ${count === 1 ? "match" : "matches"}` : "No matching passages found";
    const fallback = mode === "meaning" && result.mode === "keywords" ? " · Keyword search" : "";
    showStatus(revisionUi["revision-search-status"], `${outcome}${fallback}.`);
  } catch (error) {
    if (!controller.signal.aborted) showStatus(revisionUi["revision-search-status"], error.message, true);
  }
}

async function changeSavedPassage(item, remove, button) {
  if (!currentRevisionTopic || button.disabled) return;
  const topicId = currentRevisionTopic.id;
  button.disabled = true;
  try {
    if (remove) {
      await revisionRequest(`/topics/${topicId}/passages/${item.id}`, { method: "DELETE" });
    } else {
      await revisionRequest(`/topics/${topicId}/passages`, {
        method: "POST", body: { page_id: item.page_id, excerpt: item.excerpt },
      });
    }
    if (currentRevisionTopic?.id !== topicId) return;
    const refresh = ++revisionRefresh;
    const topic = await revisionRequest(`/topics/${topicId}`);
    if (refresh !== revisionRefresh || currentRevisionTopic?.id !== topicId) return;
    currentRevisionTopic = topic;
    const summary = availableRevisionTopics.find((entry) => entry.id === topicId);
    if (summary) summary.saved_count = topic.passages.length;
    renderRevisionTopics();
    renderRevisionPassages();
    showStatus(revisionUi["revision-status"], remove ? "Removed from topic." : `Saved to ${topic.name}.`);
  } catch (error) {
    if (currentRevisionTopic?.id === topicId) showStatus(revisionUi["revision-status"], error.message, true);
    button.disabled = false;
  }
}

function showTopicEditor(topic) {
  editingRevisionTopic = topic?.id ?? null;
  revisionUi["topic-dialog-title"].textContent = topic ? "Edit topic" : "New topic";
  revisionUi["topic-name"].value = topic?.name ?? "";
  revisionUi["topic-subject"].value = topic?.subject ?? revisionUi["revision-subject"].value;
  revisionUi["save-topic"].textContent = topic ? "Save changes" : "Create topic";
  revisionUi["remove-topic"].hidden = !topic;
  showStatus(revisionUi["topic-dialog-status"], "");
  revisionUi["topic-dialog"].showModal();
}

function setTopicEditorBusy(busy) {
  for (const key of ["save-topic", "close-topic", "remove-topic"]) revisionUi[key].disabled = busy;
}

async function openRevisionSource(item) {
  revisionSourceController?.abort();
  const controller = new AbortController();
  revisionSourceController = controller;
  revisionSource = { item, revision: null };
  revisionUi["revision-source-title"].textContent = item.title;
  revisionUi["revision-source-excerpt"].textContent = item.excerpt || "Whole scan";
  revisionUi["revision-full-scan"].href = `/pages/${item.page_id}/image`;
  revisionUi["revision-original"].hidden = !item.original_format;
  revisionUi["revision-original"].href = `/pages/${item.page_id}/original`;
  revisionUi["locate-revision-source"].hidden = !item.excerpt;
  revisionUi["locate-revision-source"].disabled = true;
  revisionUi["revision-source-figure"].hidden = true;
  revisionUi["revision-source-marks"].replaceChildren();
  showStatus(revisionUi["revision-source-status"], "Opening scan…");
  revisionUi["revision-source"].showModal();

  try {
    const response = await fetch(`/revision/pages/${item.page_id}/preview`, { signal: controller.signal });
    if (!response.ok) throw new Error("The source scan could not be opened.");
    const image = await response.blob();
    if (controller.signal.aborted) return;
    revisionSource.revision = response.headers.get("X-Page-Revision");
    revisionSourceUrl = URL.createObjectURL(image);
    revisionUi["revision-source-image"].src = revisionSourceUrl;
    revisionUi["revision-source-figure"].hidden = false;
    revisionUi["locate-revision-source"].disabled = !revisionSource.revision;
    showStatus(revisionUi["revision-source-status"], "");
  } catch (error) {
    if (!controller.signal.aborted) showStatus(revisionUi["revision-source-status"], error.message, true);
  }
}

revisionUi["revision-source"].addEventListener("close", () => {
  revisionSourceController?.abort();
  revisionSource = null;
  if (revisionSourceUrl) URL.revokeObjectURL(revisionSourceUrl);
  revisionSourceUrl = null;
  revisionUi["revision-source-image"].removeAttribute("src");
});

revisionUi["locate-revision-source"].addEventListener("click", async () => {
  if (!revisionSource?.revision || !revisionSource.item.excerpt) return;
  const { signal } = revisionSourceController;
  const { item, revision } = revisionSource;
  const button = revisionUi["locate-revision-source"];
  button.disabled = true;
  showStatus(revisionUi["revision-source-status"], "Finding the passage on the scan…");
  try {
    const { boxes } = await revisionRequest(`/pages/${item.page_id}/locate`, {
      method: "POST", body: { excerpt: item.excerpt, revision }, signal,
    });
    if (signal.aborted) return;
    revisionUi["revision-source-marks"].replaceChildren(...boxes.map(({ x, y, width, height }) => {
      const marker = document.createElement("span");
      marker.className = "revision-source-mark";
      marker.style.left = `${100 * x}%`;
      marker.style.top = `${100 * y}%`;
      marker.style.width = `${100 * width}%`;
      marker.style.height = `${100 * height}%`;
      return marker;
    }));
    showStatus(revisionUi["revision-source-status"], boxes.length
      ? `${boxes.length} matching ${boxes.length === 1 ? "line" : "lines"} highlighted.`
      : "The passage could not be located on the image. You can compare it with the full scan.");
    revisionUi["revision-source-marks"].firstElementChild?.scrollIntoView({ block: "center" });
  } catch (error) {
    if (!signal.aborted) showStatus(revisionUi["revision-source-status"], error.message, true);
  } finally {
    if (!signal.aborted) button.disabled = false;
  }
});

revisionUi["revision-subject"].addEventListener("change", renderRevisionTopics);
revisionUi["read-revision-scans"].addEventListener("click", async () => {
  if (readingRevisionScans || !unreadRevisionPages.length) return;
  const pages = [...unreadRevisionPages];
  let added = 0;
  let empty = 0;
  let errors = 0;
  readingRevisionScans = true;
  stopReadingScans = false;
  for (const [index, page] of pages.entries()) {
    if (stopReadingScans) break;
    renderUnreadScans(`Reading scan ${index + 1} of ${pages.length}…`);
    try {
      const result = await revisionRequest(`/pages/${page}/read`, { method: "POST" });
      if (result.status === "added") added++;
      if (result.status === "empty") empty++;
    } catch {
      errors++;
    }
  }
  readingRevisionScans = false;
  stopReadingScans = false;
  const summary = [`${added} made searchable`];
  if (empty) summary.push(`${empty} had no readable text`);
  if (errors) summary.push(`${errors} could not be read`);
  try {
    [availableRevisionTopics, unreadRevisionPages] = await Promise.all([
      revisionRequest("/topics"), revisionRequest("/unread"),
    ]);
    renderRevisionTopics();
    if (added && !revisionUi.revise.hidden && !revisionUi["revision-find"].hidden) searchRevisionPassages();
  } catch {
    summary.push("could not refresh the topic list");
  }
  renderUnreadScans(`${summary.join(" · ")}.`);
});
revisionUi["stop-reading-scans"].addEventListener("click", () => {
  stopReadingScans = true;
  revisionUi["stop-reading-scans"].disabled = true;
});
revisionUi["new-topic"].addEventListener("click", () => showTopicEditor());
revisionUi["edit-topic"].addEventListener("click", () => showTopicEditor(currentRevisionTopic));
revisionUi["close-topic"].addEventListener("click", () => revisionUi["topic-dialog"].close());
revisionUi["close-revision-source"].addEventListener("click", () => revisionUi["revision-source"].close());
revisionUi["show-find-passages"].addEventListener("click", () => {
  showRevisionPanel(false);
  if (!revisionUi["revision-search-status"].textContent) searchRevisionPassages();
});
revisionUi["show-saved-passages"].addEventListener("click", () => showRevisionPanel(true));
revisionUi["revision-search"].addEventListener("submit", (event) => {
  event.preventDefault();
  searchRevisionPassages();
});
revisionUi["topic-dialog"].addEventListener("cancel", (event) => {
  if (revisionUi["save-topic"].disabled) event.preventDefault();
});

revisionUi["topic-form"].addEventListener("submit", async (event) => {
  event.preventDefault();
  const id = editingRevisionTopic;
  const body = { name: revisionUi["topic-name"].value, subject: revisionUi["topic-subject"].value };
  setTopicEditorBusy(true);
  try {
    const topic = await revisionRequest(id ? `/topics/${id}` : "/topics", { method: id ? "PATCH" : "POST", body });
    revisionUi["topic-dialog"].close();
    const hash = `#revise/${id || topic.id}`;
    if (window.location.hash === hash) openRevisionWorkspace();
    else window.location.hash = hash;
  } catch (error) {
    showStatus(revisionUi["topic-dialog-status"], error.message, true);
  } finally {
    setTopicEditorBusy(false);
  }
});

revisionUi["remove-topic"].addEventListener("click", async () => {
  if (!editingRevisionTopic || !window.confirm("Remove this topic and its saved passages?")) return;
  setTopicEditorBusy(true);
  try {
    await revisionRequest(`/topics/${editingRevisionTopic}`, { method: "DELETE" });
    lastRevisionTopic = null;
    revisionUi["topic-dialog"].close();
    if (window.location.hash === "#revise") openRevisionWorkspace();
    else window.location.hash = "#revise";
  } catch (error) {
    showStatus(revisionUi["topic-dialog-status"], error.message, true);
  } finally {
    setTopicEditorBusy(false);
  }
});

window.addEventListener("hashchange", openRevisionWorkspace);
openRevisionWorkspace();
