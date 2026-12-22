const pdfSelectionPanel = document.querySelector("#pdf-selection");
const pdfPageOrder = document.querySelector("#pdf-page-order");
const downloadSelection = document.querySelector("#download-selection");
const pdfSelectionStatus = document.querySelector("#pdf-selection-status");
const pdfIncludeText = document.querySelector("#pdf-include-text");
const libraryPdfCompact = document.querySelector("#library-pdf-compact");
let selectedPdfPages = [];

function pdfDownloadUrl(path) {
  const url = new URL(path, window.location.origin);
  if (pdfIncludeText.checked) url.searchParams.set("include_text", "true");
  if (libraryPdfCompact.checked) url.searchParams.set("compact", "true");
  return url.pathname + url.search;
}

function setPdfDownload(link, path) {
  link.dataset.pdfDownload = path;
  link.href = pdfDownloadUrl(path);
}

for (const option of [pdfIncludeText, libraryPdfCompact]) {
  option.addEventListener("change", () => {
    for (const link of document.querySelectorAll("[data-pdf-download]")) {
      setPdfDownload(link, link.dataset.pdfDownload);
    }
  });
}

function pdfPageSelector(page) {
  const checkbox = document.createElement("input");
  checkbox.type = "checkbox";
  checkbox.dataset.pdfPage = page.id;
  checkbox.setAttribute("aria-label", `Select ${page.title} for PDF`);
  const index = selectedPdfPages.findIndex((selected) => selected.id === page.id);
  checkbox.checked = index !== -1;
  if (checkbox.checked) selectedPdfPages[index] = page;
  checkbox.addEventListener("change", () => {
    if (checkbox.checked) {
      selectedPdfPages.push(page);
      renderPdfSelection();
    } else {
      forgetPdfPage(page.id);
    }
  });
  return checkbox;
}

function forgetPdfPage(id) {
  selectedPdfPages = selectedPdfPages.filter((page) => page.id !== id);
  renderPdfSelection();
}

function renderPdfSelection() {
  const ids = new Set(selectedPdfPages.map((page) => page.id));
  document.querySelectorAll("[data-pdf-page]").forEach((checkbox) => {
    checkbox.checked = ids.has(checkbox.dataset.pdfPage);
  });
  pdfSelectionPanel.hidden = selectedPdfPages.length === 0;
  pdfPageOrder.replaceChildren();

  selectedPdfPages.forEach((page, index) => {
    const item = document.createElement("li");
    item.textContent = page.title;
    const actions = document.createElement("span");
    actions.className = "scan-actions";
    for (const [label, step] of [["Move up", -1], ["Move down", 1]]) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "read-text";
      button.textContent = label;
      button.setAttribute("aria-label", `${label}: ${page.title}`);
      const target = index + step;
      button.disabled = target < 0 || target >= selectedPdfPages.length;
      button.addEventListener("click", () => {
        [selectedPdfPages[index], selectedPdfPages[target]] = [selectedPdfPages[target], page];
        renderPdfSelection();
        const nextButtons = [...pdfPageOrder.children[target].querySelectorAll("button")];
        (nextButtons.find((next) => next.textContent === label && !next.disabled)
          || nextButtons.find((next) => !next.disabled)).focus();
      });
      actions.append(button);
    }
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "read-text";
    remove.textContent = "Remove from selection";
    remove.setAttribute("aria-label", `Remove ${page.title} from PDF selection`);
    remove.addEventListener("click", () => {
      forgetPdfPage(page.id);
      const checkbox = [...document.querySelectorAll("[data-pdf-page]")]
        .find((input) => input.dataset.pdfPage === page.id);
      (checkbox || (pdfSelectionPanel.hidden ? document.querySelector("#library-query") : downloadSelection)).focus();
    });
    actions.append(remove);
    item.append(actions);
    pdfPageOrder.append(item);
  });
}

downloadSelection.addEventListener("click", async () => {
  if (!selectedPdfPages.length) return;
  downloadSelection.disabled = true;
  showStatus(pdfSelectionStatus, "Preparing PDF…");
  try {
    const response = await fetch(pdfDownloadUrl("/library/selection.pdf"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(selectedPdfPages.map((page) => page.id)),
    });
    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new Error(typeof error.detail === "string" ? error.detail : "The PDF could not be downloaded.");
    }
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement("a");
    link.href = url;
    link.download = "notelens-selection.pdf";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    showStatus(pdfSelectionStatus, "PDF ready.");
  } catch (error) {
    showStatus(pdfSelectionStatus, error.message, true);
  } finally {
    downloadSelection.disabled = false;
  }
});
