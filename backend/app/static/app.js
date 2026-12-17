const API = "";

const queryInput = document.getElementById("queryInput");
const lookupBtn = document.getElementById("lookupBtn");
const statusText = document.getElementById("statusText");
const metadataPanel = document.getElementById("metadataPanel");
const metaFullscreenBtn = document.getElementById("metaFullscreenBtn");
const metaModal = document.getElementById("metaModal");
const metaModalClose = document.getElementById("metaModalClose");
const metaModalBody = document.getElementById("metaModalBody");

const lnkScopus = document.getElementById("lnkScopus");
const lnkWos = document.getElementById("lnkWos");
const lnkOpenAlex = document.getElementById("lnkOpenAlex");
const importBuilderFile = document.getElementById("importBuilderFile");
const importBuilderStartBtn = document.getElementById("importBuilderStartBtn");
const importBuilderStatus = document.getElementById("importBuilderStatus");
const importBuilderPreviewWrap = document.getElementById("importBuilderPreviewWrap");
const importBuilderPreviewBody = document.getElementById("importBuilderPreviewBody");
const downloadRisBtn = document.getElementById("downloadRisBtn");
const downloadBibtexBtn = document.getElementById("downloadBibtexBtn");
const downloadReviewBtn = document.getElementById("downloadReviewBtn");
let importBuilderPollHandle = null;
let currentImportBuilderJobId = null;

lookupBtn.addEventListener("click", fetchLookup);
importBuilderStartBtn.addEventListener("click", startImportBuilder);
downloadRisBtn.addEventListener("click", (event) => handleImportDownload(event, "ris"));
downloadBibtexBtn.addEventListener("click", (event) => handleImportDownload(event, "bibtex"));
metaFullscreenBtn.addEventListener("click", openMetadataModal);
metaModalClose.addEventListener("click", closeMetadataModal);
metaModal.addEventListener("click", (event) => {
  if (event.target === metaModal) closeMetadataModal();
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && !metaModal.hidden) {
    closeMetadataModal();
  }
});

queryInput.addEventListener("keydown", (event) => {
  if (event.key === "Enter") {
    event.preventDefault();
    fetchLookup();
  }
});

disableImportDownloads();

function selectedQueryType() {
  if (document.getElementById("qtDoi").checked) return "doi";
  if (document.getElementById("qtTitle").checked) return "title";
  return "auto";
}

async function fetchLookup() {
  hideError();

  const query = (queryInput.value || "").trim();
  if (!query) {
    showError("Enter a DOI or title.");
    return;
  }

  statusText.textContent = "Fetching metadata...";
  metadataPanel.innerHTML = "";
  setMetadataExpandable(false);

  const payload = {
    query,
    query_type: selectedQueryType(),
  };

  const res = await fetch(`${API}/api/lookup`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });

  if (!res.ok) {
    const text = await res.text();
    showError(`Lookup failed: ${text}`);
    statusText.textContent = "Lookup failed";
    return;
  }

  const data = await res.json();

  if (data.requires_confirmation) {
    renderCandidates(data.candidates || []);
    statusText.textContent = data.message || "Please confirm candidate";
    renderLinks({});
    return;
  }

  statusText.textContent = `Resolved DOI: ${data.resolved.doi} | Title: ${data.resolved.title} | Journal: ${data.resolved.journal} | Year: ${data.resolved.year}`;
  renderMetadataTable(data.structured_output || "Not available");

  const links = data.links || {};
  renderLinks(links);
}

function renderCandidates(candidates) {
  if (!candidates.length) {
    metadataPanel.innerHTML = '<div class="metaItem">No candidates found.</div>';
    setMetadataExpandable(true);
    return;
  }
  const rows = candidates
    .map((c, idx) => {
      return `${idx + 1}. DOI: ${c.doi || "Not available"}\n   Title: ${c.title || "Not available"}\n   Journal: ${c.journal || "Not available"}\n   Year: ${c.year || "Not available"}\n   Match score: ${c.score}`;
    })
    .join("\n\n");
  metadataPanel.innerHTML = `<pre class="report">${escapeHtml(rows)}</pre>`;
  setMetadataExpandable(true);
}

function renderMetadataTable(reportText) {
  const normalized = (reportText || "").trim();
  if (!normalized || normalized.toLowerCase() === "not available") {
    metadataPanel.innerHTML = '<div class="metaItem">No metadata report available.</div>';
    setMetadataExpandable(true);
    return;
  }

  const rows = parseStructuredReport(normalized);
  if (!rows.length) {
    metadataPanel.innerHTML = `<pre class="report">${escapeHtml(normalized)}</pre>`;
    setMetadataExpandable(true);
    return;
  }

  metadataPanel.innerHTML = buildMetadataTable(rows);
  setMetadataExpandable(true);
}

function parseStructuredReport(text) {
  const lines = text.split("\n");
  const rows = [];
  let section = "Overview";
  let lastRow = null;

  for (const rawLine of lines) {
    const line = rawLine.trim();
    if (!line) continue;
    if (/^[=-]{5,}$/.test(line)) continue;

    const isLikelySectionHeader =
      line.endsWith(":") &&
      !line.startsWith("-") &&
      !line.startsWith("\u2192") &&
      !/^\d+\./.test(line);

    if (isLikelySectionHeader) {
      section = line.slice(0, -1).trim() || section;
      lastRow = null;
      continue;
    }

    const bulletPair = line.match(/^(?:-|\u2192)\s*([^:]+):\s*(.*)$/);
    if (bulletPair) {
      const row = { section, field: bulletPair[1].trim(), value: bulletPair[2].trim() || "-" };
      rows.push(row);
      lastRow = row;
      continue;
    }

    const pair = line.match(/^([^:]{2,}):\s*(.*)$/);
    if (pair) {
      const row = { section, field: pair[1].trim(), value: pair[2].trim() || "-" };
      rows.push(row);
      lastRow = row;
      continue;
    }

    const orderedItem = line.match(/^\d+\.\s*(.+)$/);
    if (orderedItem) {
      const row = { section, field: "Item", value: orderedItem[1].trim() };
      rows.push(row);
      lastRow = row;
      continue;
    }

    if (lastRow) {
      if (lastRow.value === "-" || !lastRow.value) {
        lastRow.value = line;
      } else {
        lastRow.value = `${lastRow.value}\n${line}`;
      }
    } else {
      const row = { section, field: "Note", value: line };
      rows.push(row);
      lastRow = row;
    }
  }

  return rows;
}

function buildMetadataTable(rows) {
  let section = "";
  const body = rows
    .map((row) => {
      let out = "";
      if (row.section !== section) {
        section = row.section;
        out += `<tr class="metaSectionRow"><th colspan="2">${escapeHtml(section)}</th></tr>`;
      }
      out += `<tr><th scope="row">${escapeHtml(row.field)}</th><td>${escapeHtml(row.value)}</td></tr>`;
      return out;
    })
    .join("");

  return `<div class="metaTableWrap"><table class="metaTable"><tbody>${body}</tbody></table></div>`;
}

function setMetadataExpandable(enabled) {
  metaFullscreenBtn.disabled = !enabled;
}

function openMetadataModal() {
  if (metaFullscreenBtn.disabled || !metadataPanel.innerHTML.trim()) return;
  metaModalBody.innerHTML = metadataPanel.innerHTML;
  metaModal.hidden = false;
  document.body.classList.add("modalOpen");
}

function closeMetadataModal() {
  metaModal.hidden = true;
  document.body.classList.remove("modalOpen");
}

function renderLinks(links) {
  setLink(lnkScopus, links.scopus);
  setLink(lnkWos, links.web_of_science);
  setLink(lnkOpenAlex, links.openalex);
}

async function startImportBuilder() {
  hideError();

  const file = importBuilderFile.files && importBuilderFile.files[0];
  if (!file) {
    showError("Select a CSV or XLSX file for Gap-to-Import Builder.");
    return;
  }

  disableImportDownloads();
  importBuilderPreviewWrap.hidden = true;
  importBuilderPreviewBody.innerHTML = "";
  currentImportBuilderJobId = null;
  importBuilderStartBtn.disabled = true;
  importBuilderStatus.textContent = "Uploading file and starting background job...";

  const formData = new FormData();
  formData.append("file", file);

  try {
    const response = await fetch(`${API}/api/import-builder/upload`, {
      method: "POST",
      body: formData,
    });

    if (!response.ok) {
      importBuilderStartBtn.disabled = false;
      importBuilderStatus.textContent = "Import-builder upload failed.";
      showError(`Import-builder upload failed: ${await response.text()}`);
      return;
    }

    const payload = await response.json();
    monitorImportBuilderJob(payload.job_id);
  } catch (error) {
    importBuilderStartBtn.disabled = false;
    importBuilderStatus.textContent = "Import-builder upload failed.";
    showError(`Import-builder upload failed: ${error.message || error}`);
  }
}

function monitorImportBuilderJob(jobId) {
  if (importBuilderPollHandle) {
    clearInterval(importBuilderPollHandle);
    importBuilderPollHandle = null;
  }

  const update = async () => {
    try {
      const response = await fetch(`${API}/api/import-builder/${jobId}`);
      if (!response.ok) {
        clearInterval(importBuilderPollHandle);
        importBuilderPollHandle = null;
        importBuilderStartBtn.disabled = false;
        importBuilderStatus.textContent = "Failed to fetch import-builder status.";
        showError(`Import-builder status failed: ${await response.text()}`);
        return;
      }

      const data = await response.json();
      const pct = Math.round((Number(data.progress || 0)) * 100);
      importBuilderStatus.textContent =
        `Status: ${data.status} | ${pct}% | ${data.processed_records}/${data.total_records} rows | enriched=${data.enriched_count}, low_confidence=${data.low_confidence_count}, not_found=${data.not_found_count}`;

      if (data.status === "failed") {
        clearInterval(importBuilderPollHandle);
        importBuilderPollHandle = null;
        importBuilderStartBtn.disabled = false;
        showError(data.error || "Import-builder job failed.");
        return;
      }

      if (data.status === "completed") {
        clearInterval(importBuilderPollHandle);
        importBuilderPollHandle = null;
        importBuilderStartBtn.disabled = false;
        currentImportBuilderJobId = jobId;
        await loadImportBuilderResults(jobId);
        enableImportDownloads(jobId);
      }
    } catch (error) {
      clearInterval(importBuilderPollHandle);
      importBuilderPollHandle = null;
      importBuilderStartBtn.disabled = false;
      importBuilderStatus.textContent = "Failed to fetch import-builder status.";
      showError(`Import-builder status failed: ${error.message || error}`);
    }
  };

  update();
  importBuilderPollHandle = setInterval(update, 2500);
}

function disableImportDownloads() {
  [downloadRisBtn, downloadBibtexBtn, downloadReviewBtn].forEach((link) => {
    link.href = "#";
    link.style.opacity = "0.45";
    link.style.pointerEvents = "none";
    link.setAttribute("aria-disabled", "true");
  });
}

function enableImportDownloads(jobId) {
  setImportDownloadLink(downloadRisBtn, `${API}/api/import-builder/${jobId}/download?format=ris`);
  setImportDownloadLink(downloadBibtexBtn, `${API}/api/import-builder/${jobId}/download?format=bibtex`);
  setImportDownloadLink(downloadReviewBtn, `${API}/api/import-builder/${jobId}/download?format=review`);
}

function setImportDownloadLink(element, href) {
  element.href = href;
  element.style.opacity = "1";
  element.style.pointerEvents = "auto";
  element.setAttribute("aria-disabled", "false");
}

async function loadImportBuilderResults(jobId) {
  const response = await fetch(`${API}/api/import-builder/${jobId}/results`);
  if (!response.ok) {
    showError(`Failed to load import-builder results: ${await response.text()}`);
    importBuilderPreviewWrap.hidden = true;
    return;
  }
  const payload = await response.json();
  renderImportBuilderPreview(payload.rows || [], payload.selected_row_numbers || []);
}

function renderImportBuilderPreview(rows, selectedRowNumbers) {
  if (!rows.length) {
    importBuilderPreviewWrap.hidden = true;
    importBuilderPreviewBody.innerHTML = "";
    return;
  }

  const selected = new Set((selectedRowNumbers || []).map((value) => Number(value)));
  importBuilderPreviewBody.innerHTML = rows
    .map((row) => {
      const rowNumber = Number(row.row_number || 0);
      const eligible = row.export_eligible === true;
      const checked = selected.has(rowNumber) ? "checked" : "";
      const disabled = eligible ? "" : "disabled";
      const hkustLabel = row.hkust_author_flag ? "Yes" : "No";
      return `
        <tr>
          <td><input class="importRowInclude" type="checkbox" data-row-number="${rowNumber}" ${checked} ${disabled} /></td>
          <td>${escapeHtml(row.resolved_title || row.input_title || "")}</td>
          <td>${escapeHtml(row.resolved_doi || row.input_doi || "")}</td>
          <td>${escapeHtml(row.status || "")}</td>
          <td>${escapeHtml(hkustLabel)}</td>
        </tr>
      `;
    })
    .join("");

  importBuilderPreviewWrap.hidden = false;
  document.querySelectorAll(".importRowInclude").forEach((checkbox) => {
    checkbox.addEventListener("change", async () => {
      if (!currentImportBuilderJobId) return;
      await persistImportBuilderSelection(currentImportBuilderJobId);
    });
  });
}

function selectedImportBuilderRows() {
  return Array.from(document.querySelectorAll(".importRowInclude:checked"))
    .map((checkbox) => Number(checkbox.dataset.rowNumber || "0"))
    .filter((value) => Number.isInteger(value) && value > 0);
}

async function persistImportBuilderSelection(jobId) {
  const rowNumbers = selectedImportBuilderRows();
  const response = await fetch(`${API}/api/import-builder/${jobId}/selection`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ row_numbers: rowNumbers }),
  });
  if (!response.ok) {
    showError(`Failed to save import selection: ${await response.text()}`);
    return false;
  }
  return true;
}

async function handleImportDownload(event, format) {
  event.preventDefault();
  if (event.currentTarget.getAttribute("aria-disabled") === "true") {
    return;
  }
  if (!currentImportBuilderJobId) {
    showError("No completed import-builder job found.");
    return;
  }

  const saved = await persistImportBuilderSelection(currentImportBuilderJobId);
  if (!saved) {
    return;
  }
  window.location.href = `${API}/api/import-builder/${currentImportBuilderJobId}/download?format=${format}`;
}

function setLink(element, url) {
  if (url) {
    element.href = url;
    element.style.opacity = "1";
    element.style.pointerEvents = "auto";
  } else {
    element.href = "#";
    element.style.opacity = "0.45";
    element.style.pointerEvents = "none";
  }
}

function showError(msg) {
  const box = document.getElementById("errorBox");
  box.hidden = false;
  box.textContent = msg;
}

function hideError() {
  const box = document.getElementById("errorBox");
  box.hidden = true;
  box.textContent = "";
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}
