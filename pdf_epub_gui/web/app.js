const byId = (id) => document.getElementById(id);
const form = byId("conversion-form");
const fields = byId("main-fields");
const fileInput = byId("file-input");
const dropArea = byId("drop-area");
const convertButton = byId("convert");
const progress = byId("progress");
const progressPanel = byId("progress-panel");
const errorNotice = byId("error");
const result = byId("result");
const language = byId("language");
const accessKey = document.documentElement.dataset.key;
const maxFileSizeMb = Number(document.documentElement.dataset.maxUploadMb);
const maxFileSize = maxFileSizeMb * 1024 * 1024;

let selectedFile = null;
let busy = false;

function fileSize(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function showError(message) {
  errorNotice.textContent = message;
  errorNotice.hidden = !message;
}

function clearResult() {
  result.hidden = true;
  byId("convert-actions").hidden = false;
  byId("save-book").removeAttribute("href");
  byId("save-report").removeAttribute("href");
}

function updateControls() {
  fields.disabled = busy;
  convertButton.disabled = busy || !selectedFile;
}

function selectFile(file) {
  if (!file || busy) return;
  if (!file.name.toLowerCase().endsWith(".pdf")) {
    showError("Choose a file ending in .pdf.");
    return;
  }
  if (!file.size || file.size > maxFileSize) {
    showError(`Choose a PDF between 1 byte and ${maxFileSizeMb} MB.`);
    return;
  }
  selectedFile = file;
  byId("title").value = "";
  byId("author").value = "";
  byId("file-name").textContent = file.name;
  byId("file-size").textContent = fileSize(file.size);
  byId("upload-prompt").hidden = true;
  byId("file-preview").hidden = false;
  byId("announcement").textContent = `${file.name} selected.`;
  clearResult();
  showError("");
  updateControls();
  convertButton.focus();
}

byId("choose-file").addEventListener("click", () => fileInput.click());
byId("change-file").addEventListener("click", () => fileInput.click());
fileInput.addEventListener("change", () => {
  selectFile(fileInput.files[0]);
  fileInput.value = "";
});

let dragDepth = 0;
dropArea.addEventListener("dragenter", (event) => {
  event.preventDefault();
  dragDepth += 1;
  if (!busy) dropArea.classList.add("is-dragging");
});
dropArea.addEventListener("dragover", (event) => {
  event.preventDefault();
  event.dataTransfer.dropEffect = busy ? "none" : "copy";
});
dropArea.addEventListener("dragleave", () => {
  dragDepth = Math.max(0, dragDepth - 1);
  if (!dragDepth) dropArea.classList.remove("is-dragging");
});
dropArea.addEventListener("drop", (event) => {
  dragDepth = 0;
  dropArea.classList.remove("is-dragging");
  event.preventDefault();
  if (busy) return;
  if (event.dataTransfer.files.length > 1) {
    showError("Choose one PDF at a time.");
    return;
  }
  selectFile(event.dataTransfer.files[0]);
});
for (const eventType of ["dragover", "drop"]) {
  window.addEventListener(eventType, (event) => {
    if (event.dataTransfer.types.includes("Files")) event.preventDefault();
  });
}

function updateLanguage() {
  byId("custom-language").hidden = language.value !== "other";
}

language.addEventListener("change", updateLanguage);
document.querySelector(".settings").addEventListener("change", () => {
  if (!result.hidden) {
    clearResult();
    byId("announcement").textContent = "Settings changed. Convert again to apply them.";
  }
});

function optionsFor(file) {
  const hasCustomLanguage = language.value === "other";
  return {
    name: file.name,
    title: byId("title").value,
    author: byId("author").value,
    language: hasCustomLanguage ? byId("language-tag").value : language.value,
    ocrLanguage: hasCustomLanguage ? byId("ocr-language").value : language.selectedOptions[0].dataset.ocr,
    ocr: byId("ocr").value,
    cover: byId("cover").checked,
    preserveLayout: byId("preserve-layout").checked,
    proof: byId("proof").checked,
  };
}

async function request(path, { headers, ...options } = {}) {
  const response = await fetch(path, {
    ...options,
    headers: { "X-Pdf-Epub-Key": accessKey, ...headers },
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error);
  return data;
}

function showProgress(label, completed = 0, total = 0) {
  progressPanel.hidden = false;
  byId("progress-label").textContent = label;
  byId("progress-count").textContent = total ? `${completed} / ${total} pages` : "";
  if (total) {
    progress.max = total;
    progress.value = completed;
  } else {
    progress.removeAttribute("value");
  }
}

function showResult(path, job) {
  byId("save-book").href = `${path}/book`;
  const preserved = job.preservedPages || 0;
  byId("preserved-count").hidden = !preserved;
  byId("preserved-count").textContent = `${preserved} ${preserved === 1 ? "page keeps its" : "pages keep their"} original layout.`;
  byId("save-report").href = `${path}/report`;
  byId("save-report").hidden = !job.report;
  byId("report-count").hidden = !job.report;
  byId("report-count").textContent = job.differences
    ? `${job.differences} ${job.differences === 1 ? "difference" : "differences"} flagged for review.`
    : "No differences flagged.";
  byId("convert-actions").hidden = true;
  result.hidden = false;
  byId("announcement").textContent = "Your EPUB is ready.";
  byId("save-book").focus();
}

async function awaitConversion(path) {
  let job = await request(path);
  while (job.state === "running") {
    const label = job.total && job.completed === job.total ? "Packaging your EPUB…" : "Converting pages…";
    showProgress(label, job.completed, job.total);
    await new Promise((resolve) => setTimeout(resolve, 350));
    job = await request(path);
  }
  if (job.state === "failed") throw new Error(job.error);
  showResult(path, job);
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!selectedFile || busy) return;
  busy = true;
  updateControls();
  showError("");
  clearResult();
  showProgress("Preparing PDF…");
  byId("announcement").textContent = "Conversion started.";
  try {
    const settings = encodeURIComponent(JSON.stringify(optionsFor(selectedFile)));
    const task = await request("/jobs", {
      method: "POST",
      body: selectedFile,
      headers: { "Content-Type": "application/pdf", "X-Pdf-Epub-Options": settings },
    });
    await awaitConversion(`/jobs/${task.id}`);
  } catch (error) {
    showError(error instanceof TypeError ? "Connection lost. Check that PDF - Epub is running and try again." : error.message);
  } finally {
    busy = false;
    progressPanel.hidden = true;
    updateControls();
  }
});

byId("convert-another").addEventListener("click", () => {
  selectedFile = null;
  form.reset();
  updateLanguage();
  updateControls();
  clearResult();
  showError("");
  byId("upload-prompt").hidden = false;
  byId("file-preview").hidden = true;
  byId("choose-file").focus();
});

const guide = byId("guide");
function openGuide(terminal) {
  byId("guide-content").hidden = terminal;
  byId("terminal-content").hidden = !terminal;
  guide.setAttribute("aria-labelledby", terminal ? "terminal-title" : "guide-title");
  guide.showModal();
}
byId("open-guide").addEventListener("click", () => openGuide(false));
byId("open-terminal").addEventListener("click", () => openGuide(true));
