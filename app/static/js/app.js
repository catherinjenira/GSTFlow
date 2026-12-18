/* GSTFlow Frontend Interactions */
document.addEventListener("DOMContentLoaded", () => {
  if (window.lucide) {
    window.lucide.createIcons();
  }

  // Notifications dropdown
  const notifBtn = document.getElementById("notifToggleBtn");
  const notifMenu = document.getElementById("notifDropdown");
  if (notifBtn && notifMenu) {
    notifBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      notifMenu.classList.toggle("open");
    });
    document.addEventListener("click", () => notifMenu.classList.remove("open"));
  }

  // Bulk Upload Dropzone
  const dropzone = document.getElementById("uploadDropzone");
  const fileInput = document.getElementById("invoiceFileInput");
  const uploadForm = document.getElementById("bulkUploadForm");
  const fileListLabel = document.getElementById("selectedFilesLabel");
  const progressWrap = document.getElementById("uploadProgressWrap");
  const progressFill = document.getElementById("uploadProgressFill");
  const uploadStatusText = document.getElementById("uploadStatusText");
  const uploadResultsBox = document.getElementById("uploadResultsBox");

  if (dropzone && fileInput && uploadForm) {
    const updateLabel = () => {
      if (!fileInput.files || fileInput.files.length === 0) {
        fileListLabel.textContent = "Drag and drop PDF, JPG, JPEG, or PNG invoices here, or click to select files.";
      } else {
        fileListLabel.textContent = `${fileInput.files.length} file(s) selected for upload.`;
      }
    };

    dropzone.addEventListener("click", () => fileInput.click());
    fileInput.addEventListener("change", updateLabel);

    dropzone.addEventListener("dragover", (e) => {
      e.preventDefault();
      dropzone.classList.add("dragover");
    });
    dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
    dropzone.addEventListener("drop", (e) => {
      e.preventDefault();
      dropzone.classList.remove("dragover");
      if (e.dataTransfer && e.dataTransfer.files.length) {
        fileInput.files = e.dataTransfer.files;
        updateLabel();
      }
    });

    uploadForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!fileInput.files || fileInput.files.length === 0) {
        uploadStatusText.textContent = "Please select at least one PDF or image file.";
        return;
      }

      const clientSelect = document.getElementById("uploadClientId");
      const fySelect = document.getElementById("uploadFyId");
      const files = Array.from(fileInput.files);

      progressWrap.style.display = "block";
      progressFill.style.width = "5%";
      uploadStatusText.textContent = `Uploading and extracting 0 / ${files.length}...`;
      uploadResultsBox.innerHTML = "";

      let completed = 0;
      const allResults = [];

      // Process in small batches for live progress feedback
      const batchSize = 3;
      for (let i = 0; i < files.length; i += batchSize) {
        const batch = files.slice(i, i + batchSize);
        const fd = new FormData();
        fd.append("client_id", clientSelect.value);
        fd.append("financial_year_id", fySelect.value);
        batch.forEach((f) => fd.append("files", f));

        try {
          const resp = await fetch("/api/invoices/upload", {
            method: "POST",
            body: fd,
          });
          const data = await resp.json();
          if (data.results) {
            allResults.push(...data.results);
          }
        } catch (err) {
          batch.forEach((f) =>
            allResults.push({ filename: f.name, status: "Error", error: String(err) })
          );
        }

        completed += batch.length;
        const pct = Math.round((completed / files.length) * 100);
        progressFill.style.width = `${pct}%`;
        uploadStatusText.textContent = `Processed ${completed} / ${files.length} invoice(s)...`;
      }

      uploadStatusText.textContent = `Completed ${files.length} file(s). Reloading inbox...`;
      const summaryHtml = allResults
        .map((r) => {
          const badge = r.error ? "badge-critical" : "badge-approved";
          const link = r.invoice_id ? ` <a href="/review/${r.invoice_id}">Review</a>` : "";
          return `<div style="padding:4px 0;font-size:12.5px;"><span class="badge ${badge}">${r.status}</span> <strong>${r.filename}</strong>${link}${r.error ? ` — ${r.error}` : ""}</div>`;
        })
        .join("");
      uploadResultsBox.innerHTML = summaryHtml;
      setTimeout(() => window.location.reload(), 1200);
    });
  }

  // Document Preview Zoom & Page Navigation on Review Screen
  const previewImg = document.getElementById("docPreviewImg");
  const zoomLabel = document.getElementById("zoomLevelLabel");
  const pageLabel = document.getElementById("pageNumLabel");
  if (previewImg) {
    let zoom = 1.0;
    let currentPage = 1;
    const totalPages = parseInt(previewImg.dataset.totalPages || "1", 10);
    const docId = previewImg.dataset.docId;

    const applyZoom = () => {
      previewImg.style.transform = `scale(${zoom})`;
      if (zoomLabel) zoomLabel.textContent = `${Math.round(zoom * 100)}%`;
    };
    const updatePage = () => {
      previewImg.src = `/documents/${docId}/page/${currentPage}`;
      if (pageLabel) pageLabel.textContent = `Page ${currentPage} / ${totalPages}`;
    };

    document.getElementById("zoomInBtn")?.addEventListener("click", () => {
      zoom = Math.min(2.2, +(zoom + 0.15).toFixed(2));
      applyZoom();
    });
    document.getElementById("zoomOutBtn")?.addEventListener("click", () => {
      zoom = Math.max(0.5, +(zoom - 0.15).toFixed(2));
      applyZoom();
    });
    document.getElementById("zoomResetBtn")?.addEventListener("click", () => {
      zoom = 1.0;
      applyZoom();
    });
    document.getElementById("prevPageBtn")?.addEventListener("click", () => {
      if (currentPage > 1) {
        currentPage -= 1;
        updatePage();
      }
    });
    document.getElementById("nextPageBtn")?.addEventListener("click", () => {
      if (currentPage < totalPages) {
        currentPage += 1;
        updatePage();
      }
    });
  }
});
