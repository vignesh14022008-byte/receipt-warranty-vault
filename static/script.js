/* ==========================================================================
   Receipt & Warranty Vault — Frontend Application Logic
   ========================================================================== */

(() => {
  "use strict";

  const state = {
    currentView: "dashboard",
    selectedFile: null,
    selectedFileUrl: null,
    warrantyStatusFilter: "all",
    warrantySearch: "",
    allReceiptsCache: [],
    currentDetailReceipt: null,
    confirmCallback: null,
    maxFileBytes: 15 * 1024 * 1024,
  };

  // DOM References
  const sidebar = document.getElementById("sidebar");
  const sidebarOverlay = document.getElementById("sidebarOverlay");
  const openSidebarBtn = document.getElementById("openSidebarBtn");
  const closeSidebarBtn = document.getElementById("closeSidebarBtn");
  const navItems = document.querySelectorAll(".nav-item[data-view]");
  const views = document.querySelectorAll(".view");

  const pageTitle = document.getElementById("pageTitle");
  const pageSubtitle = document.getElementById("pageSubtitle");
  const quickUploadBtn = document.getElementById("quickUploadBtn");
  const toastContainer = document.getElementById("toastContainer");

  const aiStatusDot = document.getElementById("aiStatusDot");
  const aiStatusText = document.getElementById("aiStatusText");
  const aiModelText = document.getElementById("aiModelText");
  const apiKeyBanner = document.getElementById("apiKeyBanner");
  const navExpiringBadge = document.getElementById("navExpiringBadge");

  // Upload & Form elements
  const dropZone = document.getElementById("dropZone");
  const receiptFileInput = document.getElementById("receiptFileInput");
  const filePreviewBox = document.getElementById("filePreviewBox");
  const previewFileName = document.getElementById("previewFileName");
  const previewFileSize = document.getElementById("previewFileSize");
  const previewCanvas = document.getElementById("previewCanvas");
  const changeFileBtn = document.getElementById("changeFileBtn");
  const clearUploadBtn = document.getElementById("clearUploadBtn");
  const analyzeReceiptBtn = document.getElementById("analyzeReceiptBtn");
  const analyzeFeedback = document.getElementById("analyzeFeedback");
  const extractionBadge = document.getElementById("extractionBadge");

  const receiptForm = document.getElementById("receiptForm");
  const fieldStoreName = document.getElementById("fieldStoreName");
  const fieldPurchaseDate = document.getElementById("fieldPurchaseDate");
  const fieldTotalAmount = document.getElementById("fieldTotalAmount");
  const fieldCurrency = document.getElementById("fieldCurrency");
  const fieldPaymentMethod = document.getElementById("fieldPaymentMethod");
  const fieldWarrantySummary = document.getElementById("fieldWarrantySummary");
  const fieldNotes = document.getElementById("fieldNotes");
  const itemsEditorList = document.getElementById("itemsEditorList");
  const addItemRowBtn = document.getElementById("addItemRowBtn");
  const resetFormBtn = document.getElementById("resetFormBtn");
  const saveReceiptBtn = document.getElementById("saveReceiptBtn");

  // Warranty Tracker elements
  const warrantyStatusPills = document.querySelectorAll(".pill[data-warranty-status]");
  const warrantySearchInput = document.getElementById("warrantySearchInput");
  const addManualWarrantyBtn = document.getElementById("addManualWarrantyBtn");
  const warrantiesTableWrap = document.getElementById("warrantiesTableWrap");

  // History elements
  const historySearchInput = document.getElementById("historySearchInput");
  const historyPaymentFilter = document.getElementById("historyPaymentFilter");
  const historyDateFrom = document.getElementById("historyDateFrom");
  const historyDateTo = document.getElementById("historyDateTo");
  const historyWarrantyOnly = document.getElementById("historyWarrantyOnly");
  const resetHistoryFiltersBtn = document.getElementById("resetHistoryFiltersBtn");
  const historyGrid = document.getElementById("historyGrid");

  // Modals
  const receiptDetailModal = document.getElementById("receiptDetailModal");
  const detailModalTitle = document.getElementById("detailModalTitle");
  const detailModalSub = document.getElementById("detailModalSub");
  const detailModalBody = document.getElementById("detailModalBody");
  const detailDeleteBtn = document.getElementById("detailDeleteBtn");
  const closeDetailModalBtn = document.getElementById("closeDetailModalBtn");

  const warrantyModal = document.getElementById("warrantyModal");
  const warrantyModalTitle = document.getElementById("warrantyModalTitle");
  const warrantyModalForm = document.getElementById("warrantyModalForm");
  const closeWarrantyModalBtn = document.getElementById("closeWarrantyModalBtn");
  const cancelWarrantyModalBtn = document.getElementById("cancelWarrantyModalBtn");
  const wmItemId = document.getElementById("wmItemId");
  const wmProductName = document.getElementById("wmProductName");
  const wmReceiptSelectGroup = document.getElementById("wmReceiptSelectGroup");
  const wmReceiptId = document.getElementById("wmReceiptId");
  const wmPurchaseDate = document.getElementById("wmPurchaseDate");
  const wmDurationText = document.getElementById("wmDurationText");
  const wmDurationMonths = document.getElementById("wmDurationMonths");
  const wmDurationDays = document.getElementById("wmDurationDays");
  const wmExpiryDate = document.getElementById("wmExpiryDate");
  const wmNotes = document.getElementById("wmNotes");

  const confirmModal = document.getElementById("confirmModal");
  const confirmModalTitle = document.getElementById("confirmModalTitle");
  const confirmModalMessage = document.getElementById("confirmModalMessage");
  const confirmCancelBtn = document.getElementById("confirmCancelBtn");
  const confirmProceedBtn = document.getElementById("confirmProceedBtn");

  const VIEW_META = {
    dashboard: {
      title: "Dashboard",
      subtitle: "Overview of your saved receipts, spending, and active warranties",
    },
    upload: {
      title: "Upload Receipt",
      subtitle: "Upload an image or PDF receipt, extract details with Gemini AI, review, and save",
    },
    warranties: {
      title: "Warranty Tracker",
      subtitle: "Track warranty durations, verified expiry dates, and upcoming expirations",
    },
    history: {
      title: "Receipt History",
      subtitle: "Search, inspect, edit, or delete your saved receipts",
    },
  };

  // =========================================================================
  // Utilities
  // =========================================================================

  function escapeHtml(value) {
    if (value === null || value === undefined) return "";
    return String(value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatMoney(amount, currency) {
    if (amount === null || amount === undefined || amount === "") return "—";
    const num = Number(amount);
    if (Number.isNaN(num)) return "—";
    const code = (currency || "USD").toUpperCase();
    try {
      return new Intl.NumberFormat(undefined, {
        style: "currency",
        currency: code.length === 3 ? code : "USD",
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      }).format(num);
    } catch {
      return `${code} ${num.toFixed(2)}`;
    }
  }

  function formatBytes(bytes) {
    if (!bytes) return "0 B";
    const units = ["B", "KB", "MB", "GB"];
    let idx = 0;
    let val = bytes;
    while (val >= 1024 && idx < units.length - 1) {
      val /= 1024;
      idx++;
    }
    return `${val.toFixed(idx === 0 ? 0 : 1)} ${units[idx]}`;
  }

  function nullIfEmpty(val) {
    if (val === null || val === undefined) return null;
    const s = String(val).trim();
    return s === "" ? null : s;
  }

  function numOrNull(val) {
    if (val === null || val === undefined || val === "") return null;
    const n = Number(val);
    return Number.isFinite(n) ? n : null;
  }

  function intOrNull(val) {
    if (val === null || val === undefined || val === "") return null;
    const n = parseInt(val, 10);
    return Number.isFinite(n) ? n : null;
  }

  function computeReliableExpiryClient(startDateStr, monthsVal, daysVal) {
    if (!startDateStr || !/^\d{4}-\d{2}-\d{2}$/.test(startDateStr)) return "";
    const months = intOrNull(monthsVal) || 0;
    const days = intOrNull(daysVal) || 0;
    if (months <= 0 && days <= 0) return "";

    const [y, m, d] = startDateStr.split("-").map(Number);
    const dt = new Date(Date.UTC(y, m - 1, d));
    if (months > 0) {
      const targetMonth = dt.getUTCMonth() + months;
      const origDay = dt.getUTCDate();
      dt.setUTCDate(1);
      dt.setUTCMonth(targetMonth);
      const daysInTargetMonth = new Date(Date.UTC(dt.getUTCFullYear(), dt.getUTCMonth() + 1, 0)).getUTCDate();
      dt.setUTCDate(Math.min(origDay, daysInTargetMonth));
    }
    if (days > 0) {
      dt.setUTCDate(dt.getUTCDate() + days);
    }
    return dt.toISOString().slice(0, 10);
  }

  function debounce(fn, delayMs = 250) {
    let timer;
    return (...args) => {
      clearTimeout(timer);
      timer = setTimeout(() => fn(...args), delayMs);
    };
  }

  function showToast(message, type = "info") {
    const toast = document.createElement("div");
    toast.className = `toast ${type === "success" ? "toast-success" : type === "error" ? "toast-error" : ""}`;
    toast.innerHTML = `<span>${escapeHtml(message)}</span>`;
    toastContainer.appendChild(toast);
    setTimeout(() => {
      toast.style.opacity = "0";
      toast.style.transform = "translateY(6px)";
      toast.style.transition = "all 0.2s ease";
      setTimeout(() => toast.remove(), 220);
    }, 3600);
  }

  async function apiFetch(url, options = {}) {
    const resp = await fetch(url, options);
    let data = {};
    try {
      data = await resp.json();
    } catch {
      data = {};
    }
    if (!resp.ok) {
      const err = new Error(data.error || `Request failed (${resp.status})`);
      err.status = resp.status;
      err.code = data.code;
      throw err;
    }
    return data;
  }

  function warrantyStatusBadge(item) {
    const status = item.warranty_status || "none";
    const days = item.days_remaining;
    if (status === "expiring_soon") {
      const label = days === 0 ? "Expires today" : `Expires in ${days}d`;
      return `<span class="badge badge-expiring">${escapeHtml(label)}</span>`;
    }
    if (status === "active") {
      return `<span class="badge badge-active">Active (${days}d left)</span>`;
    }
    if (status === "expired") {
      return `<span class="badge badge-expired">Expired (${Math.abs(days)}d ago)</span>`;
    }
    if (status === "undetermined") {
      return `<span class="badge badge-undetermined">Undetermined Expiry</span>`;
    }
    return `<span class="badge badge-neutral">No Warranty</span>`;
  }

  // =========================================================================
  // Navigation & Health
  // =========================================================================

  function closeMobileSidebar() {
    sidebar.classList.remove("open");
    sidebarOverlay.classList.remove("visible");
  }

  function switchView(viewName) {
    if (!VIEW_META[viewName]) return;
    state.currentView = viewName;

    navItems.forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.view === viewName);
    });
    views.forEach((sec) => {
      sec.classList.toggle("active", sec.id === `view-${viewName}`);
    });

    pageTitle.textContent = VIEW_META[viewName].title;
    pageSubtitle.textContent = VIEW_META[viewName].subtitle;
    closeMobileSidebar();

    if (viewName === "dashboard") loadDashboard();
    if (viewName === "warranties") loadWarranties();
    if (viewName === "history") loadHistory();
  }

  navItems.forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });

  document.querySelectorAll("[data-goto]").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.goto));
  });

  quickUploadBtn.addEventListener("click", () => switchView("upload"));

  openSidebarBtn.addEventListener("click", () => {
    sidebar.classList.add("open");
    sidebarOverlay.classList.add("visible");
  });
  closeSidebarBtn.addEventListener("click", closeMobileSidebar);
  sidebarOverlay.addEventListener("click", closeMobileSidebar);

  async function checkHealth() {
    try {
      const data = await apiFetch("/api/health");
      if (data.max_file_bytes) {
        state.maxFileBytes = Number(data.max_file_bytes);
        const uploadSub = document.querySelector(".upload-panel .card-subtitle");
        if (uploadSub) {
          const mb = Math.round(state.maxFileBytes / (1024 * 1024));
          uploadSub.textContent = `Supports JPG, JPEG, PNG, and PDF (max ${mb} MB)`;
        }
      }
      if (data.gemini_configured) {
        aiStatusDot.className = "status-dot ready";
        aiStatusText.textContent = "Gemini AI Ready";
        aiModelText.textContent = `Model: ${data.gemini_model}`;
        apiKeyBanner.classList.add("hidden");
      } else {
        aiStatusDot.className = "status-dot warn";
        aiStatusText.textContent = "API Key Needed";
        aiModelText.textContent = "Add GEMINI_API_KEY in .env";
        apiKeyBanner.classList.remove("hidden");
      }
    } catch {
      aiStatusDot.className = "status-dot warn";
      aiStatusText.textContent = "Backend Offline";
      aiModelText.textContent = "Check Flask server";
    }
  }

  // =========================================================================
  // Dashboard
  // =========================================================================

  async function loadDashboard() {
    try {
      const data = await apiFetch("/api/dashboard");
      document.getElementById("statTotalReceipts").textContent = data.total_receipts ?? 0;
      document.getElementById("statTotalSpending").textContent = formatMoney(data.total_spending ?? 0, "USD");
      document.getElementById("statActiveWarranties").textContent = data.active_warranties ?? 0;
      document.getElementById("statUpcomingExpirations").textContent = data.upcoming_expirations_count ?? 0;

      const undet = data.undetermined_warranties || 0;
      document.getElementById("statUndeterminedHint").textContent =
        undet > 0 ? `+ ${undet} with undetermined expiry` : "Verified active coverage";

      const expSoon = data.expiring_soon_count || 0;
      document.getElementById("statExpiringSoonHint").textContent =
        expSoon > 0 ? `${expSoon} urgent (within 30 days)` : "Next 90 days";

      if (expSoon > 0) {
        navExpiringBadge.textContent = expSoon;
        navExpiringBadge.classList.remove("hidden");
      } else {
        navExpiringBadge.classList.add("hidden");
      }

      // Upcoming expirations list
      const upcomingWrap = document.getElementById("dashUpcomingList");
      const upcoming = data.upcoming_expirations || [];
      if (!upcoming.length) {
        upcomingWrap.innerHTML = `
          <div class="empty-state">
            <h3>No upcoming warranty expirations</h3>
            <p>Warranties expiring within the next 90 days will appear here.</p>
          </div>`;
      } else {
        upcomingWrap.innerHTML = upcoming
          .map((item) => {
            const urgentClass = item.warranty_status === "expiring_soon" ? "urgent" : "";
            return `
              <div class="list-row ${urgentClass}">
                <div class="list-row-main">
                  <div class="list-row-title">${escapeHtml(item.product_name)}</div>
                  <div class="list-row-sub">
                    ${escapeHtml(item.store_name || "Manual Entry")}
                    ${item.warranty_duration_text ? " &middot; " + escapeHtml(item.warranty_duration_text) : ""}
                  </div>
                </div>
                <div class="list-row-right">
                  ${warrantyStatusBadge(item)}
                  <div class="list-row-sub" style="margin-top:4px;">Exp: ${escapeHtml(item.warranty_expiry_date)}</div>
                </div>
              </div>`;
          })
          .join("");
      }

      // Recent receipts list
      const recentWrap = document.getElementById("dashRecentReceipts");
      const recent = data.recent_receipts || [];
      if (!recent.length) {
        recentWrap.innerHTML = `
          <div class="empty-state">
            <h3>No receipts saved yet</h3>
            <p>Upload your first receipt to analyze and store it in your vault.</p>
            <button class="btn btn-primary btn-sm" id="emptyUploadCta" type="button">Upload Receipt</button>
          </div>`;
        const cta = document.getElementById("emptyUploadCta");
        if (cta) cta.addEventListener("click", () => switchView("upload"));
      } else {
        recentWrap.innerHTML = recent
          .map(
            (r) => `
            <div class="list-row" style="cursor:pointer;" data-open-receipt="${r.id}">
              <div class="list-row-main">
                <div class="list-row-title">${escapeHtml(r.store_name || r.original_file_name || "Untitled Receipt")}</div>
                <div class="list-row-sub">
                  ${escapeHtml(r.purchase_date || "Date unknown")} &middot; ${r.item_count || 0} item(s)
                  ${r.payment_method ? " &middot; " + escapeHtml(r.payment_method) : ""}
                </div>
              </div>
              <div class="list-row-right">
                <strong>${formatMoney(r.total_amount, r.currency)}</strong>
              </div>
            </div>`
          )
          .join("");
        recentWrap.querySelectorAll("[data-open-receipt]").forEach((row) => {
          row.addEventListener("click", () => openReceiptDetail(Number(row.dataset.openReceipt)));
        });
      }

      // Payment breakdown bars
      const payWrap = document.getElementById("dashPaymentBreakdown");
      const breakdown = data.payment_breakdown || [];
      if (!breakdown.length) {
        payWrap.innerHTML = `<p class="muted-small">Save receipts to see spending by payment method.</p>`;
      } else {
        const maxAmt = Math.max(...breakdown.map((b) => b.amount), 1);
        payWrap.innerHTML = breakdown
          .map((b) => {
            const pct = Math.max(4, Math.round((b.amount / maxAmt) * 100));
            return `
              <div class="payment-bar-item">
                <span style="font-weight:600; font-size:13px;">${escapeHtml(b.method)}</span>
                <div class="payment-bar-track">
                  <div class="payment-bar-fill" style="width:${pct}%"></div>
                </div>
                <span style="text-align:right; font-weight:600;">${formatMoney(b.amount, "USD")}</span>
              </div>`;
          })
          .join("");
      }
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  // =========================================================================
  // Upload & Gemini Analysis + Editable Review Form
  // =========================================================================

  function setSelectedFile(file) {
    if (!file) return;
    const allowedExt = [".jpg", ".jpeg", ".png", ".pdf"];
    const lowerName = file.name.toLowerCase();
    const hasValidExt = allowedExt.some((ext) => lowerName.endsWith(ext));
    if (!hasValidExt) {
      showToast("Please select a JPG, JPEG, PNG, or PDF file.", "error");
      return;
    }
    if (file.size > state.maxFileBytes) {
      const mb = Math.round(state.maxFileBytes / (1024 * 1024));
      showToast(`File exceeds ${mb} MB limit.`, "error");
      return;
    }

    if (state.selectedFileUrl) {
      URL.revokeObjectURL(state.selectedFileUrl);
    }

    state.selectedFile = file;
    state.selectedFileUrl = URL.createObjectURL(file);

    previewFileName.textContent = file.name;
    previewFileSize.textContent = formatBytes(file.size);

    const isPdf = file.type === "application/pdf" || lowerName.endsWith(".pdf");
    if (isPdf) {
      previewCanvas.innerHTML = `
        <div style="width:100%; display:flex; flex-direction:column; gap:8px;">
          <embed src="${state.selectedFileUrl}" type="application/pdf" />
          <a href="${state.selectedFileUrl}" target="_blank" rel="noopener" class="btn btn-ghost btn-sm" style="align-self:center;">Open PDF in New Tab</a>
        </div>`;
    } else {
      previewCanvas.innerHTML = `<img src="${state.selectedFileUrl}" alt="Uploaded receipt preview" />`;
    }

    dropZone.classList.add("hidden");
    filePreviewBox.classList.remove("hidden");
    clearUploadBtn.classList.remove("hidden");
    analyzeFeedback.classList.add("hidden");
    extractionBadge.className = "badge badge-blue";
    extractionBadge.textContent = "Ready to analyze or enter manually";
  }

  function clearUploadAndForm() {
    if (state.selectedFileUrl) {
      URL.revokeObjectURL(state.selectedFileUrl);
    }
    state.selectedFile = null;
    state.selectedFileUrl = null;
    receiptFileInput.value = "";
    previewCanvas.innerHTML = "";
    filePreviewBox.classList.add("hidden");
    dropZone.classList.remove("hidden");
    clearUploadBtn.classList.add("hidden");
    analyzeFeedback.classList.add("hidden");

    receiptForm.reset();
    itemsEditorList.innerHTML = "";
    addItemEditorRow();
    extractionBadge.className = "badge badge-neutral";
    extractionBadge.textContent = "Waiting for upload";
  }

  dropZone.addEventListener("click", () => receiptFileInput.click());
  dropZone.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      receiptFileInput.click();
    }
  });
  changeFileBtn.addEventListener("click", () => receiptFileInput.click());
  clearUploadBtn.addEventListener("click", clearUploadAndForm);
  resetFormBtn.addEventListener("click", clearUploadAndForm);

  receiptFileInput.addEventListener("change", (e) => {
    if (e.target.files && e.target.files[0]) {
      setSelectedFile(e.target.files[0]);
    }
  });

  dropZone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropZone.classList.add("dragover");
  });
  dropZone.addEventListener("dragleave", () => {
    dropZone.classList.remove("dragover");
  });
  dropZone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropZone.classList.remove("dragover");
    if (e.dataTransfer.files && e.dataTransfer.files[0]) {
      setSelectedFile(e.dataTransfer.files[0]);
    }
  });

  function createItemRowElement(item = {}, index = 1) {
    const card = document.createElement("div");
    card.className = "item-editor-card";
    card.innerHTML = `
      <div class="item-editor-top">
        <span class="item-index-badge">Product #${index}</span>
        <button type="button" class="btn btn-ghost btn-sm remove-item-btn">Remove</button>
      </div>
      <div class="item-fields-grid">
        <div>
          <label>Product Name *</label>
          <input type="text" class="item-product-name" value="${escapeHtml(item.product_name ?? "")}" placeholder="Item description" />
        </div>
        <div>
          <label>Qty</label>
          <input type="number" step="0.01" min="0" class="item-quantity" value="${item.quantity ?? ""}" placeholder="1" />
        </div>
        <div>
          <label>Unit Price</label>
          <input type="number" step="0.01" min="0" class="item-unit-price" value="${item.unit_price ?? ""}" placeholder="0.00" />
        </div>
        <div>
          <label>Line Total</label>
          <input type="number" step="0.01" min="0" class="item-total-price" value="${item.total_price ?? ""}" placeholder="0.00" />
        </div>
      </div>
      <div class="item-warranty-grid">
        <div>
          <label>Warranty Label</label>
          <input type="text" class="item-warranty-text" value="${escapeHtml(item.warranty_duration_text ?? "")}" placeholder="e.g., 1 Year, 90 Days" />
        </div>
        <div>
          <label>Months</label>
          <input type="number" min="0" step="1" class="item-warranty-months" value="${item.warranty_duration_months ?? ""}" placeholder="12" />
        </div>
        <div>
          <label>Days</label>
          <input type="number" min="0" step="1" class="item-warranty-days" value="${item.warranty_duration_days ?? ""}" placeholder="0" />
        </div>
        <div>
          <label>Expiry Date</label>
          <input type="date" class="item-warranty-expiry" value="${escapeHtml(item.warranty_expiry_date ?? "")}" />
        </div>
        <div>
          <label>Warranty Notes</label>
          <input type="text" class="item-warranty-notes" value="${escapeHtml(item.warranty_notes ?? "")}" placeholder="Terms / serial..." />
        </div>
      </div>
    `;

    const monthsInput = card.querySelector(".item-warranty-months");
    const daysInput = card.querySelector(".item-warranty-days");
    const expiryInput = card.querySelector(".item-warranty-expiry");

    const syncExpiry = () => {
      const computed = computeReliableExpiryClient(
        fieldPurchaseDate.value,
        monthsInput.value,
        daysInput.value
      );
      if (computed) {
        expiryInput.value = computed;
      } else if (!monthsInput.value && !daysInput.value) {
        // Keep user-entered explicit expiry if duration fields are empty
      } else {
        expiryInput.value = "";
      }
    };

    monthsInput.addEventListener("input", syncExpiry);
    daysInput.addEventListener("input", syncExpiry);

    card.querySelector(".remove-item-btn").addEventListener("click", () => {
      card.remove();
      renumberItemRows();
    });

    return card;
  }

  function renumberItemRows() {
    const cards = itemsEditorList.querySelectorAll(".item-editor-card");
    cards.forEach((card, i) => {
      const badge = card.querySelector(".item-index-badge");
      if (badge) badge.textContent = `Product #${i + 1}`;
    });
  }

  function addItemEditorRow(item = {}) {
    const count = itemsEditorList.querySelectorAll(".item-editor-card").length + 1;
    const card = createItemRowElement(item, count);
    itemsEditorList.appendChild(card);
  }

  addItemRowBtn.addEventListener("click", () => addItemEditorRow());

  fieldPurchaseDate.addEventListener("change", () => {
    itemsEditorList.querySelectorAll(".item-editor-card").forEach((card) => {
      const months = card.querySelector(".item-warranty-months").value;
      const days = card.querySelector(".item-warranty-days").value;
      const expiryInput = card.querySelector(".item-warranty-expiry");
      if (months || days) {
        expiryInput.value = computeReliableExpiryClient(fieldPurchaseDate.value, months, days);
      }
    });
  });

  // Analyze Receipt with Gemini AI
  analyzeReceiptBtn.addEventListener("click", async () => {
    if (!state.selectedFile) {
      showToast("Please upload a receipt file first.", "error");
      return;
    }

    const originalHtml = analyzeReceiptBtn.innerHTML;
    analyzeReceiptBtn.disabled = true;
    analyzeReceiptBtn.innerHTML = `<span class="spinner"></span><span>Analyzing with Gemini AI...</span>`;
    analyzeFeedback.classList.add("hidden");

    try {
      const formData = new FormData();
      formData.append("receipt", state.selectedFile);

      const res = await apiFetch("/api/analyze", {
        method: "POST",
        body: formData,
      });

      const ext = res.extraction || {};
      fieldStoreName.value = ext.store_name ?? "";
      fieldPurchaseDate.value = ext.purchase_date ?? "";
      fieldTotalAmount.value = ext.total_amount !== null && ext.total_amount !== undefined ? ext.total_amount : "";
      fieldCurrency.value = ext.currency ?? "";
      fieldPaymentMethod.value = ext.payment_method ?? "";
      fieldWarrantySummary.value = ext.warranty_summary ?? "";

      itemsEditorList.innerHTML = "";
      if (Array.isArray(ext.items) && ext.items.length > 0) {
        ext.items.forEach((item) => addItemEditorRow(item));
      } else {
        addItemEditorRow();
      }

      extractionBadge.className = "badge badge-purple";
      extractionBadge.textContent = `AI Extracted (${res.model}) — Unsaved`;

      analyzeFeedback.className = "analyze-feedback alert-success";
      analyzeFeedback.textContent = "Extraction complete! Please verify or edit any field before clicking Confirm & Save to Vault.";
      analyzeFeedback.classList.remove("hidden");
      showToast("Receipt analyzed. Review fields and save when ready.", "success");
    } catch (err) {
      analyzeFeedback.className = "analyze-feedback alert-error";
      analyzeFeedback.textContent = err.message;
      analyzeFeedback.classList.remove("hidden");
      showToast(err.message, "error");
    } finally {
      analyzeReceiptBtn.disabled = false;
      analyzeReceiptBtn.innerHTML = originalHtml;
    }
  });

  // Collect & Save Confirmed Receipt
  function collectFormItems() {
    const items = [];
    itemsEditorList.querySelectorAll(".item-editor-card").forEach((card) => {
      const productName = nullIfEmpty(card.querySelector(".item-product-name").value);
      if (!productName) return;
      items.push({
        product_name: productName,
        quantity: numOrNull(card.querySelector(".item-quantity").value),
        unit_price: numOrNull(card.querySelector(".item-unit-price").value),
        total_price: numOrNull(card.querySelector(".item-total-price").value),
        warranty_duration_text: nullIfEmpty(card.querySelector(".item-warranty-text").value),
        warranty_duration_months: intOrNull(card.querySelector(".item-warranty-months").value),
        warranty_duration_days: intOrNull(card.querySelector(".item-warranty-days").value),
        warranty_expiry_date: nullIfEmpty(card.querySelector(".item-warranty-expiry").value),
        warranty_notes: nullIfEmpty(card.querySelector(".item-warranty-notes").value),
      });
    });
    return items;
  }

  receiptForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!state.selectedFile) {
      showToast("Please upload a receipt file (JPG, PNG, or PDF) before saving.", "error");
      return;
    }

    const payload = {
      store_name: nullIfEmpty(fieldStoreName.value),
      purchase_date: nullIfEmpty(fieldPurchaseDate.value),
      total_amount: numOrNull(fieldTotalAmount.value),
      currency: nullIfEmpty(fieldCurrency.value),
      payment_method: nullIfEmpty(fieldPaymentMethod.value),
      warranty_summary: nullIfEmpty(fieldWarrantySummary.value),
      notes: nullIfEmpty(fieldNotes.value),
      items: collectFormItems(),
    };

    if (!payload.store_name && payload.items.length === 0 && payload.total_amount === null) {
      showToast("Please enter at least a store name, product item, or total amount.", "error");
      return;
    }

    const originalHtml = saveReceiptBtn.innerHTML;
    saveReceiptBtn.disabled = true;
    saveReceiptBtn.innerHTML = `<span class="spinner"></span><span>Saving...</span>`;

    try {
      const formData = new FormData();
      formData.append("receipt", state.selectedFile);
      formData.append("payload", JSON.stringify(payload));

      await apiFetch("/api/receipts", {
        method: "POST",
        body: formData,
      });

      showToast("Receipt & warranty info saved to SQLite vault!", "success");
      clearUploadAndForm();
      switchView("history");
      loadDashboard();
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      saveReceiptBtn.disabled = false;
      saveReceiptBtn.innerHTML = originalHtml;
    }
  });

  // =========================================================================
  // Warranty Tracker
  // =========================================================================

  async function loadWarranties() {
    const params = new URLSearchParams();
    if (state.warrantyStatusFilter) params.set("status", state.warrantyStatusFilter);
    if (state.warrantySearch.trim()) params.set("q", state.warrantySearch.trim());

    try {
      const data = await apiFetch(`/api/warranties?${params.toString()}`);
      renderWarrantiesTable(data.warranties || []);
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  function renderWarrantiesTable(warranties) {
    if (!warranties.length) {
      warrantiesTableWrap.innerHTML = `
        <div class="empty-state">
          <h3>No tracked warranties match this filter</h3>
          <p>Warranties extracted from receipts or added manually will appear here.</p>
          <button class="btn btn-primary btn-sm" id="emptyAddWarrantyBtn" type="button">Add Warranty Manually</button>
        </div>`;
      const btn = document.getElementById("emptyAddWarrantyBtn");
      if (btn) btn.addEventListener("click", () => openWarrantyModal());
      return;
    }

    const rowsHtml = warranties
      .map((w) => {
        const isExpiring = w.warranty_status === "expiring_soon";
        const durationLabel =
          w.warranty_duration_text ||
          (w.warranty_duration_months ? `${w.warranty_duration_months} mo` : "") ||
          (w.warranty_duration_days ? `${w.warranty_duration_days} days` : "") ||
          "—";
        const expiryDisplay = w.warranty_expiry_date
          ? `<strong>${escapeHtml(w.warranty_expiry_date)}</strong>`
          : `<span class="muted-small">Not determinable</span>`;

        return `
          <tr class="${isExpiring ? "row-expiring" : ""}">
            <td>
              <div style="font-weight:600;">${escapeHtml(w.product_name)}</div>
              <div class="muted-small">
                ${escapeHtml(w.store_name || (w.receipt_id ? `Receipt #${w.receipt_id}` : "Manual Entry"))}
                ${w.warranty_notes ? " &middot; " + escapeHtml(w.warranty_notes) : ""}
              </div>
            </td>
            <td>${escapeHtml(w.purchase_date || "—")}</td>
            <td>${escapeHtml(durationLabel)}</td>
            <td>${expiryDisplay}</td>
            <td>${warrantyStatusBadge(w)}</td>
            <td style="text-align:right; white-space:nowrap;">
              <button class="btn btn-ghost btn-sm" data-edit-warranty="${w.id}" type="button">Edit</button>
              <button class="btn btn-ghost btn-sm" style="color:var(--red-600);" data-del-warranty="${w.id}" type="button">Delete</button>
            </td>
          </tr>`;
      })
      .join("");

    warrantiesTableWrap.innerHTML = `
      <table class="data-table">
        <thead>
          <tr>
            <th>Product &amp; Store</th>
            <th>Purchase Date</th>
            <th>Warranty Duration</th>
            <th>Expiry Date</th>
            <th>Status</th>
            <th style="text-align:right;">Actions</th>
          </tr>
        </thead>
        <tbody>${rowsHtml}</tbody>
      </table>`;

    warrantiesTableWrap.querySelectorAll("[data-edit-warranty]").forEach((btn) => {
      const id = Number(btn.dataset.editWarranty);
      const found = warranties.find((w) => w.id === id);
      btn.addEventListener("click", () => openWarrantyModal(found));
    });

    warrantiesTableWrap.querySelectorAll("[data-del-warranty]").forEach((btn) => {
      const id = Number(btn.dataset.delWarranty);
      const found = warranties.find((w) => w.id === id);
      btn.addEventListener("click", () => {
        openConfirmModal(
          "Remove Warranty",
          `Remove warranty tracking for "${found ? found.product_name : "this item"}"?`,
          async () => {
            await apiFetch(`/api/warranties/${id}`, { method: "DELETE" });
            showToast("Warranty removed.", "success");
            loadWarranties();
            loadDashboard();
          }
        );
      });
    });
  }

  warrantyStatusPills.forEach((pill) => {
    pill.addEventListener("click", () => {
      warrantyStatusPills.forEach((p) => p.classList.remove("active"));
      pill.classList.add("active");
      state.warrantyStatusFilter = pill.dataset.warrantyStatus;
      loadWarranties();
    });
  });

  warrantySearchInput.addEventListener(
    "input",
    debounce((e) => {
      state.warrantySearch = e.target.value;
      loadWarranties();
    }, 250)
  );

  // Warranty Add/Edit Modal
  async function populateReceiptSelect(selectedId = "") {
    try {
      const data = await apiFetch("/api/receipts");
      const receipts = data.receipts || [];
      wmReceiptId.innerHTML = `<option value="">Standalone (No linked receipt)</option>`;
      receipts.forEach((r) => {
        const opt = document.createElement("option");
        opt.value = String(r.id);
        opt.textContent = `#${r.id} — ${r.store_name || r.original_file_name} (${r.purchase_date || "No date"})`;
        if (String(r.id) === String(selectedId)) opt.selected = true;
        wmReceiptId.appendChild(opt);
      });
    } catch {
      // Keep default standalone option
    }
  }

  function syncWarrantyModalExpiry() {
    const computed = computeReliableExpiryClient(
      wmPurchaseDate.value,
      wmDurationMonths.value,
      wmDurationDays.value
    );
    if (computed) {
      wmExpiryDate.value = computed;
    }
  }

  wmPurchaseDate.addEventListener("change", syncWarrantyModalExpiry);
  wmDurationMonths.addEventListener("input", syncWarrantyModalExpiry);
  wmDurationDays.addEventListener("input", syncWarrantyModalExpiry);

  async function openWarrantyModal(existingItem = null) {
    warrantyModalForm.reset();
    if (existingItem) {
      warrantyModalTitle.textContent = "Edit Warranty Details";
      wmItemId.value = String(existingItem.id);
      wmProductName.value = existingItem.product_name || "";
      wmPurchaseDate.value = existingItem.purchase_date || "";
      wmDurationText.value = existingItem.warranty_duration_text || "";
      wmDurationMonths.value = existingItem.warranty_duration_months ?? "";
      wmDurationDays.value = existingItem.warranty_duration_days ?? "";
      wmExpiryDate.value = existingItem.warranty_expiry_date || "";
      wmNotes.value = existingItem.warranty_notes || "";
      wmReceiptSelectGroup.classList.add("hidden");
    } else {
      warrantyModalTitle.textContent = "Add Warranty Manually";
      wmItemId.value = "";
      wmReceiptSelectGroup.classList.remove("hidden");
      await populateReceiptSelect();
    }
    warrantyModal.classList.remove("hidden");
  }

  function closeWarrantyModal() {
    warrantyModal.classList.add("hidden");
  }

  addManualWarrantyBtn.addEventListener("click", () => openWarrantyModal());
  closeWarrantyModalBtn.addEventListener("click", closeWarrantyModal);
  cancelWarrantyModalBtn.addEventListener("click", closeWarrantyModal);
  warrantyModal.addEventListener("click", (e) => {
    if (e.target === warrantyModal) closeWarrantyModal();
  });

  warrantyModalForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const productName = nullIfEmpty(wmProductName.value);
    if (!productName) {
      showToast("Product name is required.", "error");
      return;
    }

    const payload = {
      product_name: productName,
      purchase_date: nullIfEmpty(wmPurchaseDate.value),
      warranty_duration_text: nullIfEmpty(wmDurationText.value),
      warranty_duration_months: intOrNull(wmDurationMonths.value),
      warranty_duration_days: intOrNull(wmDurationDays.value),
      warranty_expiry_date: nullIfEmpty(wmExpiryDate.value),
      warranty_notes: nullIfEmpty(wmNotes.value),
    };

    const itemId = wmItemId.value;
    try {
      if (itemId) {
        await apiFetch(`/api/warranties/${itemId}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        showToast("Warranty updated!", "success");
      } else {
        payload.receipt_id = intOrNull(wmReceiptId.value);
        await apiFetch("/api/warranties", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        showToast("Warranty added to tracker!", "success");
      }
      closeWarrantyModal();
      loadWarranties();
      loadDashboard();
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  // =========================================================================
  // Receipt History & Detail Modal
  // =========================================================================

  async function refreshPaymentMethodDropdown() {
    try {
      const data = await apiFetch("/api/receipts");
      const all = data.receipts || [];
      const current = historyPaymentFilter.value;
      const methods = [...new Set(all.map((r) => r.payment_method).filter(Boolean))].sort();
      historyPaymentFilter.innerHTML = `<option value="">All Payment Methods</option>`;
      methods.forEach((m) => {
        const opt = document.createElement("option");
        opt.value = m;
        opt.textContent = m;
        if (m === current) opt.selected = true;
        historyPaymentFilter.appendChild(opt);
      });
    } catch {
      // ignore
    }
  }

  async function loadHistory() {
    const params = new URLSearchParams();
    if (historySearchInput.value.trim()) params.set("q", historySearchInput.value.trim());
    if (historyPaymentFilter.value) params.set("payment_method", historyPaymentFilter.value);
    if (historyDateFrom.value) params.set("date_from", historyDateFrom.value);
    if (historyDateTo.value) params.set("date_to", historyDateTo.value);
    if (historyWarrantyOnly.checked) params.set("warranty_only", "true");

    try {
      await refreshPaymentMethodDropdown();
      const data = await apiFetch(`/api/receipts?${params.toString()}`);
      const receipts = data.receipts || [];
      state.allReceiptsCache = receipts;
      renderHistoryGrid(receipts);
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  function renderHistoryGrid(receipts) {
    if (!receipts.length) {
      historyGrid.innerHTML = `
        <div class="card empty-state" style="grid-column: 1 / -1;">
          <h3>No receipts found</h3>
          <p>Upload a receipt or adjust your search filters.</p>
          <button class="btn btn-primary btn-sm" id="emptyHistoryUploadBtn" type="button">Upload Receipt</button>
        </div>`;
      const btn = document.getElementById("emptyHistoryUploadBtn");
      if (btn) btn.addEventListener("click", () => switchView("upload"));
      return;
    }

    historyGrid.innerHTML = receipts
      .map((r) => {
        const itemsPreview =
          r.items && r.items.length
            ? r.items
                .slice(0, 3)
                .map((it) => `${escapeHtml(it.product_name)}${it.total_price !== null ? " (" + formatMoney(it.total_price, r.currency) + ")" : ""}`)
                .join(", ") + (r.items.length > 3 ? ` +${r.items.length - 3} more` : "")
            : "No line items recorded";

        return `
          <article class="receipt-card">
            <div class="receipt-card-top">
              <div>
                <h3 class="receipt-store">${escapeHtml(r.store_name || "Unknown Store")}</h3>
                <div class="receipt-date">${escapeHtml(r.purchase_date || "Date unavailable")}</div>
              </div>
              <div class="receipt-amount">${formatMoney(r.total_amount, r.currency)}</div>
            </div>

            <div class="receipt-meta-chips">
              <span class="badge badge-neutral">${escapeHtml((r.file_type || "file").toUpperCase())}</span>
              ${r.payment_method ? `<span class="badge badge-blue">${escapeHtml(r.payment_method)}</span>` : ""}
              ${r.warranty_count > 0 ? `<span class="badge badge-purple">${r.warranty_count} Warranty</span>` : ""}
            </div>

            <div class="receipt-items-preview">${itemsPreview}</div>

            <div class="receipt-card-actions">
              <button class="btn btn-secondary btn-sm" data-view-receipt="${r.id}" type="button">View Details</button>
              <button class="btn btn-ghost btn-sm" style="color:var(--red-600);" data-delete-receipt="${r.id}" type="button">Delete</button>
            </div>
          </article>`;
      })
      .join("");

    historyGrid.querySelectorAll("[data-view-receipt]").forEach((btn) => {
      btn.addEventListener("click", () => openReceiptDetail(Number(btn.dataset.viewReceipt)));
    });
    historyGrid.querySelectorAll("[data-delete-receipt]").forEach((btn) => {
      const id = Number(btn.dataset.deleteReceipt);
      const rec = receipts.find((r) => r.id === id);
      btn.addEventListener("click", () => confirmDeleteReceipt(id, rec?.store_name || rec?.original_file_name));
    });
  }

  const debouncedHistoryLoad = debounce(loadHistory, 250);
  historySearchInput.addEventListener("input", debouncedHistoryLoad);
  historyPaymentFilter.addEventListener("change", loadHistory);
  historyDateFrom.addEventListener("change", loadHistory);
  historyDateTo.addEventListener("change", loadHistory);
  historyWarrantyOnly.addEventListener("change", loadHistory);
  resetHistoryFiltersBtn.addEventListener("click", () => {
    historySearchInput.value = "";
    historyPaymentFilter.value = "";
    historyDateFrom.value = "";
    historyDateTo.value = "";
    historyWarrantyOnly.checked = false;
    loadHistory();
  });

  // Receipt Detail Modal
  async function openReceiptDetail(receiptId) {
    try {
      const data = await apiFetch(`/api/receipts/${receiptId}`);
      const r = data.receipt;
      state.currentDetailReceipt = r;

      detailModalTitle.textContent = r.store_name || "Receipt Details";
      detailModalSub.textContent = `Receipt #${r.id} • Uploaded ${r.original_file_name}`;

      const fileMarkup =
        r.file_type === "pdf"
          ? `<embed src="${escapeHtml(r.file_url)}" type="application/pdf" />`
          : `<img src="${escapeHtml(r.file_url)}" alt="Receipt image" />`;

      const itemsRows =
        r.items && r.items.length
          ? r.items
              .map(
                (it) => `
              <tr>
                <td>
                  <strong>${escapeHtml(it.product_name)}</strong>
                  ${it.warranty_duration_text ? `<div class="muted-small">Warranty: ${escapeHtml(it.warranty_duration_text)}</div>` : ""}
                  ${it.warranty_expiry_date ? `<div class="muted-small">Expires: ${escapeHtml(it.warranty_expiry_date)}</div>` : ""}
                </td>
                <td>${it.quantity ?? "—"}</td>
                <td>${formatMoney(it.unit_price, r.currency)}</td>
                <td>${formatMoney(it.total_price, r.currency)}</td>
              </tr>`
              )
              .join("")
          : `<tr><td colspan="4" class="muted-small">No line items recorded.</td></tr>`;

      detailModalBody.innerHTML = `
        <div class="detail-file-frame">
          ${fileMarkup}
          <a href="${escapeHtml(r.file_url)}" target="_blank" rel="noopener" class="btn btn-ghost btn-sm">Open File in New Tab</a>
        </div>
        <div>
          <div class="detail-kv-grid">
            <div class="kv-box">
              <span class="kv-label">Store Name</span>
              <div class="kv-val">${escapeHtml(r.store_name || "Not specified")}</div>
            </div>
            <div class="kv-box">
              <span class="kv-label">Purchase Date</span>
              <div class="kv-val">${escapeHtml(r.purchase_date || "Not specified")}</div>
            </div>
            <div class="kv-box">
              <span class="kv-label">Total Amount</span>
              <div class="kv-val">${formatMoney(r.total_amount, r.currency)}</div>
            </div>
            <div class="kv-box">
              <span class="kv-label">Payment Method</span>
              <div class="kv-val">${escapeHtml(r.payment_method || "Not specified")}</div>
            </div>
          </div>

          ${
            r.warranty_summary
              ? `<div class="kv-box" style="margin-bottom:14px;">
                   <span class="kv-label">Receipt Warranty Terms</span>
                   <div class="kv-val">${escapeHtml(r.warranty_summary)}</div>
                 </div>`
              : ""
          }
          ${
            r.notes
              ? `<div class="kv-box" style="margin-bottom:14px;">
                   <span class="kv-label">Notes</span>
                   <div class="kv-val">${escapeHtml(r.notes)}</div>
                 </div>`
              : ""
          }

          <h3 style="margin:0 0 8px; font-size:14px;">Purchased Items</h3>
          <div class="table-responsive" style="border:1px solid var(--border-color); border-radius:10px;">
            <table class="data-table">
              <thead>
                <tr>
                  <th>Product</th>
                  <th>Qty</th>
                  <th>Unit Price</th>
                  <th>Total</th>
                </tr>
              </thead>
              <tbody>${itemsRows}</tbody>
            </table>
          </div>
        </div>`;

      receiptDetailModal.classList.remove("hidden");
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  function closeDetailModal() {
    receiptDetailModal.classList.add("hidden");
    state.currentDetailReceipt = null;
  }

  closeDetailModalBtn.addEventListener("click", closeDetailModal);
  receiptDetailModal.addEventListener("click", (e) => {
    if (e.target === receiptDetailModal) closeDetailModal();
  });

  detailDeleteBtn.addEventListener("click", () => {
    if (!state.currentDetailReceipt) return;
    const r = state.currentDetailReceipt;
    confirmDeleteReceipt(r.id, r.store_name || r.original_file_name, () => closeDetailModal());
  });

  // =========================================================================
  // Confirm Delete Modal
  // =========================================================================

  function openConfirmModal(title, message, onConfirm) {
    confirmModalTitle.textContent = title;
    confirmModalMessage.textContent = message;
    state.confirmCallback = onConfirm;
    confirmModal.classList.remove("hidden");
  }

  function closeConfirmModal() {
    confirmModal.classList.add("hidden");
    state.confirmCallback = null;
  }

  function confirmDeleteReceipt(id, label, afterDelete) {
    openConfirmModal(
      "Delete Receipt",
      `Permanently delete "${label || "Receipt #" + id}" and its local uploaded file? Linked warranty items will also be removed.`,
      async () => {
        await apiFetch(`/api/receipts/${id}`, { method: "DELETE" });
        showToast("Receipt deleted.", "success");
        if (afterDelete) afterDelete();
        loadHistory();
        loadDashboard();
      }
    );
  }

  confirmCancelBtn.addEventListener("click", closeConfirmModal);
  confirmModal.addEventListener("click", (e) => {
    if (e.target === confirmModal) closeConfirmModal();
  });
  confirmProceedBtn.addEventListener("click", async () => {
    if (!state.confirmCallback) return;
    const cb = state.confirmCallback;
    confirmProceedBtn.disabled = true;
    try {
      await cb();
      closeConfirmModal();
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      confirmProceedBtn.disabled = false;
    }
  });

  // =========================================================================
  // Initialize App
  // =========================================================================

  addItemEditorRow();
  checkHealth();
  loadDashboard();
})();
