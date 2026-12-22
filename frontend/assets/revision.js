const revisionUi = Object.fromEntries([
  "revise", "revision-status", "revision-topic", "active-topic-name", "active-topic-subject",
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
  "revision-collect-dialog", "revision-collect-form", "revision-target-topic", "revision-collect-status",
  "revision-collect-new", "close-revision-collect", "save-revision-collect", "revision-source-viewport", "revision-source-zoom",
  "revision-study-controls", "start-revision-study", "study-missed-passages", "revision-study", "close-revision-study",
  "revision-study-progress", "revision-study-meter", "revision-study-card", "revision-study-source",
  "revision-study-prompt", "revision-study-clue", "show-revision-answer", "revision-study-answer",
  "revision-study-excerpt", "study-view-source", "revision-study-again", "revision-study-got-it",
  "retry-revision-study", "revision-study-status",
  "revision-image-cards", "revision-image-card-list", "revision-study-title", "revision-source-recall",
  "revision-study-picture", "revision-study-image", "revision-study-mask",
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
let passageToCollect = null;
let passageForNewTopic = null;
let revisionStudy = null;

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
    const missed = topic.missed_count ? `${topic.missed_count} to review` : "";
    summary.textContent = [topic.subject, `${topic.saved_count} saved`, missed, coverage].filter(Boolean).join(" · ");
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
    fillExcerpt(card.querySelector(".revision-excerpt"), item.excerpt || item.prompt || (item.mask ? "What belongs here?" : "Whole scan"), item.matches);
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

function revisionItems(topic = currentRevisionTopic) {
  return [...(topic?.image_cards ?? []), ...(topic?.passages ?? [])];
}

function revisionItemPath(topicId, item) {
  return `/topics/${topicId}/${item.mask ? "image-cards" : "passages"}/${item.id}`;
}

function syncRevisionTopicSummary(topic) {
  const summary = availableRevisionTopics.find((entry) => entry.id === topic.id);
  if (!summary) return;
  const items = revisionItems(topic);
  summary.saved_count = items.length;
  summary.missed_count = items.filter((item) => item.review_state === "again").length;
}

function renderRevisionPassages() {
  const saved = currentRevisionTopic?.passages ?? [];
  const images = currentRevisionTopic?.image_cards ?? [];
  const items = revisionItems();
  renderRevisionCards(revisionUi["revision-saved-list"], saved, true);
  renderRevisionCards(revisionUi["revision-image-card-list"], images, true);
  revisionUi["revision-image-cards"].hidden = !images.length;
  renderRevisionCards(revisionUi["revision-results"], revisionMatches, false);
  revisionUi["show-saved-passages"].textContent = `${images.length ? "Saved items" : "Saved passages"} (${items.length})`;
  showStatus(revisionUi["revision-saved-status"], items.length ? "" : "Save passages from your search to review them here.");
  const missed = items.filter((item) => item.review_state === "again").length;
  revisionUi["revision-study-controls"].hidden = !items.some((item) => item.mask || item.excerpt);
  revisionUi["study-missed-passages"].hidden = !missed;
  revisionUi["study-missed-passages"].textContent = `Review missed (${missed})`;
}

async function openRevisionWorkspace() {
  revisionRouteController?.abort();
  revisionSearchController?.abort();
  if (revisionUi.revise.hidden) return;

  const controller = new AbortController();
  revisionRouteController = controller;
  const hashTopic = window.location.hash.split("/")[1];
  const id = hashTopic === "all" ? null : hashTopic || lastRevisionTopic;
  currentRevisionTopic = null;
  revisionMatches = [];
  revisionUi["revision-topic"].hidden = true;
  revisionUi["revision-find"].hidden = true;
  revisionUi["revision-saved"].hidden = true;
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
      const saved = revisionItems().length > 0;
      showRevisionPanel(saved);
      if (window.matchMedia("(max-width: 47.99rem)").matches) revisionUi["revision-topics-panel"].open = false;
      revisionUi["active-topic-name"].focus();
      if (!saved) searchRevisionPassages();
    } else {
      lastRevisionTopic = null;
      revisionUi["revision-query"].value = "";
      showRevisionPanel(false);
      renderRevisionPassages();
      revisionUi["revision-topics-panel"].open = !!topics.length && !window.matchMedia("(max-width: 47.99rem)").matches;
    }
    renderRevisionTopics();
    showStatus(revisionUi["revision-status"], "");
  } catch (error) {
    if (!controller.signal.aborted) showStatus(revisionUi["revision-status"], error.message, true);
  }
}

async function searchRevisionPassages() {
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
  const params = new URLSearchParams({ q: query, subject: currentRevisionTopic?.subject ?? "", mode });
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
  if (button.disabled) return;
  if (!currentRevisionTopic) {
    openRevisionCollector(item);
    return;
  }
  const topicId = currentRevisionTopic.id;
  button.disabled = true;
  try {
    if (remove) {
      await revisionRequest(revisionItemPath(topicId, item), { method: "DELETE" });
    } else {
      await saveToRevisionTopic(topicId, item);
    }
    if (currentRevisionTopic?.id !== topicId) return;
    const refresh = ++revisionRefresh;
    const topic = await revisionRequest(`/topics/${topicId}`);
    if (refresh !== revisionRefresh || currentRevisionTopic?.id !== topicId) return;
    currentRevisionTopic = topic;
    syncRevisionTopicSummary(topic);
    renderRevisionTopics();
    renderRevisionPassages();
    showStatus(revisionUi["revision-status"], remove ? "Removed from topic." : `Saved to ${topic.name}.`);
  } catch (error) {
    if (currentRevisionTopic?.id === topicId) showStatus(revisionUi["revision-status"], error.message, true);
    button.disabled = false;
  }
}

function saveToRevisionTopic(topicId, item) {
  return revisionRequest(`/topics/${topicId}/passages`, {
    method: "POST", body: { page_id: item.page_id, excerpt: item.excerpt },
  });
}

function openRevisionCollector(item) {
  if (!availableRevisionTopics.length) {
    showTopicEditor(null, item);
    return;
  }
  passageToCollect = item;
  revisionUi["revision-target-topic"].replaceChildren(...availableRevisionTopics.map((topic) =>
    new Option(topic.subject ? `${topic.name} · ${topic.subject}` : topic.name, topic.id)));
  revisionUi["save-revision-collect"].textContent = item.excerpt ? "Save passage" : "Save scan";
  showStatus(revisionUi["revision-collect-status"], "");
  revisionUi["revision-collect-dialog"].showModal();
}

function showTopicEditor(topic, item = null) {
  editingRevisionTopic = topic?.id ?? null;
  passageForNewTopic = item;
  revisionUi["topic-dialog-title"].textContent = topic ? "Edit topic" : "New topic";
  revisionUi["topic-name"].value = topic?.name ?? "";
  revisionUi["topic-subject"].value = topic?.subject ?? item?.subject ?? revisionUi["revision-subject"].value;
  revisionUi["save-topic"].textContent = topic ? "Save changes" : item ? "Create and save" : "Create topic";
  revisionUi["remove-topic"].hidden = !topic;
  showStatus(revisionUi["topic-dialog-status"], "");
  revisionUi["topic-dialog"].showModal();
}

function setTopicEditorBusy(busy) {
  for (const key of ["save-topic", "close-topic", "remove-topic"]) revisionUi[key].disabled = busy;
}

function startRevisionStudy(cards) {
  if (!cards.length || !currentRevisionTopic) return;
  const includesImages = cards.some((card) => card.mask);
  revisionStudy = { cards, index: 0, missed: [], busy: false, includesImages, topicId: currentRevisionTopic.id, topicName: currentRevisionTopic.name };
  revisionUi["revision-study-title"].textContent = includesImages ? "Review topic" : "Review passages";
  revisionUi["retry-revision-study"].textContent = includesImages ? "Practice missed cards" : "Practice missed passages";
  if (!revisionUi["revision-study"].open) revisionUi["revision-study"].showModal();
  showRevisionStudyCard();
}

function showRevisionStudyCard() {
  const session = revisionStudy;
  const { cards, index, missed, topicName, includesImages } = session;
  const card = cards[index];
  revisionUi["revision-study-meter"].max = cards.length;
  revisionUi["revision-study-meter"].value = index;
  revisionUi["revision-study-card"].hidden = !card;
  revisionUi["retry-revision-study"].hidden = !!card || !missed.length;
  revisionUi["revision-study-picture"].hidden = true;
  revisionUi["revision-study-image"].removeAttribute("src");
  showStatus(revisionUi["revision-study-status"], "");
  if (!card) {
    showStatus(revisionUi["revision-study-progress"], `Review complete. ${cards.length - missed.length} recalled, ${missed.length} to practice.`);
    revisionUi[missed.length ? "retry-revision-study" : "close-revision-study"].focus();
    return;
  }

  revisionUi["revision-study-answer"].hidden = true;
  revisionUi["show-revision-answer"].hidden = false;
  revisionUi["show-revision-answer"].disabled = !!card.mask;
  revisionUi["revision-study-excerpt"].hidden = !!card.mask;
  revisionUi["revision-study-source"].textContent = `${card.title}${card.excerpt_changed ? " · Earlier transcript" : ""}`;
  showStatus(revisionUi["revision-study-progress"], `${includesImages ? "Card" : "Passage"} ${index + 1} of ${cards.length}`);
  if (card.mask) showImageStudyCard(session, card);
  else showPassageStudyCard(card, topicName);
  revisionUi["revision-study-prompt"].focus();
}

function showPassageStudyCard(card, topicName) {
  const terms = new Set(topicName.toLowerCase().match(/\p{L}{4,}/gu) ?? []);
  const findTerm = /[\p{L}\p{N}]+/gu;
  const matches = [...card.excerpt.matchAll(findTerm)];
  const term = matches.length >= 6 && matches.find(([word]) => terms.has(word.toLowerCase()))?.[0].toLowerCase();
  const clue = revisionUi["revision-study-clue"];
  clue.hidden = !term;
  clue.textContent = term ? card.excerpt.replace(findTerm, (word) => word.toLowerCase() === term ? "______" : word) : "";
  revisionUi["revision-study-prompt"].textContent = term ? "Fill in the missing term" : `Recall the passage about ${topicName}`;
  revisionUi["revision-study-excerpt"].replaceChildren();
  fillExcerpt(revisionUi["revision-study-excerpt"], card.excerpt, term ? [term] : []);
}

async function showImageStudyCard(session, card) {
  const image = revisionUi["revision-study-image"];
  revisionUi["revision-study-clue"].hidden = true;
  revisionUi["revision-study-prompt"].textContent = card.prompt || "What belongs here?";
  revisionUi["revision-study-mask"].hidden = false;
  positionRecallMask(revisionUi["revision-study-mask"], card.mask);
  image.alt = "Handwritten scan with the answer covered";
  image.src = `/revision${revisionItemPath(session.topicId, card)}/image`;
  showStatus(revisionUi["revision-study-status"], "Opening study image…");
  try {
    await image.decode();
    if (revisionStudy !== session) return;
    revisionUi["revision-study-picture"].hidden = false;
    revisionUi["show-revision-answer"].disabled = false;
    showStatus(revisionUi["revision-study-status"], "");
  } catch {
    if (revisionStudy === session) showStatus(revisionUi["revision-study-status"], "The study image could not load. Reopen the review to try again.", true);
  }
}

async function rateRevisionStudy(rating) {
  const session = revisionStudy;
  if (!session || session.busy || revisionUi["revision-study-answer"].hidden) return;
  const card = session.cards[session.index];
  const buttons = ["revision-study-again", "revision-study-got-it", "close-revision-study", "study-view-source"];
  session.busy = true;
  for (const key of buttons) revisionUi[key].disabled = true;
  try {
    await revisionRequest(`${revisionItemPath(session.topicId, card)}/review`, { method: "PUT", body: { rating } });
    card.review_state = rating;
    if (rating === "again") session.missed.push(card);
    const active = currentRevisionTopic;
    if (active?.id === session.topicId) {
      const item = (card.mask ? active.image_cards : active.passages).find((item) => item.id === card.id);
      if (item) item.review_state = rating;
      syncRevisionTopicSummary(active);
      renderRevisionPassages();
      renderRevisionTopics();
    }
    session.index++;
    showRevisionStudyCard();
  } catch (error) {
    showStatus(revisionUi["revision-study-status"], error.message, true);
  } finally {
    session.busy = false;
    for (const key of buttons) revisionUi[key].disabled = false;
    if (session.index === session.cards.length && !session.missed.length) revisionUi["close-revision-study"].focus();
  }
}

function zoomRevisionSource(zoom) {
  const figure = revisionUi["revision-source-figure"];
  const viewport = revisionUi["revision-source-viewport"];
  const bounds = revisionSource?.bounds;
  if (!bounds) return;
  const scale = zoom ? Math.max(1, Math.min(3, 0.95 / (bounds.right - bounds.left))) : 1;
  figure.style.width = `${100 * scale}%`;
  const focusHeight = Math.max(180, (bounds.bottom - bounds.top) * figure.clientHeight + 60);
  viewport.style.setProperty("--revision-focus-height", zoom ? `${focusHeight}px` : "62vh");
  viewport.scrollLeft = zoom ? ((bounds.left + bounds.right) / 2) * figure.clientWidth - viewport.clientWidth / 2 : 0;
  viewport.scrollTop = zoom ? ((bounds.top + bounds.bottom) / 2) * figure.clientHeight - viewport.clientHeight / 2 : 0;
  revisionSource.zoomed = zoom;
  revisionUi["revision-source-zoom"].textContent = zoom ? "Fit page" : "Zoom to passage";
}

async function openRevisionSource(item) {
  revisionSourceController?.abort();
  const controller = new AbortController();
  revisionSourceController = controller;
  revisionSource = { item, revision: null };
  revisionUi["revision-source-title"].textContent = item.title;
  revisionUi["revision-source-excerpt"].textContent = item.excerpt || item.prompt || "Whole scan";
  revisionUi["revision-source-recall"].hidden = revisionUi["revision-study"].open;
  revisionUi["revision-full-scan"].href = `/pages/${item.page_id}/image`;
  revisionUi["revision-original"].hidden = !item.original_format;
  revisionUi["revision-original"].href = `/pages/${item.page_id}/original`;
  revisionUi["locate-revision-source"].hidden = !item.excerpt;
  revisionUi["locate-revision-source"].disabled = true;
  revisionUi["revision-source-viewport"].hidden = true;
  revisionUi["revision-source-viewport"].style.removeProperty("--revision-focus-height");
  revisionUi["revision-source-figure"].style.removeProperty("width");
  revisionUi["revision-source-zoom"].hidden = true;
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
    revisionUi["revision-source-viewport"].hidden = false;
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
    if (boxes.length) {
      revisionSource.bounds = {
        left: Math.min(...boxes.map((box) => box.x)),
        right: Math.max(...boxes.map((box) => box.x + box.width)),
        top: boxes[0].y,
        bottom: Math.max(...boxes.map((box) => box.y + box.height)),
      };
      revisionUi["revision-source-zoom"].hidden = false;
      zoomRevisionSource(true);
      revisionUi["revision-source-viewport"].scrollIntoView({ block: "nearest" });
    }
  } catch (error) {
    if (!signal.aborted) showStatus(revisionUi["revision-source-status"], error.message, true);
  } finally {
    if (!signal.aborted) button.disabled = false;
  }
});

revisionUi["revision-source-zoom"].addEventListener("click", () => zoomRevisionSource(!revisionSource?.zoomed));
revisionUi["start-revision-study"].addEventListener("click", () => startRevisionStudy(revisionItems().filter((item) => item.mask || item.excerpt)));
revisionUi["study-missed-passages"].addEventListener("click", () => startRevisionStudy(revisionItems().filter((item) => item.review_state === "again")));
revisionUi["retry-revision-study"].addEventListener("click", () => startRevisionStudy(revisionStudy.missed));
revisionUi["close-revision-study"].addEventListener("click", () => revisionUi["revision-study"].close());
revisionUi["revision-study"].addEventListener("cancel", (event) => { if (revisionStudy?.busy) event.preventDefault(); });
revisionUi["revision-study"].addEventListener("close", () => {
  revisionStudy = null;
  revisionUi["revision-study-image"].removeAttribute("src");
  revisionUi["start-revision-study"].focus();
});
revisionUi["show-revision-answer"].addEventListener("click", () => {
  revisionUi["revision-study-clue"].hidden = true;
  revisionUi["show-revision-answer"].hidden = true;
  revisionUi["revision-study-answer"].hidden = false;
  if (revisionStudy.cards[revisionStudy.index].mask) {
    revisionUi["revision-study-mask"].hidden = true;
    revisionUi["revision-study-image"].alt = "Handwritten scan with the answer revealed";
    revisionUi["study-view-source"].focus();
  } else {
    revisionUi["revision-study-excerpt"].focus();
  }
});
revisionUi["study-view-source"].addEventListener("click", () => openRevisionSource(revisionStudy.cards[revisionStudy.index]));
revisionUi["revision-study-again"].addEventListener("click", () => rateRevisionStudy("again"));
revisionUi["revision-study-got-it"].addEventListener("click", () => rateRevisionStudy("got_it"));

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
    if (added && !revisionUi.revise.hidden && !revisionUi["revision-find"].hidden && revisionUi["revision-query"].value.trim()) {
      searchRevisionPassages();
    }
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
revisionUi["close-revision-collect"].addEventListener("click", () => revisionUi["revision-collect-dialog"].close());
revisionUi["revision-collect-new"].addEventListener("click", () => {
  revisionUi["revision-collect-dialog"].close();
  showTopicEditor(null, passageToCollect);
});
revisionUi["revision-collect-dialog"].addEventListener("cancel", (event) => {
  if (revisionUi["save-revision-collect"].disabled) event.preventDefault();
});
revisionUi["revision-collect-form"].addEventListener("submit", async (event) => {
  event.preventDefault();
  const topicId = revisionUi["revision-target-topic"].value;
  const buttons = ["save-revision-collect", "close-revision-collect", "revision-collect-new"];
  for (const key of buttons) revisionUi[key].disabled = true;
  try {
    await saveToRevisionTopic(topicId, passageToCollect);
    revisionUi["revision-collect-dialog"].close();
    window.location.hash = `#revise/${topicId}`;
  } catch (error) {
    showStatus(revisionUi["revision-collect-status"], error.message, true);
  } finally {
    for (const key of buttons) revisionUi[key].disabled = false;
  }
});
revisionUi["close-revision-source"].addEventListener("click", () => revisionUi["revision-source"].close());
revisionUi["revision-source-recall"].addEventListener("click", () => {
  const { page_id: id, title, subject } = revisionSource.item;
  revisionUi["revision-source"].close();
  openHideRecall({ id, title, subject });
});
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
    if (passageForNewTopic) await saveToRevisionTopic(topic.id, passageForNewTopic);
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
  if (!editingRevisionTopic || !window.confirm("Remove this topic and its saved passages and cards?")) return;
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
