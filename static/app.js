// --- HTML escaping helpers -------------------------------------------------
// Record fields routinely contain characters that are significant in HTML
// (e.g. part descriptions such as '1" SOLENOID VALVE'). Interpolating those
// straight into an attribute silently truncates the value, which then gets
// written back to the spreadsheet on save. Always escape before interpolating.
function escapeHtml(value) {
    if (value === null || value === undefined) return '';
    return String(value)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}
const escapeAttr = escapeHtml;

// Intercept all fetch requests to handle 401 Unauthorized
const originalFetch = window.fetch;
window.fetch = function(...args) {
    return originalFetch.apply(this, args).then(response => {
        if (response.status === 401 && 
            typeof args[0] === 'string' &&
            !args[0].includes('/api/auth-status') && 
            !args[0].includes('/api/login')) {
            // Show login screen
            const loginOverlay = document.getElementById('login-overlay');
            const profileBadge = document.getElementById('user-profile-badge');
            const btnLogout = document.getElementById('btn-logout');
            if (loginOverlay) loginOverlay.classList.remove('hidden');
            if (profileBadge) profileBadge.classList.add('hidden');
            if (btnLogout) btnLogout.classList.add('hidden');
        }
        return response;
    });
};

// State Variables
let records = [];
let filteredRecords = [];
let currentPage = 1;
const rowsPerPage = 10;
let selectedRecord = null;
let currentUserRole = 'employee';
let currentUsername = '';

// ==========================================
// COMPLETED RECORD EDIT RESTRICTION LOGIC
// ==========================================

function isShippingRecordCompleted(rec) {
    if (!rec) return false;
    return (rec.outbound_tracking || '').toString().trim() !== '';
}

function isShippingGroupCompleted(recordOrGroup) {
    if (!recordOrGroup) return false;
    if (Array.isArray(recordOrGroup)) {
        return recordOrGroup.some(r => isShippingRecordCompleted(r));
    }
    return isShippingRecordCompleted(recordOrGroup);
}

function isReceivingRecordCompleted(rec) {
    if (!rec) return false;
    return (rec.inbound_tracking || '').toString().trim() !== '';
}

function isReceivingGroupCompleted(recordOrGroup) {
    if (!recordOrGroup) return false;
    if (Array.isArray(recordOrGroup)) {
        return recordOrGroup.some(r => isReceivingRecordCompleted(r));
    }
    return isReceivingRecordCompleted(recordOrGroup);
}

function getShippingInvoiceStatus(rec, currentTrackingInput = '') {
    if (!rec) return { statusClass: 'to-be-invoiced', statusLabel: 'To Be Invoiced' };
    const rawStatus = (rec.invoice_status || '').trim();
    const invDate = (rec.invoice_date || '').trim();
    const invNum = (rec.invoice_number || rec.rms_invoice || '').trim();
    if (rawStatus.toLowerCase() === 'invoiced' || (invDate !== '' && invNum !== '')) {
        return { statusClass: 'invoiced', statusLabel: 'Invoiced' };
    }
    return { statusClass: 'to-be-invoiced', statusLabel: 'To Be Invoiced' };
}

function getReceivingInvoiceStatus(rec, currentTrackingInput = '') {
    if (!rec) return { statusClass: 'to-be-invoiced', statusLabel: 'To Be Invoiced' };
    const rawStatus = (rec.invoice_status || '').trim();
    const invDate = (rec.invoice_date || '').trim();
    const invNum = (rec.invoice_number || rec.rms_invoice || '').trim();
    if (rawStatus.toLowerCase() === 'invoiced' || (invDate !== '' && invNum !== '')) {
        return { statusClass: 'invoiced', statusLabel: 'Invoiced' };
    }
    return { statusClass: 'to-be-invoiced', statusLabel: 'To Be Invoiced' };
}

// ==========================================
// MULTI-BOX WEIGHT & DIMENSIONS HELPERS
// ==========================================

function parseCommaValues(str, count) {
    if (!str) str = '';
    const parts = str.toString().split(',').map(s => s.trim());
    const res = [];
    for (let i = 0; i < count; i++) {
        res.push(parts[i] !== undefined ? parts[i] : '');
    }
    return res;
}

function renderBoxInputsUI(mode, numBoxes, defaultWeights, defaultLVals, defaultWVals, defaultHVals) {
    numBoxes = parseInt(numBoxes) || 1;
    if (numBoxes < 1) numBoxes = 1;

    const singleFields = document.getElementById(mode === 'shipping' ? 'shipping-single-box-fields' : 'receiving-single-box-fields');
    const multiContainer = document.getElementById(mode === 'shipping' ? 'shipping-multi-box-container' : 'receiving-multi-box-container');
    const tbody = document.getElementById(mode === 'shipping' ? 'shipping-boxes-tbody' : 'receiving-boxes-tbody');

    const weightInput = document.getElementById(mode === 'shipping' ? 'weight' : 'rec-weight');
    const lInput = document.getElementById(mode === 'shipping' ? 'outbound_l' : 'rec-l');
    const wInput = document.getElementById(mode === 'shipping' ? 'outbound_w' : 'rec-w');
    const hInput = document.getElementById(mode === 'shipping' ? 'outbound_h' : 'rec-h');

    if (numBoxes === 1) {
        if (singleFields) singleFields.style.display = 'flex';
        if (multiContainer) multiContainer.classList.add('hidden');

        if (defaultWeights !== undefined && weightInput) weightInput.value = Array.isArray(defaultWeights) ? (defaultWeights[0] || '') : defaultWeights;
        if (defaultLVals !== undefined && lInput) lInput.value = Array.isArray(defaultLVals) ? (defaultLVals[0] || '') : defaultLVals;
        if (defaultWVals !== undefined && wInput) wInput.value = Array.isArray(defaultWVals) ? (defaultWVals[0] || '') : defaultWVals;
        if (defaultHVals !== undefined && hInput) hInput.value = Array.isArray(defaultHVals) ? (defaultHVals[0] || '') : defaultHVals;
    } else {
        if (singleFields) singleFields.style.display = 'none';
        if (multiContainer) multiContainer.classList.remove('hidden');

        const weights = Array.isArray(defaultWeights) ? defaultWeights : parseCommaValues(defaultWeights, numBoxes);
        const lVals = Array.isArray(defaultLVals) ? defaultLVals : parseCommaValues(defaultLVals, numBoxes);
        const wVals = Array.isArray(defaultWVals) ? defaultWVals : parseCommaValues(defaultWVals, numBoxes);
        const hVals = Array.isArray(defaultHVals) ? defaultHVals : parseCommaValues(defaultHVals, numBoxes);

        if (tbody) {
            tbody.innerHTML = '';
            for (let i = 0; i < numBoxes; i++) {
                const tr = document.createElement('tr');
                tr.style.borderBottom = '1px solid var(--input-border)';
                tr.innerHTML = `
                    <td style="padding: 6px 12px; text-align: center; font-weight: 600; color: var(--accent-primary);">#${i + 1}</td>
                    <td style="padding: 6px 12px;">
                        <input type="text" class="box-weight-input" style="width: 100%; margin: 0;" placeholder="e.g. 2 LBS" value="${escapeAttr(weights[i] || '')}">
                    </td>
                    <td style="padding: 6px 8px;">
                        <input type="text" class="box-l-input" style="width: 100%; margin: 0; text-align: center;" placeholder="L" value="${escapeAttr(lVals[i] || '')}">
                    </td>
                    <td style="padding: 6px 8px;">
                        <input type="text" class="box-w-input" style="width: 100%; margin: 0; text-align: center;" placeholder="W" value="${escapeAttr(wVals[i] || '')}">
                    </td>
                    <td style="padding: 6px 8px;">
                        <input type="text" class="box-h-input" style="width: 100%; margin: 0; text-align: center;" placeholder="H" value="${escapeAttr(hVals[i] || '')}">
                    </td>
                `;
                tbody.appendChild(tr);
            }
        }
    }
}

function getBoxInputsValues(mode) {
    const boxesEl = document.getElementById(mode === 'shipping' ? 'boxes' : 'rec-boxes');
    const numBoxes = parseInt(boxesEl ? boxesEl.value : 1) || 1;

    if (numBoxes <= 1) {
        const weightVal = (document.getElementById(mode === 'shipping' ? 'weight' : 'rec-weight')?.value || '').trim();
        const lVal = (document.getElementById(mode === 'shipping' ? 'outbound_l' : 'rec-l')?.value || '').trim();
        const wVal = (document.getElementById(mode === 'shipping' ? 'outbound_w' : 'rec-w')?.value || '').trim();
        const hVal = (document.getElementById(mode === 'shipping' ? 'outbound_h' : 'rec-h')?.value || '').trim();
        return {
            no_of_boxes: '1',
            weight: weightVal,
            l: lVal,
            w: wVal,
            h: hVal,
            boxes: [
                { box_num: 1, weight: weightVal, l: lVal, w: wVal, h: hVal }
            ]
        };
    } else {
        const tbody = document.getElementById(mode === 'shipping' ? 'shipping-boxes-tbody' : 'receiving-boxes-tbody');
        const weights = [];
        const lVals = [];
        const wVals = [];
        const hVals = [];
        const boxes = [];

        if (tbody) {
            const rows = tbody.querySelectorAll('tr');
            rows.forEach((row, idx) => {
                const w = row.querySelector('.box-weight-input')?.value.trim() || '';
                const l = row.querySelector('.box-l-input')?.value.trim() || '';
                const width = row.querySelector('.box-w-input')?.value.trim() || '';
                const h = row.querySelector('.box-h-input')?.value.trim() || '';
                weights.push(w);
                lVals.push(l);
                wVals.push(width);
                hVals.push(h);
                boxes.push({ box_num: idx + 1, weight: w, l: l, w: width, h: h });
            });
        }

        return {
            no_of_boxes: String(numBoxes),
            weight: weights.join(', '),
            l: lVals.join(', '),
            w: wVals.join(', '),
            h: hVals.join(', '),
            boxes: boxes
        };
    }
}

function setContainerControlsState(containerElement, disabled, exceptIds = []) {
    if (!containerElement) return;
    const controls = containerElement.querySelectorAll('input, select, textarea, button');
    controls.forEach(ctrl => {
        if (exceptIds.includes(ctrl.id)) return;
        ctrl.disabled = disabled;
    });
}

function updateShippingLockState() {
    const warningEl = document.getElementById('shipping-lock-warning');
    const saveBtn = document.getElementById('btn-save-shipping-changes');
    const formEl = document.getElementById('generator-form');
    if (!selectedRecord || !formEl) return;

    if ((currentUsername || '').toLowerCase() === 'accounting') {
        if (warningEl) warningEl.classList.add('hidden');
        if (saveBtn) {
            saveBtn.classList.remove('hidden');
            saveBtn.style.display = '';
            saveBtn.disabled = false;
        }
        const btnGenerate = document.getElementById('btn-generate');
        if (btnGenerate) btnGenerate.classList.add('hidden');

        // Disable form controls outside items-container for accounting user
        const controls = formEl.querySelectorAll('input, select, textarea, button');
        controls.forEach(ctrl => {
            if (ctrl.id === 'btn-save-shipping-changes') {
                ctrl.disabled = false;
                return;
            }
            if (ctrl.closest('#items-container')) return;
            ctrl.disabled = true;
        });
        renderTable();
        return;
    }

    const btnGenerate = document.getElementById('btn-generate');
    if (btnGenerate) btnGenerate.classList.remove('hidden');

    let groupRecords = [selectedRecord];
    const po = (selectedRecord.customer_po || '').trim();
    if (po) {
        groupRecords = records.filter(r => (r.customer_po || '').trim() === po);
    }

    const trackingInInput = inputOutboundTracking ? inputOutboundTracking.value.trim() : '';
    const hasTracking = isShippingGroupCompleted(groupRecords) || trackingInInput !== '';
    const isLocked = hasTracking && currentUserRole !== 'admin';

    if (warningEl) {
        if (isLocked) warningEl.classList.remove('hidden');
        else warningEl.classList.add('hidden');
    }

    if (saveBtn) {
        if (isLocked) {
            saveBtn.classList.add('hidden');
            saveBtn.style.display = 'none';
        } else {
            saveBtn.classList.remove('hidden');
            saveBtn.style.display = '';
        }
    }

    setContainerControlsState(formEl, isLocked, ['btn-save-shipping-changes']);
    renderTable();
}

function updateReceivingLockState() {
    const warningEl = document.getElementById('receiving-lock-warning');
    const saveBtn = document.getElementById('btn-save-receiving');
    const formEl = document.getElementById('receiving-form');
    if (!formEl || activeReceivingRecords.length === 0) return;

    if ((currentUsername || '').toLowerCase() === 'accounting') {
        if (warningEl) warningEl.classList.add('hidden');
        if (saveBtn) {
            saveBtn.classList.remove('hidden');
            saveBtn.style.display = '';
            saveBtn.disabled = false;
        }

        // Disable form controls outside receiving-items-container for accounting user
        const controls = formEl.querySelectorAll('input, select, textarea, button');
        controls.forEach(ctrl => {
            if (ctrl.id === 'btn-save-receiving') {
                ctrl.disabled = false;
                return;
            }
            if (ctrl.closest('#receiving-items-container')) return;
            ctrl.disabled = true;
        });
        renderReceivingTable();
        return;
    }

    const recTrackingEl = document.getElementById('rec-tracking');
    const trackingInInput = recTrackingEl ? recTrackingEl.value.trim() : '';
    const hasTracking = isReceivingGroupCompleted(activeReceivingRecords) || trackingInInput !== '';
    const isLocked = hasTracking && currentUserRole !== 'admin';

    if (warningEl) {
        if (isLocked) warningEl.classList.remove('hidden');
        else warningEl.classList.add('hidden');
    }

    if (saveBtn) {
        if (isLocked) {
            saveBtn.classList.add('hidden');
            saveBtn.style.display = 'none';
        } else {
            saveBtn.classList.remove('hidden');
            saveBtn.style.display = '';
        }
    }

    setContainerControlsState(formEl, isLocked, ['btn-save-receiving']);
    renderReceivingTable();
}

// Receiving State Variables
let receivingFilteredRecords = [];
let receivingCurrentPage = 1;
let selectedReceivingRowIds = new Set();
let activeReceivingRecords = [];
let receivingReports = {};
let uploadedPhotoName = "";

// Address Templates
const ADDRESSES = {
    GE: {
        sold_to: "GE Energy Parts\nEnergy Services - Energy Parts COE\n4955 Mason Road\nAtlanta, GA 30349",
        ship_to: "GE Energy Parts\nEnergy Services - Energy Parts COE\n4955 Mason Road\nAtlanta, GA 30349"
    },
    JORDS: {
        sold_to: "Jord Energy Pty Ltd\nP.O. Box 548, St. Leonards\nNSW 1590 Australia\nAttn: Diveshkarthick Elangovan",
        ship_to: "RMS INTERNATIONAL INC.\n10900 E. 183RD ST. STE# 175A\nCERRITOS, CA 90703\nATTN: MICHAEL / SCOTT\nTEL: 562 402 0881"
    },
    DEFAULT: {
        sold_to: "Customer Name\nAddress Line 1\nAddress Line 2",
        ship_to: "RMS INTERNATIONAL INC.\n10900 E. 183RD ST. STE# 175A\nCERRITOS, CA 90703\nATTN: MICHAEL / SCOTT\nTEL: 562 402 0881"
    }
};

// DOM Elements
const searchInput = document.getElementById('search-input');
const tableBody = document.getElementById('table-body');
const recordsCount = document.getElementById('records-count');
const pageIndicator = document.getElementById('page-indicator');
const prevPageBtn = document.getElementById('prev-page');
const nextPageBtn = document.getElementById('next-page');

const btnPickFile = document.getElementById('btn-pick-file');
const dbFileInput = document.getElementById('db-file-input');
const excelActionsRow = document.getElementById('excel-actions-row');
const sheetSelect = document.getElementById('sheet-select');
const headerRowInput = document.getElementById('header-row-input');
const dbFilename = document.getElementById('db-filename');

// Receiving DB control elements
const receivingBtnPickFile = document.getElementById('receiving-btn-pick-file');
const receivingDbFileInput = document.getElementById('receiving-db-file-input');
const receivingExcelActionsRow = document.getElementById('receiving-excel-actions-row');
const receivingSheetSelect = document.getElementById('receiving-sheet-select');
const receivingHeaderRowInput = document.getElementById('receiving-header-row-input');


const emptyState = document.getElementById('empty-state');
const editorContent = document.getElementById('editor-content');
const poTitle = document.getElementById('po-title');
const generatorForm = document.getElementById('generator-form');

const btnGenerate = document.getElementById('btn-generate');
const btnSaveShippingChanges = document.getElementById('btn-save-shipping-changes');
const btnShowInFolder = document.getElementById('btn-show-in-folder');
const docsList = document.getElementById('docs-list');

// Toast elements
const toast = document.getElementById('toast');
const toastTitle = document.getElementById('toast-title');
const toastBody = document.getElementById('toast-body');
const toastLinks = document.getElementById('toast-links');
const toastIcon = document.getElementById('toast-icon');

// Form Input Elements
const inputCustomerPo = document.getElementById('customer_po');
const inputLineNum = document.getElementById('line_num');
const inputShippedDate = document.getElementById('shipped_date');
const inputOrderDate = document.getElementById('order_date');
const inputWeight = document.getElementById('weight');
const inputOutboundL = document.getElementById('outbound_l');
const inputOutboundW = document.getElementById('outbound_w');
const inputOutboundH = document.getElementById('outbound_h');
const inputCarrier = document.getElementById('outbound_carrier');
const inputCarrierOther = document.getElementById('outbound_carrier_other');

// --- Carrier / courier dropdowns -------------------------------------------
// Shipping and Receiving both use a fixed list plus a free-text "Others" box.
// The behaviour lives here once so the two cannot drift apart.

function isOtherCarrier(value) {
    const v = (value || '').trim().toLowerCase();
    return v === 'others' || v === 'other';
}

/** The value to save: the picked option, or whatever was typed under Others. */
function carrierEffectiveValue(selectEl, otherEl) {
    if (!selectEl) return '';
    const selVal = selectEl.value.trim();
    if (isOtherCarrier(selVal)) {
        return otherEl ? (otherEl.value.trim() || 'Others') : 'Others';
    }
    return selVal;
}

function showCarrierOther(otherEl, show, focus = false) {
    if (!otherEl) return;
    if (show) {
        otherEl.classList.remove('hidden');
        otherEl.style.display = 'block';
        if (focus) otherEl.focus();
    } else {
        otherEl.classList.add('hidden');
        otherEl.style.display = 'none';
        otherEl.value = '';
    }
}

/** Show or hide the free-text box as the selection changes. */
function wireCarrierSelect(selectEl, otherEl) {
    if (!selectEl || !otherEl) return;
    selectEl.addEventListener('change', () => {
        showCarrierOther(otherEl, isOtherCarrier(selectEl.value), true);
    });
}

/**
 * Load a stored value into the dropdown. Anything not in the list (a freight
 * carrier, "CPU", a pickup note) selects Others and keeps its original text, so
 * converting these fields from free text to a dropdown loses nothing.
 */
function setCarrierValue(selectEl, otherEl, rawValue) {
    if (!selectEl) return;
    const raw = (rawValue || '').trim();
    if (!raw) {
        selectEl.value = '';
        showCarrierOther(otherEl, false);
        return;
    }
    const match = Array.from(selectEl.options)
        .map(o => o.value)
        .find(opt => opt && !isOtherCarrier(opt) && opt.toLowerCase() === raw.toLowerCase());
    if (match) {
        selectEl.value = match;
        showCarrierOther(otherEl, false);
    } else {
        selectEl.value = 'Others';
        showCarrierOther(otherEl, true);
        if (otherEl) otherEl.value = isOtherCarrier(raw) ? '' : raw;
    }
}

function getEffectiveCarrierValue() {
    return carrierEffectiveValue(inputCarrier, inputCarrierOther);
}

wireCarrierSelect(inputCarrier, inputCarrierOther);

const inputRecCourier = document.getElementById('rec-courier');
const inputRecCourierOther = document.getElementById('rec-courier-other');

function getEffectiveRecCourierValue() {
    return carrierEffectiveValue(inputRecCourier, inputRecCourierOther);
}

wireCarrierSelect(inputRecCourier, inputRecCourierOther);
const inputOutboundTracking = document.getElementById('outbound_tracking');
const txtSoldTo = document.getElementById('sold_to_address');
const txtShipTo = document.getElementById('ship_to_address');
const inputFreeReplacement = document.getElementById('free_replacement_note');
const txtNotesList = document.getElementById('notes_list');
const inputCustomerEmail = document.getElementById('customer_email');
const customerEmailTagsContainer = document.getElementById('customer-email-tags');
let customerEmails = [];

function renderEmailTags() {
    if (!customerEmailTagsContainer) return;
    customerEmailTagsContainer.innerHTML = '';
    
    if (customerEmails.length === 0) {
        customerEmailTagsContainer.classList.add('hidden');
        customerEmailTagsContainer.style.display = 'none';
        customerEmailTagsContainer.style.marginBottom = '0px';
        return;
    }
    
    customerEmailTagsContainer.classList.remove('hidden');
    customerEmailTagsContainer.style.display = 'flex';
    customerEmailTagsContainer.style.marginBottom = '6px';
    
    customerEmails.forEach((email, idx) => {
        const tag = document.createElement('span');
        tag.className = 'email-tag';
        
        const textSpan = document.createElement('span');
        textSpan.textContent = email;
        
        const removeBtn = document.createElement('span');
        removeBtn.className = 'email-tag-remove';
        removeBtn.innerHTML = '&times;';
        removeBtn.title = 'Remove email';
        removeBtn.addEventListener('click', () => {
            removeCustomerEmail(idx);
        });
        
        tag.appendChild(textSpan);
        tag.appendChild(removeBtn);
        customerEmailTagsContainer.appendChild(tag);
    });
}

function addCustomerEmail(emailStr) {
    if (!emailStr) return;
    const parts = emailStr.split(/[\s,]+/);
    let added = false;
    let invalidEmails = [];
    const emailRegex = /^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$/;
    
    parts.forEach(part => {
        const clean = part.replace(/^[,;\s]+|[,;\s]+$/g, '').trim();
        if (clean) {
            if (emailRegex.test(clean)) {
                if (!customerEmails.includes(clean)) {
                    customerEmails.push(clean);
                    added = true;
                }
            } else {
                invalidEmails.push(clean);
            }
        }
    });
    
    renderEmailTags();
    
    if (invalidEmails.length > 0) {
        showToast("Invalid Email", `'${invalidEmails.join(', ')}' is not a valid email address.`, null, true);
    }
}

function removeCustomerEmail(index) {
    if (index >= 0 && index < customerEmails.length) {
        customerEmails.splice(index, 1);
        renderEmailTags();
    }
}

const btnSendEmail = document.getElementById('btn-send-email');
const btnCaptureImagesPopup = document.getElementById('btn-capture-images-popup');
const capturesModal = document.getElementById('captures-modal');
const closeCapturesModal = document.getElementById('close-captures-modal');
const capturesGrid = document.getElementById('captures-grid');
const btnRefreshCaptures = document.getElementById('btn-refresh-captures');
const btnLinkImages = document.getElementById('btn-link-images');
const btnBrowseCapturesFolder = document.getElementById('btn-browse-captures-folder');
const shippingCapturesPath = document.getElementById('shipping_captures_path');

// Initialize App
window.addEventListener('DOMContentLoaded', () => {
    checkAuthStatus();
    initWarehouseNotifications();
    
    // Bind Event Listeners
    searchInput.addEventListener('input', handleSearch);
    prevPageBtn.addEventListener('click', () => changePage(-1));
    nextPageBtn.addEventListener('click', () => changePage(1));
    generatorForm.addEventListener('submit', handleFormSubmit);
    if (btnSaveShippingChanges) btnSaveShippingChanges.addEventListener('click', handleSaveShippingChanges);
    if (btnSendEmail) btnSendEmail.addEventListener('click', handleSendEmail);
    if (btnCaptureImagesPopup) btnCaptureImagesPopup.addEventListener('click', openCapturesModalHandler);
    if (closeCapturesModal) closeCapturesModal.addEventListener('click', closeCapturesModalHandler);
    if (btnRefreshCaptures) btnRefreshCaptures.addEventListener('click', refreshCapturesHandler);
    if (btnLinkImages) btnLinkImages.addEventListener('click', linkImagesHandler);
    if (btnBrowseCapturesFolder) btnBrowseCapturesFolder.addEventListener('click', handleBrowseCapturesFolder);
    if (inputCustomerPo) inputCustomerPo.addEventListener('input', updateCapturesPath);

    const btnCaptureDocumentsPopup = document.getElementById('btn-capture-documents-popup');
    const closeReceivingDocumentsModal = document.getElementById('close-receiving-documents-modal');
    const btnRefreshReceivingDocuments = document.getElementById('btn-refresh-receiving-documents');
    const btnLinkReceivingDocuments = document.getElementById('btn-link-receiving-documents');
    const btnBrowseReceivingDocumentsFolder = document.getElementById('btn-browse-receiving-documents-folder');

    if (btnCaptureDocumentsPopup) btnCaptureDocumentsPopup.addEventListener('click', () => openReceivingDocumentsModalHandler());
    if (closeReceivingDocumentsModal) closeReceivingDocumentsModal.addEventListener('click', closeReceivingDocumentsModalHandler);
    if (btnRefreshReceivingDocuments) btnRefreshReceivingDocuments.addEventListener('click', refreshReceivingDocumentsHandler);
    if (btnLinkReceivingDocuments) btnLinkReceivingDocuments.addEventListener('click', linkReceivingDocumentsHandler);
    if (btnBrowseReceivingDocumentsFolder) btnBrowseReceivingDocumentsFolder.addEventListener('click', handleBrowseReceivingDocumentsFolder);

    btnShowInFolder.addEventListener('click', openOutputsFolder);

    if (inputCustomerEmail) {
        inputCustomerEmail.addEventListener('keydown', (e) => {
            if (e.key === ',' || e.key === 'Enter' || (e.key === ' ' && inputCustomerEmail.value.trim().length > 0)) {
                e.preventDefault();
                addCustomerEmail(inputCustomerEmail.value);
                inputCustomerEmail.value = '';
            }
        });

        inputCustomerEmail.addEventListener('input', () => {
            const val = inputCustomerEmail.value;
            if (val.includes(',')) {
                addCustomerEmail(val);
                inputCustomerEmail.value = '';
            }
        });

        inputCustomerEmail.addEventListener('blur', () => {
            if (inputCustomerEmail.value.trim().length > 0) {
                addCustomerEmail(inputCustomerEmail.value);
                inputCustomerEmail.value = '';
            }
        });
    }
    
    btnPickFile.addEventListener('click', triggerFilePicker);
    dbFileInput.addEventListener('change', handleFileUpload);
    sheetSelect.addEventListener('change', handleSheetChange);
    if (headerRowInput) {
        headerRowInput.addEventListener('change', handleHeaderRowChange);
        headerRowInput.addEventListener('keyup', (e) => {
            if (e.key === 'Enter') {
                handleHeaderRowChange(e);
            }
        });
    }

    if (receivingBtnPickFile) receivingBtnPickFile.addEventListener('click', triggerFilePicker);
    if (receivingDbFileInput) receivingDbFileInput.addEventListener('change', handleFileUpload);
    if (receivingSheetSelect) receivingSheetSelect.addEventListener('change', handleSheetChange);
    if (receivingHeaderRowInput) {
        receivingHeaderRowInput.addEventListener('change', handleHeaderRowChange);
        receivingHeaderRowInput.addEventListener('keyup', (e) => {
            if (e.key === 'Enter') {
                handleHeaderRowChange(e);
            }
        });
    }

    // Dynamic lock state updates when Tracking inputs change
    if (inputOutboundTracking) {
        inputOutboundTracking.addEventListener('input', updateShippingLockState);
    }
    const recTrackingInput = document.getElementById('rec-tracking');
    if (recTrackingInput) {
        recTrackingInput.addEventListener('input', updateReceivingLockState);
    }

    // Dynamic Box count change listeners
    const boxesInput = document.getElementById('boxes');
    if (boxesInput) {
        boxesInput.addEventListener('input', (e) => {
            const numBoxes = parseInt(e.target.value) || 1;
            const currentVals = getBoxInputsValues('shipping');
            const weights = parseCommaValues(currentVals.weight, numBoxes);
            const lVals = parseCommaValues(currentVals.l, numBoxes);
            const wVals = parseCommaValues(currentVals.w, numBoxes);
            const hVals = parseCommaValues(currentVals.h, numBoxes);
            renderBoxInputsUI('shipping', numBoxes, weights, lVals, wVals, hVals);
        });
    }

    const recBoxesInput = document.getElementById('rec-boxes');
    if (recBoxesInput) {
        recBoxesInput.addEventListener('input', (e) => {
            const numBoxes = parseInt(e.target.value) || 1;
            const currentVals = getBoxInputsValues('receiving');
            const weights = parseCommaValues(currentVals.weight, numBoxes);
            const lVals = parseCommaValues(currentVals.l, numBoxes);
            const wVals = parseCommaValues(currentVals.w, numBoxes);
            const hVals = parseCommaValues(currentVals.h, numBoxes);
            renderBoxInputsUI('receiving', numBoxes, weights, lVals, wVals, hVals);
        });
    }

    // Non-admin click notification listeners on locked forms
    if (generatorForm) {
        generatorForm.addEventListener('click', (e) => {
            if (currentUserRole !== 'admin' && (currentUsername || '').toLowerCase() !== 'accounting' && selectedRecord) {
                let groupRecords = [selectedRecord];
                const po = (selectedRecord.customer_po || '').trim();
                if (po) {
                    groupRecords = records.filter(r => (r.customer_po || '').trim() === po);
                }
                const trackingInInput = inputOutboundTracking ? inputOutboundTracking.value.trim() : '';
                if (isShippingGroupCompleted(groupRecords) || trackingInInput !== '') {
                    showToast("Editing Restricted", "This order is completed (Tracking / Pro # present). Only an Admin can edit details. Please ask an admin to make changes.", null, true);
                }
            }
        });
    }

    const recFormElement = document.getElementById('receiving-form');
    if (recFormElement) {
        recFormElement.addEventListener('click', (e) => {
            if (currentUserRole !== 'admin' && (currentUsername || '').toLowerCase() !== 'accounting' && activeReceivingRecords.length > 0) {
                const trackingInInput = recTrackingInput ? recTrackingInput.value.trim() : '';
                if (isReceivingGroupCompleted(activeReceivingRecords) || trackingInInput !== '') {
                    showToast("Editing Restricted", "This order is completed (Tracking / Pro # present). Only an Admin can edit details. Please ask an admin to make changes.", null, true);
                }
            }
        });
    }

    // Theme Toggle Handler
    const themeToggle = document.getElementById('theme-toggle');
    const themeIcon = themeToggle ? themeToggle.querySelector('.theme-icon') : null;
    
    // Sync initial toggle button state
    if (document.body.classList.contains('light-theme')) {
        if (themeIcon) themeIcon.textContent = '🌙';
    } else {
        if (themeIcon) themeIcon.textContent = '☀️';
    }
    
    if (themeToggle) {
        themeToggle.addEventListener('click', () => {
            document.body.classList.toggle('light-theme');
            const isLight = document.body.classList.contains('light-theme');
            localStorage.setItem('theme', isLight ? 'light' : 'dark');
            if (themeIcon) {
                themeIcon.textContent = isLight ? '🌙' : '☀️';
            }
        });
    }

    // Sync global line number with the first item's line number
    if (inputLineNum) {
        inputLineNum.addEventListener('input', () => {
            const firstItemCard = document.querySelector('#items-container .item-edit-card');
            if (firstItemCard) {
                const firstLineInput = firstItemCard.querySelector('.item-line-num');
                if (firstLineInput) {
                    firstLineInput.value = inputLineNum.value;
                }
            }
        });
    }

    // Page Switching (Dashboard, Receiving & Order Entry Tabs; Help from nav)
    const tabDashboard = document.getElementById('tab-dashboard');
    const tabReceiving = document.getElementById('tab-receiving');
    const tabOrderEntry = document.getElementById('tab-order-entry');
    const btnHelpNav = document.getElementById('btn-help-nav');
    const pageDashboard = document.getElementById('dashboard-page');
    const pageReceiving = document.getElementById('receiving-page');
    const pageOrderEntry = document.getElementById('order-entry-page');
    const pageHelp = document.getElementById('help-page');
    const btnHelpBack = document.getElementById('btn-help-back');
    const orderEntryForm = document.getElementById('order-entry-form');

    function switchTab(activeTab, activePage) {
        [tabDashboard, tabReceiving, tabOrderEntry].forEach(t => {
            if (t) t.classList.remove('active');
        });
        if (btnHelpNav) {
            if (activePage === pageHelp) {
                btnHelpNav.classList.add('active');
            } else {
                btnHelpNav.classList.remove('active');
            }
        }
        [pageDashboard, pageReceiving, pageOrderEntry, pageHelp].forEach(p => {
            if (p) p.classList.add('hidden');
        });
        const recDropdown = document.getElementById('scans-dropdown-menu');
        if (recDropdown) recDropdown.classList.add('hidden');
        const shipDropdown = document.getElementById('shipping-scans-dropdown-menu');
        if (shipDropdown) shipDropdown.classList.add('hidden');
        if (activeTab && activeTab !== btnHelpNav) activeTab.classList.add('active');
        if (activePage) activePage.classList.remove('hidden');
    }

    if (tabDashboard && tabReceiving && tabOrderEntry && pageDashboard && pageReceiving && pageOrderEntry) {
        tabDashboard.addEventListener('click', () => {
            switchTab(tabDashboard, pageDashboard);
        });

        tabReceiving.addEventListener('click', () => {
            switchTab(tabReceiving, pageReceiving);
            renderReceivingTable();
        });

        tabOrderEntry.addEventListener('click', () => {
            switchTab(tabOrderEntry, pageOrderEntry);
            prefillOrderEntryDefaults();
            loadPendingOrders();
        });

        if (btnHelpNav) {
            btnHelpNav.addEventListener('click', () => {
                switchTab(btnHelpNav, pageHelp);
                loadHelpGuides();
            });
        }

        if (btnHelpBack) {
            btnHelpBack.addEventListener('click', () => {
                switchTab(tabDashboard, pageDashboard);
            });
        }
    }

    const oeCustomerSelect = document.getElementById('oe-customer');
    if (oeCustomerSelect) {
        oeCustomerSelect.addEventListener('change', () => {
            if (oeCustomerSelect.value === '__ADD_NEW__') {
                openAddCustomerModal('customer');
            } else {
                updateCustomerDetailsDropdowns();
            }
        });
    }

    const oeShipToSelect = document.getElementById('oe-ship-to');
    if (oeShipToSelect) {
        oeShipToSelect.addEventListener('change', () => {
            if (oeShipToSelect.value === '__ADD_NEW__') {
                openAddCustomerModal('address');
            }
        });
    }

    const oeContactSelect = document.getElementById('oe-customer-contact');
    if (oeContactSelect) {
        oeContactSelect.addEventListener('change', () => {
            if (oeContactSelect.value === '__ADD_NEW__') {
                openAddCustomerModal('contact');
            }
        });
    }

    const btnCloseAddCustomerModal = document.getElementById('btn-close-add-customer-modal');
    const btnCancelAddCustomer = document.getElementById('btn-cancel-add-customer');
    const btnSaveAddCustomer = document.getElementById('btn-save-add-customer');

    if (btnCloseAddCustomerModal) btnCloseAddCustomerModal.addEventListener('click', closeAddCustomerModal);
    if (btnCancelAddCustomer) btnCancelAddCustomer.addEventListener('click', closeAddCustomerModal);
    if (btnSaveAddCustomer) btnSaveAddCustomer.addEventListener('click', handleSaveAddCustomer);

    const btnAddOeItem = document.getElementById('btn-add-oe-item');
    if (btnAddOeItem) {
        btnAddOeItem.addEventListener('click', () => addOeItemRow());
    }

    const btnExtractPoPdf = document.getElementById('btn-extract-po-pdf');
    const oePoFileInput = document.getElementById('oe-po-file-input');
    if (btnExtractPoPdf && oePoFileInput) {
        btnExtractPoPdf.addEventListener('click', () => {
            oePoFileInput.click();
        });
        oePoFileInput.addEventListener('change', (e) => {
            if (e.target.files && e.target.files.length > 0) {
                handlePoPdfExtraction(e.target.files[0]);
            }
        });
    }

    const oeSectionCard = document.querySelector('.order-entry-section');
    if (oeSectionCard) {
        oeSectionCard.addEventListener('dragover', (e) => {
            e.preventDefault();
            oeSectionCard.classList.add('drag-over');
        });
        oeSectionCard.addEventListener('dragleave', (e) => {
            e.preventDefault();
            oeSectionCard.classList.remove('drag-over');
        });
        oeSectionCard.addEventListener('drop', (e) => {
            e.preventDefault();
            oeSectionCard.classList.remove('drag-over');
            if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length > 0) {
                handlePoPdfExtraction(e.dataTransfer.files[0]);
            }
        });
    }

    if (orderEntryForm) {
        orderEntryForm.addEventListener('submit', handleOrderEntrySubmit);
    }

    const btnCancelOrder = document.getElementById('btn-cancel-order');
    if (btnCancelOrder && orderEntryForm && tabDashboard) {
        btnCancelOrder.addEventListener('click', () => {
            orderEntryForm.reset();
            resetOeItemsTable();
            if (oeCustomerSelect) oeCustomerSelect.value = '';
            updateCustomerDetailsDropdowns();
            tabDashboard.click();
        });
    }

    // Receiving Event Listeners
    const recSearchInput = document.getElementById('receiving-search-input');
    const recPrevPageBtn = document.getElementById('receiving-prev-page');
    const recNextPageBtn = document.getElementById('receiving-next-page');
    const recSelectAllCheckbox = document.getElementById('receiving-select-all');
    const btnReceiveAction = document.getElementById('btn-receive-action');
    
    const recForm = document.getElementById('receiving-form');
    const btnUploadPhoto = document.getElementById('btn-upload-photo');
    const recPhotoFile = document.getElementById('rec-photo-file');
    const recRecordSelect = document.getElementById('rec-record-select');
    const btnOpenReport = document.getElementById('btn-open-report');
    const recReportTextarea = document.getElementById('rec-report-text');
    

    if (recSearchInput) recSearchInput.addEventListener('input', handleReceivingSearch);
    if (recPrevPageBtn) recPrevPageBtn.addEventListener('click', () => changeReceivingPage(-1));
    if (recNextPageBtn) recNextPageBtn.addEventListener('click', () => changeReceivingPage(1));

    const btnCheckScansDropdown = document.getElementById('btn-check-scans-dropdown');
    if (btnCheckScansDropdown) btnCheckScansDropdown.addEventListener('click', toggleScansDropdown);

    const btnCheckShippingScansDropdown = document.getElementById('btn-check-shipping-scans-dropdown');
    if (btnCheckShippingScansDropdown) btnCheckShippingScansDropdown.addEventListener('click', toggleShippingScansDropdown);

    // Close scans dropdown if clicked outside
    document.addEventListener('click', (e) => {
        const recDropdown = document.getElementById('scans-dropdown-menu');
        const recBtn = document.getElementById('btn-check-scans-dropdown');
        if (recDropdown && !recDropdown.classList.contains('hidden')) {
            if (e.target !== recBtn && !recBtn.contains(e.target) && e.target !== recDropdown && !recDropdown.contains(e.target)) {
                recDropdown.classList.add('hidden');
            }
        }

        const shipDropdown = document.getElementById('shipping-scans-dropdown-menu');
        const shipBtn = document.getElementById('btn-check-shipping-scans-dropdown');
        if (shipDropdown && !shipDropdown.classList.contains('hidden')) {
            if (e.target !== shipBtn && !shipBtn.contains(e.target) && e.target !== shipDropdown && !shipDropdown.contains(e.target)) {
                shipDropdown.classList.add('hidden');
            }
        }
    });
    
    if (recForm) recForm.addEventListener('submit', handleReceivingSave);
    if (btnUploadPhoto) btnUploadPhoto.addEventListener('click', handleUploadPhotoClick);
    if (recPhotoFile) recPhotoFile.addEventListener('change', handlePhotoFileChange);
    if (recRecordSelect) recRecordSelect.addEventListener('change', handleReportRecordSelectChange);
    if (btnOpenReport) btnOpenReport.addEventListener('click', handleOpenReportClick);
    if (recReportTextarea) recReportTextarea.addEventListener('input', handleReportTextareaInput);

    // Login form submit handler
    const loginForm = document.getElementById('login-form');
    if (loginForm) {
        loginForm.addEventListener('submit', (e) => {
            e.preventDefault();
            const usernameInput = document.getElementById('login-username');
            const passwordInput = document.getElementById('login-password');
            const loginError = document.getElementById('login-error');
            const btnSubmit = document.getElementById('btn-login-submit');

            if (!usernameInput || !passwordInput) return;

            const username = usernameInput.value.trim();
            const password = passwordInput.value;

            btnSubmit.disabled = true;
            btnSubmit.textContent = 'Signing in...';
            if (loginError) loginError.classList.add('hidden');

            fetch('/api/login', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json'
                },
                body: JSON.stringify({ username, password })
            })
            .then(res => {
                if (!res.ok) {
                    return res.json().then(data => { throw new Error(data.error || 'Login failed'); });
                }
                return res.json();
            })
            .then(data => {
                btnSubmit.disabled = false;
                btnSubmit.textContent = 'Sign In';
                usernameInput.value = '';
                passwordInput.value = '';
                checkAuthStatus();
            })
            .catch(err => {
                btnSubmit.disabled = false;
                btnSubmit.textContent = 'Sign In';
                if (loginError) {
                    loginError.textContent = err.message || 'Invalid username or password.';
                    loginError.classList.remove('hidden');
                }
            });
        });
    }

    // Boss Mode Quick Login handler
    document.querySelectorAll('.btn-boss-user').forEach(btn => {
        btn.addEventListener('click', () => {
            const username = btn.getAttribute('data-username');
            if (!username) return;
            const loginError = document.getElementById('login-error');
            if (loginError) loginError.classList.add('hidden');
            
            fetch('/api/quick-login', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json'
                },
                body: JSON.stringify({ username })
            })
            .then(res => {
                if (!res.ok) {
                    return res.json().then(data => { throw new Error(data.error || 'Quick login failed'); });
                }
                return res.json();
            })
            .then(data => {
                checkAuthStatus();
            })
            .catch(err => {
                if (loginError) {
                    loginError.textContent = err.message || 'Quick login failed.';
                    loginError.classList.remove('hidden');
                }
            });
        });
    });

    // Logout button handler
    const btnLogout = document.getElementById('btn-logout');
    if (btnLogout) {
        btnLogout.addEventListener('click', () => {
            fetch('/api/logout', { method: 'POST' })
            .then(res => res.json())
            .then(data => {
                if (data.success) {
                    helpGuidesData = null;
                    activeGuideId = null;
                    const tabDashboard = document.getElementById('tab-dashboard');
                    if (tabDashboard) tabDashboard.click();
                    checkAuthStatus();
                }
            })
            .catch(err => {
                console.error("Logout failed:", err);
            });
        });
    }

    initPendingOrdersModule();
});

function updateNavTabNames() {
    const tabDashboard = document.getElementById('tab-dashboard');
    const tabReceiving = document.getElementById('tab-receiving');
    const isAccounting = (currentUsername || '').toLowerCase() === 'accounting';

    if (tabDashboard) {
        tabDashboard.innerHTML = isAccounting ? '<span class="tab-icon">💵</span> Account Receivable' : '<span class="tab-icon">🚢</span> Shipping';
    }
    if (tabReceiving) {
        tabReceiving.innerHTML = isAccounting ? '<span class="tab-icon">💳</span> Account Payable' : '<span class="tab-icon">📥</span> Receiving';
    }
}

function checkAuthStatus() {
    fetch('/api/auth-status')
        .then(res => res.json())
        .then(data => {
            const bossLoginSection = document.getElementById('boss-login-section');
            if (bossLoginSection) {
                if (data.boss_mode) {
                    bossLoginSection.classList.remove('hidden');
                } else {
                    bossLoginSection.classList.add('hidden');
                }
            }

            if (data.authenticated) {
                currentUserRole = data.role || 'employee';
                currentUsername = data.username || '';
                updateNavTabNames();
                const loginOverlay = document.getElementById('login-overlay');
                if (loginOverlay) loginOverlay.classList.add('hidden');
                
                const displayName = document.getElementById('user-display-name');
                if (displayName) {
                    displayName.textContent = `${data.username} (${data.role})`;
                }
                
                const profileBadge = document.getElementById('user-profile-badge');
                if (profileBadge) profileBadge.classList.remove('hidden');
                
                const btnLogout = document.getElementById('btn-logout');
                if (btnLogout) btnLogout.classList.remove('hidden');
                
                // Show/hide Order Entry tab based on role
                const tabOrderEntry = document.getElementById('tab-order-entry');
                if (tabOrderEntry) {
                    if (data.role === 'admin') {
                        tabOrderEntry.classList.remove('hidden');
                        loadPendingOrders();
                    } else {
                        tabOrderEntry.classList.add('hidden');
                    }
                }

                // Show/hide Orders to Receive notification for warehouse user ONLY
                const notifWrapper = document.getElementById('warehouse-notif-wrapper');
                const receivingTabBadge = document.getElementById('receiving-tab-badge');
                const isWarehouseUser = (currentUsername.toLowerCase() === 'warehouse');

                if (notifWrapper) {
                    if (isWarehouseUser) {
                        notifWrapper.classList.remove('hidden');
                        loadWarehouseNotifications();
                    } else {
                        notifWrapper.classList.add('hidden');
                        const notifPopup = document.getElementById('warehouse-notif-popup');
                        if (notifPopup) notifPopup.classList.add('hidden');
                    }
                }

                if (receivingTabBadge && !isWarehouseUser) {
                    receivingTabBadge.classList.add('hidden');
                }
                
                // Initialize database and files load
                loadDatabase();
                loadGeneratedFiles();

                updateShippingLockState();
                updateReceivingLockState();
                loadHelpGuides(true);
            } else {
                currentUserRole = 'employee';
                currentUsername = '';
                helpGuidesData = null;
                activeGuideId = null;
                updateNavTabNames();
                const loginOverlay = document.getElementById('login-overlay');
                if (loginOverlay) loginOverlay.classList.remove('hidden');
                
                const profileBadge = document.getElementById('user-profile-badge');
                if (profileBadge) profileBadge.classList.add('hidden');
                
                const btnLogout = document.getElementById('btn-logout');
                if (btnLogout) btnLogout.classList.add('hidden');

                const notifWrapper = document.getElementById('warehouse-notif-wrapper');
                if (notifWrapper) notifWrapper.classList.add('hidden');
                const receivingTabBadge = document.getElementById('receiving-tab-badge');
                if (receivingTabBadge) receivingTabBadge.classList.add('hidden');
            }
        })
        .catch(err => {
            console.error("Auth check failed:", err);
            const loginOverlay = document.getElementById('login-overlay');
            if (loginOverlay) loginOverlay.classList.remove('hidden');
        });
}

// Fetch CSV/Excel Data from API
function loadDatabase() {
    // 1. Fetch DB status first
    fetch('/api/db-status')
        .then(res => res.json())
        .then(status => {
            dbFilename.textContent = status.filename;
            const recDbFilename = document.getElementById('receiving-db-filename');
            if (recDbFilename) recDbFilename.textContent = status.filename;
            loadCustomersData();
            
            // Render sheets if it's an Excel database
            if (status.sheets && status.sheets.length > 0) {
                sheetSelect.innerHTML = '';
                if (receivingSheetSelect) receivingSheetSelect.innerHTML = '';
                status.sheets.forEach(sheet => {
                    const opt1 = document.createElement('option');
                    opt1.value = sheet;
                    opt1.textContent = sheet;
                    if (sheet === status.sheet_name) {
                        opt1.selected = true;
                    }
                    sheetSelect.appendChild(opt1);
                    
                    if (receivingSheetSelect) {
                        const opt2 = document.createElement('option');
                        opt2.value = sheet;
                        opt2.textContent = sheet;
                        if (sheet === status.sheet_name) {
                            opt2.selected = true;
                        }
                        receivingSheetSelect.appendChild(opt2);
                    }
                });
                if (headerRowInput) headerRowInput.value = status.header_row || 1;
                if (receivingHeaderRowInput) receivingHeaderRowInput.value = status.header_row || 1;
                
                if (excelActionsRow) excelActionsRow.classList.remove('hidden');
                if (receivingExcelActionsRow) receivingExcelActionsRow.classList.remove('hidden');
            } else {
                if (excelActionsRow) excelActionsRow.classList.add('hidden');
                if (receivingExcelActionsRow) receivingExcelActionsRow.classList.add('hidden');
                
                sheetSelect.innerHTML = '<option value="">Select Sheet...</option>';
                if (receivingSheetSelect) receivingSheetSelect.innerHTML = '<option value="">Select Sheet...</option>';
                
                if (headerRowInput) headerRowInput.value = 1;
                if (receivingHeaderRowInput) receivingHeaderRowInput.value = 1;
            }
            
            // 2. Fetch actual records
            return fetch('/api/records');
        })
        .then(res => res.json())
        .then(data => {
            setRecords(data);
            recordsCount.textContent = `${records.length} records loaded`;
            
            // Deselect selected row if the records changed
            if (selectedRecord) {
                const updatedRec = records.find(r => r.row_id === selectedRecord.row_id);
                if (updatedRec) {
                    selectedRecord = updatedRec;
                    renderLinkedImages(selectedRecord);
                } else {
                    selectedRecord = null;
                    emptyState.classList.remove('hidden');
                    editorContent.classList.add('hidden');
                }
            }
            
            // Reset receiving selection on DB load
            selectedReceivingRowIds.clear();
            activeReceivingRecords = [];
            receivingReports = {};
            uploadedPhotoName = '';
            
            const recEmptyState = document.getElementById('receiving-empty-state');
            const recEditorContent = document.getElementById('receiving-editor-content');
            if (recEmptyState) recEmptyState.classList.remove('hidden');
            if (recEditorContent) recEditorContent.classList.add('hidden');
            
            renderTable();
            renderReceivingTable();
        })
        .catch(err => {
            console.error("Error loading database:", err);
            recordsCount.textContent = "Error loading database";
        });
}

// Group records by Customer PO globally
function groupRecordsByCustomerPo(recordList) {
    const result = [];
    const seenPos = new Set();
    
    for (const rec of recordList) {
        const po = (rec.customer_po || '').trim();
        if (!po) {
            result.push(rec);
            continue;
        }
        if (seenPos.has(po)) {
            continue;
        }
        // Find all records with this customer_po in the list
        const group = recordList.filter(r => (r.customer_po || '').trim() === po);
        result.push(...group);
        seenPos.add(po);
    }
    return result;
}

function setRecords(data) {
    records = groupRecordsByCustomerPo(data);
    filteredRecords = [...records];
    receivingFilteredRecords = [...records];
}

// Render data grid rows
function renderTable() {
    tableBody.innerHTML = '';
    
    if (filteredRecords.length === 0) {
        tableBody.innerHTML = `<tr><td colspan="6" style="text-align: center; padding: 30px;">No records found matching search.</td></tr>`;
        pageIndicator.textContent = 'Page 0 of 0';
        prevPageBtn.disabled = true;
        nextPageBtn.disabled = true;
        return;
    }
    
    const startIdx = (currentPage - 1) * rowsPerPage;
    const endIdx = Math.min(startIdx + rowsPerPage, filteredRecords.length);
    const totalPages = Math.ceil(filteredRecords.length / rowsPerPage);
    
    pageIndicator.textContent = `Page ${currentPage} of ${totalPages}`;
    prevPageBtn.disabled = currentPage === 1;
    nextPageBtn.disabled = currentPage === totalPages;
    
    for (let i = startIdx; i < endIdx; i++) {
        const rec = filteredRecords[i];
        const tr = document.createElement('tr');
        
        const po = (rec.customer_po || '').trim();
        let isChild = false;
        if (po) {
            if (i > 0 && (filteredRecords[i - 1].customer_po || '').trim() === po) {
                isChild = true;
            }
        }
        
        if (isChild) {
            tr.classList.add('child-record');
        }
        
        tr.setAttribute('data-po', po);
        tr.setAttribute('data-row-id', rec.row_id);
        
        const isSelected = selectedRecord && (
            selectedRecord.row_id === rec.row_id || 
            (po !== '' && (selectedRecord.customer_po || '').trim() === po)
        );
        
        if (isSelected) {
            tr.classList.add('selected');
        }
        
        const trackingInputVal = isSelected && inputOutboundTracking ? inputOutboundTracking.value : '';
        const { statusClass, statusLabel } = getShippingInvoiceStatus(rec, trackingInputVal);
        
        // Truncate desc for table
        const partReceivedText = rec.part_received || '';
        const shortDesc = partReceivedText.length > 35 ? partReceivedText.substring(0, 35) + '...' : partReceivedText;
        
        const rmsPoText = escapeHtml(rec.rms_po || 'N/A');
        const rmsDisplay = isChild ? `↳ ${rmsPoText}` : `<strong>${rmsPoText}</strong>`;
        
        tr.innerHTML = `
            <td>${rmsDisplay}</td>
            <td>${escapeHtml(rec.customer || 'N/A')}</td>
            <td>${escapeHtml(rec.customer_po || 'N/A')}</td>
            <td title="${escapeAttr(rec.part_received)}">${escapeHtml(shortDesc)}</td>
            <td>${escapeHtml(rec.outbound_date || rec.inbound_date || 'N/A')}</td>
            <td><span class="status-badge ${statusClass}">${statusLabel}</span></td>
        `;
        
        tr.addEventListener('click', () => selectRow(rec, tr));
        tableBody.appendChild(tr);
    }
}

// Search Filter Handler
function handleSearch() {
    const query = searchInput.value.toLowerCase().trim();
    
    if (query === '') {
        filteredRecords = [...records];
    } else {
        filteredRecords = records.filter(rec => {
            return (
                (rec.rms_po && rec.rms_po.toLowerCase().includes(query)) ||
                (rec.customer_po && rec.customer_po.toLowerCase().includes(query)) ||
                (rec.customer && rec.customer.toLowerCase().includes(query)) ||
                (rec.vendor && rec.vendor.toLowerCase().includes(query)) ||
                (rec.part_received && rec.part_received.toLowerCase().includes(query)) ||
                (rec.outbound_date && rec.outbound_date.toLowerCase().includes(query)) ||
                (rec.inbound_date && rec.inbound_date.toLowerCase().includes(query))
            );
        });
    }
    
    currentPage = 1;
    renderTable();
}

// Pagination Changer
function changePage(direction) {
    const totalPages = Math.ceil(filteredRecords.length / rowsPerPage);
    const newPage = currentPage + direction;
    
    if (newPage >= 1 && newPage <= totalPages) {
        currentPage = newPage;
        renderTable();
    }
}

// Smart Regex Parser for Part Received
function parsePartReceived(str) {
    if (!str) return { qty: 1, partNum: "", desc: "" };

    let qty = 1;
    let partNum = "";
    let desc = str;

    // 1. Extract Qty: Matches "QTY 4" or "QTY4" or "QTY: 4" or "QTY:4"
    const qtyRegex = /QTY\s*[:\-]?\s*(\d+)/i;
    const qtyMatch = str.match(qtyRegex);
    if (qtyMatch) {
        qty = parseInt(qtyMatch[1], 10);
    }

    // 2. Extract PN: Matches "PN 1-503-24-065" or "P/N 1-503-24-065" or "PN: 1" or "P/N:1"
    const pnRegex = /P[/\-]?N\s*[:\-]?\s*([A-Z0-9_\-\.\/]+)/i;
    const pnMatch = str.match(pnRegex);
    if (pnMatch) {
        partNum = pnMatch[1].trim();
        desc = str.replace(/QTY\s*[:\-]?\s*\d+/gi, '');
        desc = desc.replace(/P[/\-]?N\s*[:\-]?\s*[A-Z0-9_\-\.\/]+/gi, '');
    } else {
        // Fallback: Remove QTY prefix and inspect remaining leading tokens
        let remaining = str.replace(/QTY\s*[:\-]?\s*\d+/gi, '').trim();
        remaining = remaining.replace(/^[\s,\.\-:]+/, '').trim();
        
        const tokens = remaining.split(/\s+/);
        if (tokens.length > 0) {
            const firstToken = tokens[0];
            if (/[\d\-]/.test(firstToken) || tokens.length === 1) {
                partNum = firstToken;
                desc = tokens.slice(1).join(' ');
            } else {
                desc = remaining;
            }
        }
    }

    // Clean up punctuation leftovers
    desc = desc.replace(/^\s*[\s,\.\-:]+\s*/, '');
    desc = desc.replace(/\s*[\s,\.\-:]+\s*$/, '');
    desc = desc.replace(/\s+/g, ' ').trim();

    return { qty, partNum, desc };
}

// Format current date as MM/DD/YYYY
function getFormattedToday() {
    const today = new Date();
    const mm = String(today.getMonth() + 1).padStart(2, '0');
    const dd = String(today.getDate()).padStart(2, '0');
    const yyyy = today.getFullYear();
    return `${mm}/${dd}/${yyyy}`;
}

// Select a Row & Populate Editor Panel
function selectRow(record, trElement) {
    selectedRecord = record;
    
    // Highlight all rows in the group in the table
    const po = (record.customer_po || '').trim();
    const rows = tableBody.getElementsByTagName('tr');
    for (let r of rows) {
        const rowPo = r.getAttribute('data-po');
        if (po && rowPo === po) {
            r.classList.add('selected');
        } else if (r.getAttribute('data-row-id') == record.row_id) {
            r.classList.add('selected');
        } else {
            r.classList.remove('selected');
        }
    }
    
    // Reveal editor panel, hide empty state
    emptyState.classList.add('hidden');
    editorContent.classList.remove('hidden');
    const shipDropdown = document.getElementById('shipping-scans-dropdown-menu');
    if (shipDropdown) shipDropdown.classList.add('hidden');
    
    // Get all records in the group
    let groupRecords = [record];
    if (po) {
        groupRecords = records.filter(r => (r.customer_po || '').trim() === po);
    }
    
    // Populate header info listing Customer PO for group
    const custPo = [...new Set(groupRecords.map(r => r.customer_po).filter(Boolean))].join(', ') || record.customer_po || 'N/A';
    poTitle.textContent = custPo;
    
    // Map customer standard address & notes templates
    let customerType = 'DEFAULT';
    const custNameUpper = (record.customer || '').toUpperCase();
    if (custNameUpper.includes('GE')) {
        customerType = 'GE';
    } else if (custNameUpper.includes('JORD')) {
        customerType = 'JORDS';
    }
    
    // Dynamically build and render item cards
    const itemsContainer = document.getElementById('items-container');
    itemsContainer.innerHTML = '';
    
    groupRecords.forEach((item, index) => {
        const parsed = parsePartReceived(item.part_received);
        const defaultHs = customerType === 'JORDS' ? '8481.80.3060' : '3926.90.9985';
        
        const isAccountingUser = (currentUsername || '').toLowerCase() === 'accounting';
        const card = document.createElement('div');
        card.className = 'item-edit-card';
        card.setAttribute('data-row-id', item.row_id || '');

        if (isAccountingUser) {
            const isReceived = (item.received_date || '').trim() !== '';
            const invStatus = (item.invoice_status || '').trim() || 'To Be Invoiced';
            const invDate = (item.invoice_date || '').trim();
            const invNum = (item.invoice_number || item.rms_invoice || '').trim();
            const payType = (item.payment_type || '').trim();
            const payRef = (item.payment_reference || item.payment_ref || '').trim();
            const payDate = (item.payment_date || '').trim();
            const payMode = (item.payment_mode || '').trim();

            card.innerHTML = `
                <div class="item-card-header">
                    <h4>Line #${index + 1} — RMS P.O: ${item.rms_po || 'N/A'}</h4>
                    <input type="hidden" class="item-rms-po" value="${escapeAttr(item.rms_po || '')}">
                    <input type="hidden" class="item-row-id" value="${escapeAttr(item.row_id || '')}">
                </div>
                <div class="form-grid">
                    <div class="form-group">
                        <label>Line Number</label>
                        <input type="text" class="item-line-num input-readonly" value="${escapeAttr(index + 1)}" readonly>
                    </div>
                    <div class="form-group">
                        <label>Part Number</label>
                        <input type="text" class="item-part-num input-readonly" value="${escapeAttr(parsed.partNum)}" readonly>
                    </div>
                    <div class="form-group span-2">
                        <label>Description</label>
                        <input type="text" class="item-part-desc input-readonly" value="${escapeAttr(parsed.desc)}" readonly>
                    </div>
                </div>
                <div class="accounting-inputs-section" style="margin-top: 14px; padding-top: 12px; border-top: 1px dashed var(--card-border);">
                    <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 14px; margin-bottom: 12px;">
                        <div class="form-group">
                            <label>Invoice Date</label>
                            <input type="text" class="item-invoice-date" placeholder="MM/DD/YYYY" value="${escapeAttr(invDate)}">
                        </div>
                        <div class="form-group">
                            <label>Invoice Number</label>
                            <input type="text" class="item-invoice-number" placeholder="Invoice #" value="${escapeAttr(invNum)}">
                        </div>
                    </div>
                    <div style="font-weight: 600; font-size: 0.8rem; color: var(--text-secondary); margin-bottom: 8px;">Payment Details</div>
                    <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 14px;">
                        <div class="form-group">
                            <label>Payment Type</label>
                            <input type="text" class="item-payment-type" placeholder="e.g. Full / Partial" value="${escapeAttr(payType)}">
                        </div>
                        <div class="form-group">
                            <label>Payment Reference</label>
                            <input type="text" class="item-payment-reference" placeholder="e.g. Check # / Ref #" value="${escapeAttr(payRef)}">
                        </div>
                        <div class="form-group">
                            <label>Payment Date</label>
                            <input type="text" class="item-payment-date" placeholder="MM/DD/YYYY" value="${escapeAttr(payDate)}">
                        </div>
                        <div class="form-group">
                            <label>Payment Mode</label>
                            <input type="text" class="item-payment-mode" placeholder="e.g. Wire / Check / ACH" value="${escapeAttr(payMode)}">
                        </div>
                    </div>
                </div>
            `;
            const numInput = card.querySelector('.item-invoice-number');
            const dateInput = card.querySelector('.item-invoice-date');
            if (numInput && dateInput) {
                numInput.addEventListener('input', () => {
                    if (numInput.value.trim() !== '' && !dateInput.value.trim()) {
                        dateInput.value = getFormattedToday();
                    }
                });
            }
            const payRefInput = card.querySelector('.item-payment-reference');
            const payModeInput = card.querySelector('.item-payment-mode');
            const payDateInput = card.querySelector('.item-payment-date');
            const autoFillPayDate = () => {
                if (((payRefInput && payRefInput.value.trim() !== '') || (payModeInput && payModeInput.value.trim() !== '')) && payDateInput && !payDateInput.value.trim()) {
                    payDateInput.value = getFormattedToday();
                }
            };
            if (payRefInput) payRefInput.addEventListener('input', autoFillPayDate);
            if (payModeInput) payModeInput.addEventListener('input', autoFillPayDate);

            itemsContainer.appendChild(card);
            return;
        }

        card.innerHTML = `
            <div class="item-card-header">
                <h4>Line #${index + 1} — RMS P.O: ${item.rms_po || 'N/A'}</h4>
                <input type="hidden" class="item-rms-po" value="${escapeAttr(item.rms_po || '')}">
            </div>
            <div class="form-grid">
                <div class="form-group span-2">
                    <label>Item Description</label>
                    <input type="text" class="item-part-received input-readonly" value="${escapeAttr(item.part_received || '')}" readonly>
                </div>
                <div class="form-group">
                    <label>Line Number</label>
                    <input type="text" class="item-line-num" value="${escapeAttr(index + 1)}">
                </div>
                <div class="form-group">
                    <label>Part Number</label>
                    <input type="text" class="item-part-num" value="${escapeAttr(parsed.partNum)}">
                </div>
                <div class="form-group span-2">
                    <label>Description</label>
                    <input type="text" class="item-part-desc" value="${escapeAttr(parsed.desc)}">
                </div>
                <div class="form-group">
                    <label>Quantity Received</label>
                    <input type="number" class="item-qty" min="0" value="${escapeAttr(parsed.qty)}">
                </div>
                <div class="form-group">
                    <label>Backordered Qty</label>
                    <input type="number" class="item-backordered" min="0" value="0">
                </div>
                <div class="form-group">
                    <label>HS Code</label>
                    <input type="text" class="item-hs-code" value="${escapeAttr(item.hs_code || defaultHs)}">
                </div>
                <div class="form-group">
                    <label>Invoice Amount ($)</label>
                    <input type="text" class="item-amount" value="120.00">
                </div>
            </div>
            <!-- Item Linked Captures List (Requirement 3: above Accepted row) -->
            <div class="item-linked-images-container ${(item.captures && item.captures.length > 0) ? '' : 'hidden'}" style="margin-top: 14px; padding-top: 10px; border-top: 1px dashed var(--card-border);">
                <label style="font-weight: 600; font-size: 0.8rem; color: var(--text-secondary); margin-bottom: 6px; display: block;">Linked Images</label>
                <div class="item-linked-images-list" style="display: flex; flex-direction: column; gap: 6px; background: var(--input-bg); border-radius: 8px; padding: 8px; border: 1px solid var(--input-border); max-height: 120px; overflow-y: auto;">
                    <!-- Dynamic capture image links rendered here -->
                </div>
            </div>

            <!-- Requirement 1: Capture Image button in item details section on same row as Accepted checkbox with space-between alignment -->
            <div class="item-acceptance-row" style="margin-top: 10px; padding-top: 10px; border-top: 1px dashed var(--card-border); display: flex; align-items: center; justify-content: space-between; gap: 8px;">
                <div style="display: flex; align-items: center; gap: 8px;">
                    <input type="checkbox" class="item-accepted-checkbox" id="accept-item-${index}" style="width: auto; height: auto; cursor: pointer;">
                    <label for="accept-item-${index}" style="font-size: 12px; font-weight: 600; cursor: pointer; color: var(--text-primary); margin: 0;">Accepted</label>
                </div>
                <button type="button" class="btn btn-secondary btn-capture-item-image" style="padding: 4px 10px; font-size: 12px; width: auto;">
                    <span class="btn-icon">📷</span> Capture a image
                </button>
            </div>
        `;
        itemsContainer.appendChild(card);

        // Render item captures list if available
        renderItemCardCaptures(card, item.captures);

        // Bind Capture Image button listener for this specific item record
        const btnCaptureItemImage = card.querySelector('.btn-capture-item-image');
        if (btnCaptureItemImage) {
            btnCaptureItemImage.addEventListener('click', () => {
                openCapturesModalHandler(item);
            });
        }

        // Sync first item's line number with the global line number input
        const lineNumInput = card.querySelector('.item-line-num');
        if (index === 0 && inputLineNum && lineNumInput) {
            lineNumInput.addEventListener('input', () => {
                inputLineNum.value = lineNumInput.value;
            });
        }

        // Accepted checkbox validation logic: ensure all input fields in item details have values
        const acceptedCb = card.querySelector('.item-accepted-checkbox');
        if (acceptedCb) {
            const cardInputs = card.querySelectorAll('input:not([type="hidden"]):not([type="checkbox"])');
            const captureBtn = card.querySelector('.btn-capture-item-image');

            acceptedCb.addEventListener('change', (e) => {
                if (acceptedCb.checked) {
                    // Reset previous error outlines
                    cardInputs.forEach(input => input.classList.remove('input-error'));
                    if (captureBtn) captureBtn.classList.remove('input-error');

                    let blankFound = false;
                    cardInputs.forEach(input => {
                        if (!input.value || input.value.trim() === '') {
                            blankFound = true;
                            input.classList.add('input-error');
                        }
                    });

                    if (blankFound) {
                        acceptedCb.checked = false;
                        showToast("Incomplete Item Details", "Please fill in all input fields in item details before accepting.", null, true);
                    }
                } else {
                    // Unchecking removes error outlines for this card
                    cardInputs.forEach(input => input.classList.remove('input-error'));
                    if (captureBtn) captureBtn.classList.remove('input-error');
                }
            });

            // Handle input typing: clear error outline when user types, or reset Accepted status if blanked
            cardInputs.forEach(input => {
                input.addEventListener('input', () => {
                    if (input.value && input.value.trim() !== '') {
                        input.classList.remove('input-error');
                    }
                    if (acceptedCb.checked && (!input.value || input.value.trim() === '')) {
                        acceptedCb.checked = false;
                        input.classList.add('input-error');
                        showToast("Accepted Reset", "Item detail field is blank. Accepted status has been unchecked.", null, true);
                    }
                });
            });
        }
    });
    
    // Fill in shared Form Inputs
    inputCustomerPo.value = record.customer_po || '';
    if (inputLineNum) {
        inputLineNum.value = '1';
    }
    inputShippedDate.value = record.shipped_date || getFormattedToday();
    
    // Pre-fill Order Date (outbound_date if exists, else inbound_date)
    inputOrderDate.value = record.outbound_date || record.inbound_date || getFormattedToday();
    
    // Pre-fill Boxes, Weight & Dimensions
    const boxesEl = document.getElementById('boxes');
    const numBoxes = parseInt(record.no_of_boxes) || 1;
    if (boxesEl) boxesEl.value = String(numBoxes);

    const weightsVal = record.outbound_weight || record.inbound_weight || '';
    let lVal = '', wVal = '', hVal = '';
    if (record.outbound_l || record.outbound_w || record.outbound_h) {
        lVal = record.outbound_l || '';
        wVal = record.outbound_w || '';
        hVal = record.outbound_h || '';
    } else if (record.inbound_l || record.inbound_w || record.inbound_h) {
        lVal = record.inbound_l || '';
        wVal = record.inbound_w || '';
        hVal = record.inbound_h || '';
    }

    renderBoxInputsUI('shipping', numBoxes, weightsVal, lVal, wVal, hVal);
    
    // Pre-fill Carrier (dropdown + free-text Others box)
    setCarrierValue(inputCarrier, inputCarrierOther, record.outbound_carrier);
    if (inputOutboundTracking) {
        inputOutboundTracking.value = record.outbound_tracking || '';
    }

    customerEmails = [];
    if (record && record.customer_contact) {
        const contact = record.customer_contact.toString().trim();
        const emailMatches = contact.match(/([a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,})/g);
        if (emailMatches) {
            const emailRegex = /^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$/;
            emailMatches.forEach(email => {
                const clean = email.trim();
                if (clean && emailRegex.test(clean) && !customerEmails.includes(clean)) {
                    customerEmails.push(clean);
                }
            });
        }
    }
    if (inputCustomerEmail) inputCustomerEmail.value = '';
    renderEmailTags();
    
    // Set Addresses
    txtSoldTo.value = ADDRESSES[customerType].sold_to;
    txtShipTo.value = ADDRESSES[customerType].ship_to;
    
    // Prefill Jords notes if customer is Jords
    if (customerType === 'JORDS') {
        inputFreeReplacement.value = "Free replacement";
        txtNotesList.value = "1.Vent Plug need to be shipped loose.\n2.Usage of Teflon tape is prohibited.\n3.SS BOLTS LENGTH 2.25\"";
    } else {
        inputFreeReplacement.value = "";
        txtNotesList.value = "";
    }
    
    // Reset toast and scroll editor card into view
    closeToast();
    loadGeneratedFiles(record); // Clear/Load file list for the new selection
    renderLinkedImages(record); // Render linked shipping images
    updateCapturesPath();
    updateShippingLockState();
    document.getElementById('editor-card').scrollIntoView({ behavior: 'smooth' });
}

// Reads a dimension input safely: a missing element must not abort document
// generation the way a bare `.value` reference did.
function dimValue(el) {
    return el && el.value ? el.value.trim() : '';
}

// Handle Form Submission: Dispatch data to backend API
function handleFormSubmit(e) {
    e.preventDefault();
    if (!selectedRecord) return;
    
    // Verify item acceptance
    const checkboxes = document.querySelectorAll('#items-container .item-accepted-checkbox');
    let allAccepted = true;
    checkboxes.forEach(cb => {
        if (!cb.checked) {
            allAccepted = false;
            cb.dispatchEvent(new Event('change'));
        }
    });
    
    if (!allAccepted) {
        showToast("Acceptance Required", "Please accept these items to generate documents.", null, true);
        return;
    }
    
    // Lock button state
    btnGenerate.disabled = true;
    btnGenerate.innerHTML = `<span class="btn-icon">⏳</span> Generating files...`;
    
    // Process notes list
    const rawNotes = txtNotesList.value.split('\n');
    const notesArray = rawNotes.map(n => n.trim()).filter(n => n !== "");
    
    // Calculate ref_num using PO suffix + RMS P.O.
    let refNum = "";
    const po = inputCustomerPo.value.trim();
    const rms = (selectedRecord.rms_po || '').trim();
    if (po && rms) {
        const poSuffix = po.length >= 5 ? po.substring(po.length - 5) : po;
        refNum = `${poSuffix}-${rms}`;
    }
    
    // Read all items from the dynamic cards
    const items = [];
    const cards = document.querySelectorAll('#items-container .item-edit-card');
    cards.forEach(card => {
        const fieldVal = (sel, fallback = '') => {
            const el = card.querySelector(sel);
            return el ? el.value : fallback;
        };
        items.push({
            rms_po: fieldVal('.item-rms-po'),
            line_num: fieldVal('.item-line-num'),
            part_received: fieldVal('.item-part-received'),
            part_num: fieldVal('.item-part-num'),
            part_desc: fieldVal('.item-part-desc'),
            description: fieldVal('.item-part-desc'), // compatibility
            qty: fieldVal('.item-qty', '0'),
            backordered: fieldVal('.item-backordered', '0'),
            hs_code: fieldVal('.item-hs-code'),
            amount: fieldVal('.item-amount', '0.00')
        });
    });
    
    // Top-level compatibility fields (using first item's details if items exist)
    const firstItem = items[0] || {};
    
    const requestData = {
        rms_po: selectedRecord.rms_po,
        customer_po: inputCustomerPo.value,
        part_num: firstItem.part_num || '',
        part_desc: firstItem.part_desc || '',
        description: firstItem.part_desc || '', // Compatibility
        qty: firstItem.qty || '0',
        backordered: firstItem.backordered || '0',
        hs_code: firstItem.hs_code || '',
        amount: firstItem.amount || '0.00',
        line_num: (inputLineNum ? inputLineNum.value : '') || firstItem.line_num || '1',
        date: inputShippedDate.value,
        order_date: inputOrderDate.value,
        weight: inputWeight.value,
        size: `${dimValue(inputOutboundL)}x${dimValue(inputOutboundW)}x${dimValue(inputOutboundH)}`,
        sold_to_address: txtSoldTo.value,
        ship_to_address: txtShipTo.value,
        free_replacement_note: inputFreeReplacement.value,
        notes: notesArray,
        ref_num: refNum,
        tax_id: "36-4426459",
        items: items
    };
    
    fetch('/api/generate', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json'
        },
        body: JSON.stringify(requestData)
    })
    .then(res => res.json())
    .then(data => {
        btnGenerate.disabled = false;
        btnGenerate.innerHTML = `<span class="btn-icon">⚡</span> Generate All 3 Documents`;
        
        if (data.success) {
            showToast("Success", "All three files generated successfully in your Outputs folder!", data.files);
            const scrollToDocs = () => {
                const genSection = document.getElementById('generated-section') || document.querySelector('.generated-section');
                if (genSection) {
                    genSection.scrollIntoView({ behavior: 'smooth', block: 'start' });
                }
            };
            scrollToDocs();
            const loadPromise = loadGeneratedFiles(selectedRecord);
            if (loadPromise && typeof loadPromise.then === 'function') {
                loadPromise.then(() => {
                    setTimeout(scrollToDocs, 100);
                });
            }
        } else {
            showToast("Generation Error", data.error || "Failed to generate documents", null, true);
        }
    })
    .catch(err => {
        btnGenerate.disabled = false;
        btnGenerate.innerHTML = `<span class="btn-icon">⚡</span> Generate All 3 Documents`;
        showToast("Server Error", "An error occurred on the server.", null, true);
        console.error("Submit Error:", err);
    });
}

function handleSaveShippingChanges(e) {
    if (!selectedRecord) return;

    const isAccounting = (currentUsername || '').toLowerCase() === 'accounting';
    if (isAccounting) {
        const saveBtn = document.getElementById('btn-save-shipping-changes');
        const originalText = saveBtn ? saveBtn.innerHTML : '';
        if (saveBtn) {
            saveBtn.disabled = true;
            saveBtn.innerHTML = `<span class="btn-icon">⏳</span> Saving...`;
        }

        let groupRecords = [selectedRecord];
        const po = (selectedRecord.customer_po || '').trim();
        if (po) {
            groupRecords = records.filter(r => (r.customer_po || '').trim() === po);
        }

        const cards = document.querySelectorAll('#items-container .item-edit-card');
        const updates = [];
        cards.forEach((card, index) => {
            const rec = groupRecords[index];
            if (!rec) return;

            const invDate = card.querySelector('.item-invoice-date')?.value.trim() || '';
            const invNum = card.querySelector('.item-invoice-number')?.value.trim() || '';
            const payType = card.querySelector('.item-payment-type')?.value.trim() || '';
            const payRef = card.querySelector('.item-payment-reference')?.value.trim() || '';
            const payDate = card.querySelector('.item-payment-date')?.value.trim() || '';
            const payMode = card.querySelector('.item-payment-mode')?.value.trim() || '';
            const isBothEntered = invDate !== '' && invNum !== '';
            const invStatus = isBothEntered ? 'Invoiced' : 'To Be Invoiced';

            updates.push({
                row_id: rec.row_id,
                row_hash: rec.row_hash,
                invoice_status: invStatus,
                invoice_date: invDate,
                invoice_number: invNum,
                payment_type: payType,
                payment_reference: payRef,
                payment_date: payDate,
                payment_mode: payMode
            });
        });

        fetch('/api/update-records', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ updates })
        })
        .then(res => res.json())
        .then(data => {
            if (saveBtn) {
                saveBtn.disabled = false;
                saveBtn.innerHTML = originalText;
            }
            if (data.success) {
                showToast("Invoice Details Saved", `Successfully updated invoice details for ${updates.length} records.`, null, false);
                loadDatabase();
            } else {
                showToast("Save Failed", data.error || "Failed to update invoice details.", null, true);
            }
        })
        .catch(err => {
            if (saveBtn) {
                saveBtn.disabled = false;
                saveBtn.innerHTML = originalText;
            }
            showToast("Save Error", "An error occurred while saving invoice details.", null, true);
        });
        return;
    }

    if (currentUserRole !== 'admin') {
        let groupRecordsCheck = [selectedRecord];
        const poCheck = (selectedRecord.customer_po || '').trim();
        if (poCheck) {
            groupRecordsCheck = records.filter(r => (r.customer_po || '').trim() === poCheck);
        }
        const trackingInInput = inputOutboundTracking ? inputOutboundTracking.value.trim() : '';
        if (isShippingGroupCompleted(groupRecordsCheck) || trackingInInput !== '') {
            showToast("Access Denied", "This order is completed (Tracking / Pro # present). Only an Admin can edit details. Please ask an admin to make changes.", null, true);
            return;
        }
    }

    const saveBtn = document.getElementById('btn-save-shipping-changes');
    const originalText = saveBtn.innerHTML;

    saveBtn.disabled = true;
    saveBtn.innerHTML = `<span class="btn-icon">⏳</span> Saving...`;

    const po = (selectedRecord.customer_po || '').trim();
    let groupRecords = [selectedRecord];
    if (po) {
        groupRecords = records.filter(r => (r.customer_po || '').trim() === po);
    }

    const cards = document.querySelectorAll('#items-container .item-edit-card');
    if (cards.length === 0) {
        saveBtn.disabled = false;
        saveBtn.innerHTML = originalText;
        return;
    }

    const updates = [];

    // Read metadata inputs
    const customerPoVal = inputCustomerPo.value.trim();
    const orderDateVal = inputOrderDate.value.trim();
    const shipToVal = txtShipTo.value.trim();
    const shippedDateVal = inputShippedDate.value.trim();
    const carrierVal = getEffectiveCarrierValue();
    const outboundTrackingVal = inputOutboundTracking ? inputOutboundTracking.value.trim() : '';

    // Auto-add any pending text typed in input Customer Email box
    if (inputCustomerEmail && inputCustomerEmail.value.trim().length > 0) {
        addCustomerEmail(inputCustomerEmail.value);
        inputCustomerEmail.value = '';
    }
    const customerContactVal = customerEmails.join(', ');

    // Read box weights & dimensions
    const boxVals = getBoxInputsValues('shipping');

    cards.forEach((card, index) => {
        const rec = groupRecords[index];
        if (!rec) return;

        const readField = (sel) => {
            const el = card.querySelector(sel);
            return el ? el.value.trim() : '';
        };
        const lineNumVal = readField('.item-line-num');
        const partNumVal = readField('.item-part-num');
        const descVal = readField('.item-part-desc');
        const qtyVal = readField('.item-qty');
        const hsCodeVal = readField('.item-hs-code');

        // Reconstruct part_received
        const partReceivedVal = `QTY ${qtyVal} PN ${partNumVal} ${descVal}`;

        updates.push({
            row_id: rec.row_id,
            row_hash: rec.row_hash,
            no_of_boxes: boxVals.no_of_boxes,
            customer_po: customerPoVal,
            outbound_date: orderDateVal,
            outbound_weight: boxVals.weight,
            outbound_l: boxVals.l,
            outbound_w: boxVals.w,
            outbound_h: boxVals.h,
            shipped_date: shippedDateVal,
            outbound_carrier: carrierVal,
            outbound_tracking: outboundTrackingVal,
            ship_to: shipToVal,
            line_num: lineNumVal,
            hs_code: hsCodeVal,
            part_received: partReceivedVal,
            customer_contact: customerContactVal
        });
    });

    fetch('/api/update-records', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json'
        },
        body: JSON.stringify({ updates })
    })
    .then(res => res.json())
    .then(data => {
        saveBtn.disabled = false;
        saveBtn.innerHTML = originalText;

        if (data.success) {
            showToast("Changes Saved", `Successfully updated ${updates.length} records in the Excel sheet.`, null, false);
            
            // Reload database to refresh table data
            loadDatabase();
        } else {
            showToast("Save Error", data.error || "Failed to save changes", null, true);
        }
    })
    .catch(err => {
        saveBtn.disabled = false;
        saveBtn.innerHTML = originalText;
        showToast("Server Error", "An error occurred while saving changes.", null, true);
        console.error("Save Changes Error:", err);
    });
}

function handleSendEmail(e) {
    if (!selectedRecord) {
        showToast("Error", "No record selected.", null, true);
        return;
    }
    
    // Auto-add any pending text typed in input Customer Email box
    if (inputCustomerEmail && inputCustomerEmail.value.trim().length > 0) {
        addCustomerEmail(inputCustomerEmail.value);
        inputCustomerEmail.value = '';
    }
    
    if (customerEmails.length === 0) {
        showToast("Validation Error", "Please enter at least one customer email address.", null, true);
        if (inputCustomerEmail) inputCustomerEmail.focus();
        return;
    }
    
    btnSendEmail.disabled = true;
    const originalContent = btnSendEmail.innerHTML;
    btnSendEmail.innerHTML = `<span class="btn-icon">⏳</span> Sending...`;
    
    const customerPoVal = inputCustomerPo.value.trim();
    const orderDateVal = inputOrderDate.value.trim();
    const shipToVal = txtShipTo.value.trim();
    const shippedDateVal = inputShippedDate.value.trim();
    const carrierVal = getEffectiveCarrierValue();
    const outboundTrackingVal = inputOutboundTracking ? inputOutboundTracking.value.trim() : '';

    const boxVals = getBoxInputsValues('shipping');

    const cards = document.querySelectorAll('#items-container .item-edit-card');
    let partReceivedVal = selectedRecord.part_received;
    if (cards.length > 0) {
        const lines = [];
        cards.forEach(card => {
            // Accounting-role cards omit some of these inputs; read defensively
            // so a missing field cannot throw and abort the whole send.
            const qtyEl = card.querySelector('.item-qty');
            const partNumEl = card.querySelector('.item-part-num');
            const descEl = card.querySelector('.item-part-desc');
            if (!qtyEl && !partNumEl && !descEl) return;
            const qtyVal = qtyEl ? qtyEl.value.trim() : '';
            const partNumVal = partNumEl ? partNumEl.value.trim() : '';
            const descVal = descEl ? descEl.value.trim() : '';
            lines.push(`QTY ${qtyVal} PN ${partNumVal} ${descVal}`);
        });
        partReceivedVal = lines.join('\n');
    }
    
    const recordPayload = {
        ...selectedRecord,
        customer_po: customerPoVal,
        outbound_date: orderDateVal,
        no_of_boxes: boxVals.no_of_boxes,
        outbound_weight: boxVals.weight,
        outbound_l: boxVals.l,
        outbound_w: boxVals.w,
        outbound_h: boxVals.h,
        boxes: boxVals.boxes,
        shipped_date: shippedDateVal,
        outbound_carrier: carrierVal,
        outbound_tracking: outboundTrackingVal,
        ship_to: shipToVal,
        part_received: partReceivedVal
    };
    
    fetch('/api/send-email', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json'
        },
        body: JSON.stringify({
            customer_emails: customerEmails,
            customer_email: customerEmails.join(', '),
            record: recordPayload
        })
    })
    .then(response => {
        if (!response.ok) {
            return response.json().then(err => { throw new Error(err.error || 'Server error'); });
        }
        return response.json();
    })
    .then(data => {
        if (data.warning) {
            showToast("Notice", data.warning, null, false);
        } else {
            showToast("Success", "Email sent successfully!", null, false);
        }
        btnSendEmail.disabled = false;
        btnSendEmail.innerHTML = originalContent;
    })
    .catch(err => {
        showToast("Error Sending Email", err.message, null, true);
        btnSendEmail.disabled = false;
        btnSendEmail.innerHTML = originalContent;
        console.error("Email Error:", err);
    });
}

let toastTimeout = null;

// Toast notification helper with 7-second timer bar
function showToast(title, body, files = null, isError = false, durationMs = 7000) {
    if (toastTimeout) {
        clearTimeout(toastTimeout);
        toastTimeout = null;
    }

    toastTitle.textContent = title;
    toastBody.textContent = body;
    
    const progressBar = document.getElementById('toast-progress-bar');
    if (progressBar) {
        progressBar.style.transition = 'none';
        progressBar.style.width = '100%';
    }
    
    if (isError) {
        toast.style.borderColor = "#ef4444";
        toastIcon.textContent = "❌";
        toastIcon.style.color = "#ef4444";
        if (progressBar) progressBar.style.background = "#ef4444";
        toastLinks.classList.add('hidden');
    } else {
        toast.style.borderColor = "var(--accent-success)";
        toastIcon.textContent = "✔️";
        toastIcon.style.color = "var(--accent-success)";
        if (progressBar) progressBar.style.background = "var(--accent-success)";
        
        if (files) {
            toastLinks.classList.remove('hidden');
            
            // Set up clicks to open files locally using backend utility
            setupFileOpenLink('link-ps', files.printing_slip.path);
            setupFileOpenLink('link-ci', files.commercial_invoice.path);
            setupFileOpenLink('link-label', files.part_labels.path);
        } else {
            toastLinks.classList.add('hidden');
        }
    }
    
    toast.classList.remove('hidden');
    
    if (progressBar) {
        void progressBar.offsetWidth; // Force reflow for linear transition restart
        progressBar.style.transition = `width ${durationMs}ms linear`;
        progressBar.style.width = '0%';
    }
    
    toastTimeout = setTimeout(closeToast, durationMs);
}

function setupFileOpenLink(elementId, filepath) {
    const btn = document.getElementById(elementId);
    const newBtn = btn.cloneNode(true);
    btn.parentNode.replaceChild(newBtn, btn);
    
    newBtn.addEventListener('click', () => {
        openFileLocally(filepath);
    });
}

function openFileLocally(filepath) {
    fetch(`/api/open-file?path=${encodeURIComponent(filepath)}`)
        .then(res => res.json())
        .then(data => {
            if (!data.success) console.error("Could not open file:", data.error);
        })
        .catch(err => console.error("Error opening file:", err));
}

// --- Linked capture rendering ----------------------------------------------
// Used both by the per-item card list and the record-level list, so a newly
// linked image renders identically wherever it appears.

function buildLinkedImageRow(img) {
    const row = document.createElement('div');
    row.style.display = 'flex';
    row.style.alignItems = 'center';
    row.style.justifyContent = 'space-between';
    row.style.padding = '4px 8px';
    row.style.background = 'rgba(255, 255, 255, 0.05)';
    row.style.borderRadius = '4px';
    row.style.fontSize = '12px';

    const nameSpan = document.createElement('span');
    nameSpan.textContent = `\u{1F4F7} ${img.name}`;
    nameSpan.style.cursor = 'pointer';
    nameSpan.style.textDecoration = 'underline';
    nameSpan.style.flexGrow = '1';
    nameSpan.style.marginRight = '8px';
    nameSpan.style.whiteSpace = 'nowrap';
    nameSpan.style.overflow = 'hidden';
    nameSpan.style.textOverflow = 'ellipsis';
    nameSpan.addEventListener('click', () => openFileLocally(img.path));

    const openBtn = document.createElement('button');
    openBtn.type = 'button';
    openBtn.textContent = 'Open';
    openBtn.style.padding = '2px 6px';
    openBtn.style.fontSize = '10px';
    openBtn.style.background = 'var(--primary-color)';
    openBtn.style.border = 'none';
    openBtn.style.borderRadius = '4px';
    openBtn.style.color = '#fff';
    openBtn.style.cursor = 'pointer';
    openBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        openFileLocally(img.path);
    });

    row.appendChild(nameSpan);
    row.appendChild(openBtn);
    return row;
}

/** Fill one item card's linked-images list and show or hide its container. */
function renderItemCardCaptures(card, captures) {
    if (!card) return;
    const list = card.querySelector('.item-linked-images-list');
    const container = card.querySelector('.item-linked-images-container');
    if (!list) return;
    list.innerHTML = '';
    (captures || []).forEach(img => list.appendChild(buildLinkedImageRow(img)));
    if (container) {
        container.classList.toggle('hidden', !(captures && captures.length > 0));
    }
}

function renderLinkedImages(record) {
    const container = document.getElementById('linked-images-container');
    const list = document.getElementById('linked-images-list');
    if (!container || !list) return;

    list.innerHTML = '';
    const captures = (record && record.captures) || [];
    captures.forEach(img => list.appendChild(buildLinkedImageRow(img)));
    container.classList.toggle('hidden', captures.length === 0);
}

// Fetch generated documents list and render matching files for selected record
function loadGeneratedFiles(record = null) {
    if (!record) {
        docsList.innerHTML = `<li class="empty-list-msg">No documents generated yet.</li>`;
        return Promise.resolve();
    }
    
    const customerPoVal = inputCustomerPo.value.trim();
    const rmsPoVal = (record.rms_po || '').trim();
    
    const cleanPo = customerPoVal.replace(/[^a-zA-Z0-9\-_]/g, '');
    const cleanRms = rmsPoVal.replace(/[^a-zA-Z0-9\-_]/g, '');
    const suffix = `_${cleanPo}_${cleanRms}`;
    
    return fetch('/api/generated-files')
        .then(res => res.json())
        .then(files => {
            if (!files || files.length === 0) {
                docsList.innerHTML = `<li class="empty-list-msg">No documents generated yet.</li>`;
                return;
            }
            
            // Filter files that match current generation suffix
            const matchingFiles = files.filter(file => {
                const name = file.name;
                return name.includes(suffix) && 
                       (name.startsWith('PS_') || name.startsWith('CI_') || name.startsWith('Label_'));
            });
            
            if (matchingFiles.length === 0) {
                docsList.innerHTML = `<li class="empty-list-msg">No documents generated yet.</li>`;
                return;
            }
            
            docsList.innerHTML = '';
            matchingFiles.forEach(file => {
                const li = document.createElement('li');
                li.className = 'doc-item';
                
                // Icon based on type
                let icon = '📄';
                if (file.name.endsWith('.pdf')) {
                    icon = '📄';
                } else if (file.name.endsWith('.docx')) {
                    icon = '📝';
                }
                
                const sizeKB = (file.size / 1024).toFixed(1);
                
                li.innerHTML = `
                    <div class="doc-info">
                        <span class="doc-icon">${icon}</span>
                        <div>
                            <div class="doc-name" title="${escapeAttr(file.name)}">${file.name}</div>
                            <div class="doc-size">${sizeKB} KB</div>
                        </div>
                    </div>
                    <div class="doc-meta">
                        <span class="btn-doc-open" style="color: var(--primary-color); font-weight: 600; font-size: 12px;">Open ↗</span>
                    </div>
                `;
                
                li.addEventListener('click', () => {
                    openFileLocally(file.path);
                });
                
                docsList.appendChild(li);
            });
        })
        .catch(err => {
            console.error("Error loading generated files:", err);
            docsList.innerHTML = `<li class="empty-list-msg">Error loading generated documents.</li>`;
        });
}

function openOutputsFolder() {
    fetch('/api/open-outputs-folder')
        .then(res => res.json())
        .then(data => {
            if (!data.success) console.error("Could not open folder:", data.error);
        });
}

function closeToast() {
    if (toastTimeout) {
        clearTimeout(toastTimeout);
        toastTimeout = null;
    }
    if (toast) {
        toast.classList.add('hidden');
    }
}

function triggerFilePicker() {
    const originalFilenameText = dbFilename.textContent;
    dbFilename.textContent = "Selecting file...";
    const recDbFilename = document.getElementById('receiving-db-filename');
    if (recDbFilename) recDbFilename.textContent = "Selecting file...";

    fetch('/api/pick-file', { method: 'POST' })
    .then(res => res.json())
    .then(data => {
        if (data.success) {
            showToast("Database Selected", `Loaded: ${data.filename}`, null, false);
            loadDatabase();
        } else {
            // Restore text if cancelled or errored
            dbFilename.textContent = originalFilenameText;
            if (recDbFilename) recDbFilename.textContent = originalFilenameText;
            
            if (data.error) {
                showToast("Error", data.error, null, true);
            }
        }
    })
    .catch(err => {
        dbFilename.textContent = originalFilenameText;
        if (recDbFilename) recDbFilename.textContent = originalFilenameText;
        console.error("File pick error:", err);
        showToast("Error", "Could not trigger file picker.", null, true);
    });
}

// File Upload Handler
function handleFileUpload(e) {
    const file = e.target.files[0];
    if (!file) return;
    
    // Update filename text to show loading progress
    dbFilename.textContent = `Uploading ${file.name}...`;
    const recDbFilename = document.getElementById('receiving-db-filename');
    if (recDbFilename) recDbFilename.textContent = `Uploading ${file.name}...`;
    recordsCount.textContent = "Uploading...";
    
    const formData = new FormData();
    formData.append('file', file);
    
    fetch('/api/upload-database', {
        method: 'POST',
        body: formData
    })
    .then(res => res.json())
    .then(data => {
        // Clear both file input values
        dbFileInput.value = '';
        if (receivingDbFileInput) receivingDbFileInput.value = '';
        
        if (data.success) {
            dbFilename.textContent = data.filename;
            if (recDbFilename) recDbFilename.textContent = data.filename;
            
            if (data.type === 'excel') {
                sheetSelect.innerHTML = '';
                if (receivingSheetSelect) receivingSheetSelect.innerHTML = '';
                
                data.sheets.forEach(sheet => {
                    const opt1 = document.createElement('option');
                    opt1.value = sheet;
                    opt1.textContent = sheet;
                    if (sheet === data.selected_sheet) {
                        opt1.selected = true;
                    }
                    sheetSelect.appendChild(opt1);
                    
                    if (receivingSheetSelect) {
                        const opt2 = document.createElement('option');
                        opt2.value = sheet;
                        opt2.textContent = sheet;
                        if (sheet === data.selected_sheet) {
                            opt2.selected = true;
                        }
                        receivingSheetSelect.appendChild(opt2);
                    }
                });
                if (headerRowInput) headerRowInput.value = data.header_row || 1;
                if (receivingHeaderRowInput) receivingHeaderRowInput.value = data.header_row || 1;
                
                if (excelActionsRow) excelActionsRow.classList.remove('hidden');
                if (receivingExcelActionsRow) receivingExcelActionsRow.classList.remove('hidden');
            } else {
                if (excelActionsRow) excelActionsRow.classList.add('hidden');
                if (receivingExcelActionsRow) receivingExcelActionsRow.classList.add('hidden');
                
                sheetSelect.innerHTML = '<option value="">Select Sheet...</option>';
                if (receivingSheetSelect) receivingSheetSelect.innerHTML = '<option value="">Select Sheet...</option>';
                
                if (headerRowInput) headerRowInput.value = 1;
                if (receivingHeaderRowInput) receivingHeaderRowInput.value = 1;
            }
            
            setRecords(data.records);
            currentPage = 1;
            recordsCount.textContent = `${records.length} records loaded`;
            
            // Clear selections
            selectedRecord = null;
            emptyState.classList.remove('hidden');
            editorContent.classList.add('hidden');
            
            // Reset search input
            searchInput.value = '';
            
            // Reset receiving selection
            selectedReceivingRowIds.clear();
            activeReceivingRecords = [];
            receivingReports = {};
            uploadedPhotoName = '';
            const recEmptyState = document.getElementById('receiving-empty-state');
            const recEditorContent = document.getElementById('receiving-editor-content');
            if (recEmptyState) recEmptyState.classList.remove('hidden');
            if (recEditorContent) recEditorContent.classList.add('hidden');
            
            renderTable();
            renderReceivingTable();
            showToast("Database Loaded", `Successfully loaded database file "${data.filename}".`, null, false);
        } else {
            showToast("Upload Error", data.error || "Failed to upload file", null, true);
            loadDatabase(); // Restore state
        }
    })
    .catch(err => {
        console.error("Upload error:", err);
        showToast("Server Error", "An error occurred while uploading the file.", null, true);
        loadDatabase(); // Restore state
    });
}

// Sheet Change Handler
function handleSheetChange(e) {
    const selectedSheet = e.target.value;
    if (!selectedSheet) return;
    
    recordsCount.textContent = "Loading sheet...";
    
    // Read header row value from whichever input is active
    const headerRowVal = (receivingHeaderRowInput && e.target === receivingHeaderRowInput) ? 
        (receivingHeaderRowInput.value || 1) : 
        (headerRowInput ? (headerRowInput.value || 1) : 1);
    
    fetch('/api/load-sheet', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json'
        },
        body: JSON.stringify({ 
            sheet_name: selectedSheet,
            header_row: headerRowVal
        })
    })
    .then(res => res.json())
    .then(data => {
        if (data.success) {
            setRecords(data.records);
            currentPage = 1;
            recordsCount.textContent = `${records.length} records loaded`;
            
            // Sync selected sheet value on both dropdowns
            sheetSelect.value = selectedSheet;
            if (receivingSheetSelect) receivingSheetSelect.value = selectedSheet;
            
            // Clear selections
            selectedRecord = null;
            emptyState.classList.remove('hidden');
            editorContent.classList.add('hidden');
            
            // Reset search input
            searchInput.value = '';
            
            // Reset receiving selection
            selectedReceivingRowIds.clear();
            activeReceivingRecords = [];
            receivingReports = {};
            uploadedPhotoName = '';
            const recEmptyState = document.getElementById('receiving-empty-state');
            const recEditorContent = document.getElementById('receiving-editor-content');
            if (recEmptyState) recEmptyState.classList.remove('hidden');
            if (recEditorContent) recEditorContent.classList.add('hidden');
            
            renderTable();
            renderReceivingTable();
            showToast("Sheet Loaded", `Successfully loaded sheet "${selectedSheet}".`, null, false);
        } else {
            showToast("Load Error", data.error || "Failed to load sheet", null, true);
            loadDatabase(); // Restore state
        }
    })
    .catch(err => {
        console.error("Sheet change error:", err);
        showToast("Server Error", "An error occurred while loading the sheet.", null, true);
        loadDatabase(); // Restore state
    });
}

// Header Row Change Handler
function handleHeaderRowChange(e) {
    let inputEl = headerRowInput;
    if (e && e.target) {
        inputEl = e.target;
    }
    const headerRowVal = parseInt(inputEl.value, 10);
    if (isNaN(headerRowVal) || headerRowVal < 1) {
        showToast("Invalid Input", "Header row must be a positive number.", null, true);
        return;
    }
    
    const selectedSheet = (inputEl === receivingHeaderRowInput) ? 
        (receivingSheetSelect.value) : 
        (sheetSelect.value);
        
    recordsCount.textContent = "Updating header row...";
    
    fetch('/api/load-sheet', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json'
        },
        body: JSON.stringify({ 
            sheet_name: selectedSheet,
            header_row: headerRowVal
        })
    })
    .then(res => res.json())
    .then(data => {
        if (data.success) {
            setRecords(data.records);
            currentPage = 1;
            recordsCount.textContent = `${records.length} records loaded`;
            
            // Sync values to both header inputs
            headerRowInput.value = data.header_row;
            if (receivingHeaderRowInput) receivingHeaderRowInput.value = data.header_row;
            
            // Also sync sheet select values if needed
            sheetSelect.value = selectedSheet;
            if (receivingSheetSelect) receivingSheetSelect.value = selectedSheet;
            
            // Clear selections
            selectedRecord = null;
            emptyState.classList.remove('hidden');
            editorContent.classList.add('hidden');
            
            // Reset search input
            searchInput.value = '';
            
            // Reset receiving selection
            selectedReceivingRowIds.clear();
            activeReceivingRecords = [];
            receivingReports = {};
            uploadedPhotoName = '';
            const recEmptyState = document.getElementById('receiving-empty-state');
            const recEditorContent = document.getElementById('receiving-editor-content');
            if (recEmptyState) recEmptyState.classList.remove('hidden');
            if (recEditorContent) recEditorContent.classList.add('hidden');
            
            renderTable();
            renderReceivingTable();
            showToast("Header Row Applied", `Successfully loaded records starting from row ${data.header_row}.`, null, false);
        } else {
            showToast("Load Error", data.error || "Failed to apply header row", null, true);
            loadDatabase(); // Restore state
        }
    })
    .catch(err => {
        console.error("Header row change error:", err);
        showToast("Server Error", "An error occurred while changing the header row.", null, true);
        loadDatabase(); // Restore state
    });
}

// Dynamic Requested Items Row Management
function renderOeItemRow(lineNum, data = {}) {
    const custVal = (document.getElementById('oe-customer')?.value || '').trim().toUpperCase();
    const isJords = custVal.includes('JORD');
    const hsValue = data.hs_code || '';

    const tr = document.createElement('tr');
    tr.className = 'oe-item-row';
    tr.setAttribute('data-line', lineNum);
    
    tr.innerHTML = `
        <td class="item-line-num" style="text-align: center; font-weight: 600; color: var(--primary-color);">${lineNum}</td>
        <td><input type="text" class="oe-item-rms-po" value="${escapeAttr(data.rms_po || '')}" placeholder="e.g. 9679"></td>
        <td><input type="text" class="oe-item-vendor-po" value="${escapeAttr(data.vendor_po || '')}" placeholder="Vendor P.O."></td>
        <td><input type="text" class="oe-item-rms-order-date" value="${escapeAttr(data.rms_order_date || '')}" placeholder="MM/DD/YYYY"></td>
        <td><input type="text" class="oe-item-rms-need-by-date" value="${escapeAttr(data.rms_need_by_date || '')}" placeholder="MM/DD/YYYY"></td>
        <td><input type="text" class="item-part-no" value="${escapeAttr(data.part_no || '')}" placeholder="—"></td>
        <td><input type="text" class="item-desc" value="${escapeAttr(data.desc || '')}" placeholder="—"></td>
        <td><input type="number" class="item-qty" value="${escapeAttr(data.qty || '1')}" min="1" style="text-align: center;"></td>
        <td class="oe-hs-code-col ${isJords ? '' : 'hidden'}"><input type="text" class="item-hs-code" value="${escapeAttr(hsValue)}" placeholder="HS Code"></td>
        <td><input type="text" class="item-manufacturer" value="${escapeAttr(data.manufacturer || '')}" placeholder="Manufacturer"></td>
        <td><input type="text" class="item-vendor" value="${escapeAttr(data.vendor || '')}" placeholder="Vendor"></td>
        <td><input type="text" class="item-notes" value="${escapeAttr(data.notes || '')}" placeholder="—"></td>
        <td style="text-align: center;">
            <button type="button" class="btn-remove-oe-item" title="Remove item" style="background: none; border: none; color: #ef4444; cursor: pointer; font-size: 16px; padding: 4px;">✕</button>
        </td>
    `;
    
    tr.querySelector('.btn-remove-oe-item').addEventListener('click', () => {
        removeOeItemRow(tr);
    });
    
    return tr;
}

function addOeItemRow(data = {}) {
    const tbody = document.getElementById('oe-items-tbody');
    if (!tbody) return;
    const currentRows = tbody.querySelectorAll('.oe-item-row');
    const lineNum = currentRows.length + 1;
    // Carry the previous line's RMS P.O. and dates forward: most orders put
    // several lines on one RMS P.O., and retyping it each time invites typos.
    if (currentRows.length > 0) {
        const prev = currentRows[currentRows.length - 1];
        const carry = (sel, key) => {
            if (data[key] === undefined) {
                const el = prev.querySelector(sel);
                if (el && el.value.trim()) data[key] = el.value.trim();
            }
        };
        carry('.oe-item-rms-po', 'rms_po');
        carry('.oe-item-rms-order-date', 'rms_order_date');
        carry('.oe-item-rms-need-by-date', 'rms_need_by_date');
    } else if (data.rms_order_date === undefined) {
        data.rms_order_date = getFormattedToday();
    }
    const rowEl = renderOeItemRow(lineNum, data);
    tbody.appendChild(rowEl);
    reindexOeItems();
}

function removeOeItemRow(trEl) {
    const tbody = document.getElementById('oe-items-tbody');
    if (!tbody) return;
    const rows = tbody.querySelectorAll('.oe-item-row');
    if (rows.length <= 1) {
        showToast("Notice", "An order must have at least one requested item.", null, true);
        return;
    }
    trEl.remove();
    reindexOeItems();
}

function reindexOeItems() {
    const tbody = document.getElementById('oe-items-tbody');
    if (!tbody) return;
    const rows = tbody.querySelectorAll('.oe-item-row');
    rows.forEach((row, idx) => {
        const lineNum = idx + 1;
        row.setAttribute('data-line', lineNum);
        const lineTd = row.querySelector('.item-line-num');
        if (lineTd) lineTd.textContent = lineNum;
    });
}

function resetOeItemsTable() {
    const tbody = document.getElementById('oe-items-tbody');
    if (!tbody) return;
    tbody.innerHTML = '';
    addOeItemRow();
}

let globalCustomersData = {};
let previousSelectedCustomer = '';
let previousSelectedShipTo = '';
let previousSelectedContact = '';

function loadCustomersData(selectCustName = null, selectAddr = null, selectContact = null) {
    fetch('/api/customers-data')
        .then(res => res.json())
        .then(data => {
            if (data.success) {
                globalCustomersData = data.customers || {};
                populateCustomerDropdown(selectCustName, selectAddr, selectContact);
            }
        })
        .catch(err => {
            console.error("Error loading customers data:", err);
        });
}

function populateCustomerDropdown(selectCustName = null, selectAddr = null, selectContact = null) {
    const oeCustomer = document.getElementById('oe-customer');
    if (!oeCustomer) return;

    const currentVal = selectCustName || oeCustomer.value;
    oeCustomer.innerHTML = '';

    const defaultOpt = document.createElement('option');
    defaultOpt.value = '';
    defaultOpt.textContent = 'Select Customer...';
    oeCustomer.appendChild(defaultOpt);

    const custNames = Object.keys(globalCustomersData).sort((a, b) => a.localeCompare(b));
    custNames.forEach(name => {
        const opt = document.createElement('option');
        opt.value = name;
        opt.textContent = name;
        oeCustomer.appendChild(opt);
    });

    const addNewOpt = document.createElement('option');
    addNewOpt.value = '__ADD_NEW__';
    addNewOpt.textContent = '+ Add New';
    addNewOpt.style.fontWeight = 'bold';
    addNewOpt.style.color = 'var(--primary-color, #6366f1)';
    oeCustomer.appendChild(addNewOpt);

    if (currentVal && custNames.includes(currentVal)) {
        oeCustomer.value = currentVal;
    } else {
        oeCustomer.value = '';
    }

    updateCustomerDetailsDropdowns(selectAddr, selectContact);
}

function updateCustomerDetailsDropdowns(selectAddr = null, selectContact = null) {
    const oeCustomer = document.getElementById('oe-customer');
    const oeShipTo = document.getElementById('oe-ship-to');
    const oeContact = document.getElementById('oe-customer-contact');

    if (!oeCustomer) return;
    const custName = oeCustomer.value;

    if (custName === '__ADD_NEW__') {
        openAddCustomerModal();
        return;
    }

    const custData = globalCustomersData[custName] || { addresses: [], contacts: [] };

    // Populate Ship To Address dropdown
    if (oeShipTo) {
        const currentAddrVal = selectAddr || oeShipTo.value;
        oeShipTo.innerHTML = '';

        const defAddrOpt = document.createElement('option');
        defAddrOpt.value = '';
        defAddrOpt.textContent = 'Select Ship To Address...';
        oeShipTo.appendChild(defAddrOpt);

        (custData.addresses || []).forEach(addr => {
            const opt = document.createElement('option');
            opt.value = addr;
            opt.textContent = addr.length > 80 ? addr.substring(0, 80) + '...' : addr;
            opt.title = addr;
            oeShipTo.appendChild(opt);
        });

        const addNewAddrOpt = document.createElement('option');
        addNewAddrOpt.value = '__ADD_NEW__';
        addNewAddrOpt.textContent = '+ Add New';
        addNewAddrOpt.style.fontWeight = 'bold';
        addNewAddrOpt.style.color = 'var(--primary-color, #6366f1)';
        oeShipTo.appendChild(addNewAddrOpt);

        if (currentAddrVal) {
            let found = false;
            for (let i = 0; i < oeShipTo.options.length; i++) {
                if (oeShipTo.options[i].value === currentAddrVal) {
                    oeShipTo.value = currentAddrVal;
                    found = true;
                    break;
                }
            }
            if (!found) {
                const newOpt = document.createElement('option');
                newOpt.value = currentAddrVal;
                newOpt.textContent = currentAddrVal.length > 80 ? currentAddrVal.substring(0, 80) + '...' : currentAddrVal;
                newOpt.title = currentAddrVal;
                oeShipTo.insertBefore(newOpt, addNewAddrOpt);
                oeShipTo.value = currentAddrVal;
            }
        } else if (custData.addresses && custData.addresses.length > 0) {
            oeShipTo.value = custData.addresses[0];
        } else {
            oeShipTo.value = '';
        }
    }

    // Populate Customer Contact dropdown
    if (oeContact) {
        const currentContactVal = selectContact || oeContact.value;
        oeContact.innerHTML = '';

        const defContactOpt = document.createElement('option');
        defContactOpt.value = '';
        defContactOpt.textContent = 'Select Customer Contact...';
        oeContact.appendChild(defContactOpt);

        (custData.contacts || []).forEach(ct => {
            const opt = document.createElement('option');
            opt.value = ct;
            opt.textContent = ct;
            oeContact.appendChild(opt);
        });

        const addNewContactOpt = document.createElement('option');
        addNewContactOpt.value = '__ADD_NEW__';
        addNewContactOpt.textContent = '+ Add New';
        addNewContactOpt.style.fontWeight = 'bold';
        addNewContactOpt.style.color = 'var(--primary-color, #6366f1)';
        oeContact.appendChild(addNewContactOpt);

        if (currentContactVal) {
            let found = false;
            for (let i = 0; i < oeContact.options.length; i++) {
                if (oeContact.options[i].value === currentContactVal) {
                    oeContact.value = currentContactVal;
                    found = true;
                    break;
                }
            }
            if (!found) {
                const newOpt = document.createElement('option');
                newOpt.value = currentContactVal;
                newOpt.textContent = currentContactVal;
                oeContact.insertBefore(newOpt, addNewContactOpt);
                oeContact.value = currentContactVal;
            }
        } else if (custData.contacts && custData.contacts.length > 0) {
            oeContact.value = custData.contacts[0];
        } else {
            oeContact.value = '';
        }
    }

    toggleOeHsCodeVisibility();
}

let currentModalSourceField = 'customer';

function openAddCustomerModal(sourceField = 'customer') {
    currentModalSourceField = sourceField;
    const modal = document.getElementById('add-customer-modal');
    if (!modal) return;

    const oeCustomer = document.getElementById('oe-customer');
    const oeShipTo = document.getElementById('oe-ship-to');
    const oeContact = document.getElementById('oe-customer-contact');

    if (oeCustomer && oeCustomer.value !== '__ADD_NEW__') {
        previousSelectedCustomer = oeCustomer.value;
    }
    if (oeShipTo && oeShipTo.value !== '__ADD_NEW__') {
        previousSelectedShipTo = oeShipTo.value;
    }
    if (oeContact && oeContact.value !== '__ADD_NEW__') {
        previousSelectedContact = oeContact.value;
    }

    const titleEl = document.getElementById('add-customer-modal-title');
    const selectNameEl = document.getElementById('new-customer-name-select');
    const textNameEl = document.getElementById('new-customer-name-text');
    const addrGroup = document.getElementById('modal-address-group');
    const contactGroup = document.getElementById('modal-contact-group');
    const inputAddr = document.getElementById('new-customer-address');
    const inputContact = document.getElementById('new-customer-contact');

    if (inputAddr) inputAddr.value = '';
    if (inputContact) inputContact.value = '';
    if (textNameEl) textNameEl.value = '';

    // Populate Customer Name select options
    if (selectNameEl) {
        selectNameEl.innerHTML = '';

        const optTypeNew = document.createElement('option');
        optTypeNew.value = '__TYPE_NEW__';
        optTypeNew.textContent = '+ Enter Brand New Customer Name...';
        selectNameEl.appendChild(optTypeNew);

        const custNames = Object.keys(globalCustomersData).sort((a, b) => a.localeCompare(b));
        custNames.forEach(name => {
            const opt = document.createElement('option');
            opt.value = name;
            opt.textContent = name;
            selectNameEl.appendChild(opt);
        });

        selectNameEl.onchange = () => {
            if (selectNameEl.value === '__TYPE_NEW__') {
                if (textNameEl) {
                    textNameEl.classList.remove('hidden');
                    textNameEl.focus();
                }
            } else {
                if (textNameEl) textNameEl.classList.add('hidden');
            }
        };
    }

    const isCustomerSelected = Boolean(previousSelectedCustomer && previousSelectedCustomer.trim() !== '');

    if (sourceField === 'contact' && isCustomerSelected) {
        if (titleEl) titleEl.textContent = '➕ Add Customer Contact';
        if (selectNameEl) {
            selectNameEl.value = previousSelectedCustomer;
            if (textNameEl) textNameEl.classList.add('hidden');
        }
        if (addrGroup) addrGroup.classList.add('hidden');
        if (contactGroup) contactGroup.classList.remove('hidden');
    } else if (sourceField === 'address' && isCustomerSelected) {
        if (titleEl) titleEl.textContent = '➕ Add Ship To Address';
        if (selectNameEl) {
            selectNameEl.value = previousSelectedCustomer;
            if (textNameEl) textNameEl.classList.add('hidden');
        }
        if (addrGroup) addrGroup.classList.remove('hidden');
        if (contactGroup) contactGroup.classList.add('hidden');
    } else {
        // sourceField === 'customer' or no customer selected yet
        if (titleEl) titleEl.textContent = '➕ Add New Customer Details';
        if (selectNameEl) {
            if (isCustomerSelected) {
                selectNameEl.value = previousSelectedCustomer;
                if (textNameEl) textNameEl.classList.add('hidden');
            } else {
                selectNameEl.value = '__TYPE_NEW__';
                if (textNameEl) textNameEl.classList.remove('hidden');
            }
        }
        if (addrGroup) addrGroup.classList.remove('hidden');
        if (contactGroup) contactGroup.classList.remove('hidden');
    }

    modal.classList.remove('hidden');
}

function closeAddCustomerModal() {
    const modal = document.getElementById('add-customer-modal');
    if (modal) modal.classList.add('hidden');

    const oeCustomer = document.getElementById('oe-customer');
    const oeShipTo = document.getElementById('oe-ship-to');
    const oeContact = document.getElementById('oe-customer-contact');

    if (oeCustomer && oeCustomer.value === '__ADD_NEW__') {
        oeCustomer.value = previousSelectedCustomer || '';
        updateCustomerDetailsDropdowns();
    }
    if (oeShipTo && oeShipTo.value === '__ADD_NEW__') {
        oeShipTo.value = previousSelectedShipTo || '';
    }
    if (oeContact && oeContact.value === '__ADD_NEW__') {
        oeContact.value = previousSelectedContact || '';
    }
}

function handleSaveAddCustomer() {
    const selectNameEl = document.getElementById('new-customer-name-select');
    const textNameEl = document.getElementById('new-customer-name-text');
    const inputAddr = document.getElementById('new-customer-address');
    const inputContact = document.getElementById('new-customer-contact');

    const addrGroup = document.getElementById('modal-address-group');
    const contactGroup = document.getElementById('modal-contact-group');

    let nameVal = '';
    if (selectNameEl && selectNameEl.value !== '__TYPE_NEW__') {
        nameVal = selectNameEl.value.trim();
    } else if (textNameEl) {
        nameVal = textNameEl.value.trim();
    }

    let addrVal = '';
    if (addrGroup && !addrGroup.classList.contains('hidden') && inputAddr) {
        addrVal = inputAddr.value.trim();
    }

    let contactVal = '';
    if (contactGroup && !contactGroup.classList.contains('hidden') && inputContact) {
        contactVal = inputContact.value.trim();
    }

    if (!nameVal) {
        showToast("Validation Error", "Customer Name is required.", null, true);
        return;
    }

    fetch('/api/add-customer-data', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
            customer: nameVal,
            address: addrVal,
            contact: contactVal
        })
    })
    .then(res => res.json())
    .then(data => {
        if (data.success) {
            showToast("Customer Details Saved", data.message, null, false);
            const modal = document.getElementById('add-customer-modal');
            if (modal) modal.classList.add('hidden');
            globalCustomersData = data.customers || {};
            populateCustomerDropdown(
                nameVal,
                addrVal || previousSelectedShipTo,
                contactVal || previousSelectedContact
            );
        } else {
            showToast("Error", data.error || "Failed to save customer data", null, true);
        }
    })
    .catch(err => {
        console.error("Save Customer Error:", err);
        showToast("Server Error", "An error occurred while saving customer details.", null, true);
    });
}

function toggleOeHsCodeVisibility() {
    const custInput = document.getElementById('oe-customer');
    const custVal = (custInput ? custInput.value : '').trim().toUpperCase();
    const isJords = custVal.includes('JORD');

    // Toggle Table Header & Rows HS Code column
    const table = document.getElementById('oe-items-table');
    if (table) {
        const hsHeader = table.querySelector('thead .oe-hs-code-col');
        if (hsHeader) {
            if (isJords) {
                hsHeader.classList.remove('hidden');
            } else {
                hsHeader.classList.add('hidden');
            }
        }
        const rows = table.querySelectorAll('tbody .oe-item-row');
        rows.forEach(row => {
            const hsTd = row.querySelector('.oe-hs-code-col');
            if (hsTd) {
                if (isJords) {
                    hsTd.classList.remove('hidden');
                } else {
                    hsTd.classList.add('hidden');
                }
            }
        });
    }
}

// Order Entry Helper & Handlers
function handlePoPdfExtraction(file) {
    if (!file) return;
    if (!file.name.toLowerCase().endsWith('.pdf') && file.type !== 'application/pdf') {
        showToast("Invalid File", "Please select a valid PDF purchase order file.", null, true);
        return;
    }

    const btnExtract = document.getElementById('btn-extract-po-pdf');
    const originalBtnText = btnExtract ? btnExtract.innerHTML : '';
    if (btnExtract) {
        btnExtract.disabled = true;
        btnExtract.innerHTML = `<span class="btn-icon">⏳</span> Extracting...`;
    }

    showToast("Processing PO", "Extracting details from purchase order PDF...", null, false);

    const formData = new FormData();
    formData.append('file', file);

    fetch('/api/extract-po-pdf', {
        method: 'POST',
        body: formData
    })
    .then(res => {
        if (!res.ok) {
            return res.json().then(errData => {
                throw new Error(errData.error || `HTTP error ${res.status}`);
            });
        }
        return res.json();
    })
    .then(data => {
        if (!data.success) {
            throw new Error(data.error || "Failed to extract PO details.");
        }

        // 1. Update customers data map
        if (data.customers) {
            globalCustomersData = data.customers;
        }

        // 2. Select Customer
        let targetCust = data.customer || '';
        const custNames = Object.keys(globalCustomersData);
        if (targetCust && !custNames.includes(targetCust)) {
            const matchedKey = custNames.find(c => c.toLowerCase() === targetCust.toLowerCase() || (targetCust.toLowerCase() === 'jord' && c.toLowerCase().startsWith('jord')));
            if (matchedKey) targetCust = matchedKey;
        }
        populateCustomerDropdown(targetCust, data.ship_to, data.customer_contact);

        // 3. Customer PO
        const custPoInput = document.getElementById('oe-customer-po');
        if (custPoInput && data.customer_po) {
            custPoInput.value = data.customer_po;
        }

        // 4. Received Date (from order date)
        const recDateInput = document.getElementById('oe-outbound-date');
        if (recDateInput && data.received_date) {
            recDateInput.value = data.received_date;
        }

        // 5. Need by Date
        const needByInput = document.getElementById('oe-need-by-date');
        if (needByInput && data.need_by_date) {
            needByInput.value = data.need_by_date;
        }

        // 6. Notes
        const notesInput = document.getElementById('oe-outbound-notes');
        if (notesInput && data.notes) {
            notesInput.value = data.notes;
        }

        // 7. Line Items
        const tbody = document.getElementById('oe-items-tbody');
        if (tbody && Array.isArray(data.items) && data.items.length > 0) {
            tbody.innerHTML = '';
            data.items.forEach(item => {
                addOeItemRow(item);
            });
        }

        toggleOeHsCodeVisibility();

        let msg = `Extracted PO ${data.customer_po || ''} for ${data.customer || 'Customer'} (${data.items?.length || 0} item${data.items?.length === 1 ? '' : 's'}).`;
        if (data.contact_added) {
            msg += ` Added new contact: ${data.customer_contact}.`;
        }
        if (data.address_added) {
            msg += ` Added new ship-to address.`;
        }
        showToast("PO Extracted Successfully", msg, null, false);
    })
    .catch(err => {
        console.error("PO PDF extraction error:", err);
        showToast("Extraction Failed", err.message || "Failed to extract details from PDF.", null, true);
    })
    .finally(() => {
        if (btnExtract) {
            btnExtract.disabled = false;
            btnExtract.innerHTML = originalBtnText;
        }
        const fileInput = document.getElementById('oe-po-file-input');
        if (fileInput) fileInput.value = '';
    });
}

function prefillOrderEntryDefaults() {
    const inboundDateInput = document.getElementById('oe-inbound-date');
    const outboundDateInput = document.getElementById('oe-outbound-date');

    if (inboundDateInput && !inboundDateInput.value) {
        inboundDateInput.value = getFormattedToday();
    }
    if (outboundDateInput && !outboundDateInput.value) {
        outboundDateInput.value = getFormattedToday();
    }
    const tbody = document.getElementById('oe-items-tbody');
    if (tbody && tbody.querySelectorAll('.oe-item-row').length === 0) {
        resetOeItemsTable();
    }
    loadCustomersData();
    toggleOeHsCodeVisibility();
}

function handleOrderEntrySubmit(e) {
    e.preventDefault();
    
    const form = e.target;
    const saveBtn = document.getElementById('btn-save-order');
    const originalText = saveBtn.innerHTML;
    
    saveBtn.disabled = true;
    saveBtn.innerHTML = `<span class="btn-icon">⏳</span> Saving...`;
    
    const getOeVal = (id) => {
        const el = document.getElementById(id);
        return el ? el.value : '';
    };

    const custVal = (getOeVal('oe-customer') || '').trim().toUpperCase();
    const isJords = custVal.includes('JORD');

    const receivedDateVal = getOeVal('oe-outbound-date') || getFormattedToday();
    
    // Collect common order entry fields
    const commonOrderData = {
        inbound_date: getOeVal('oe-inbound-date') || receivedDateVal,
        // RMS P.O. now lives on each requested-item row, not on the form.
        rms_po: '',
        vendor: getOeVal('oe-vendor'),
        promise_date: getOeVal('oe-need-by-date') || getOeVal('oe-promise-date'),
        // Order Entry has a single Notes box now, in Customer Details, which is
        // read below as outbound_notes.
        inbound_notes: '',
        vendor_contact: getOeVal('oe-vendor-contact'),
        received_date: receivedDateVal,
        inbound_carrier: getOeVal('oe-inbound-carrier'),
        inbound_tracking: getOeVal('oe-inbound-tracking'),
        inbound_l: getOeVal('oe-inbound-l'),
        inbound_w: getOeVal('oe-inbound-w'),
        inbound_h: getOeVal('oe-inbound-h'),
        inbound_weight: getOeVal('oe-inbound-weight'),
        inbound_charges: getOeVal('oe-inbound-charges'),
        outbound_date: receivedDateVal,
        customer: getOeVal('oe-customer'),
        customer_po: getOeVal('oe-customer-po'),
        ship_to: getOeVal('oe-ship-to'),
        hs_code: '',
        shipped_date: getOeVal('oe-shipped-date'),
        invoice_status: '',
        outbound_l: getOeVal('oe-outbound-l'),
        outbound_w: getOeVal('oe-outbound-w'),
        outbound_h: getOeVal('oe-outbound-h'),
        outbound_weight: getOeVal('oe-outbound-weight'),
        outbound_carrier: getOeVal('oe-outbound-carrier'),
        outbound_tracking: getOeVal('oe-outbound-tracking'),
        crating_charges: getOeVal('oe-crating-charges'),
        shipping_charges: getOeVal('oe-shipping-charges'),
        customer_contact: getOeVal('oe-customer-contact'),
        outbound_notes: getOeVal('oe-outbound-notes'),
    };

    // Collect requested item rows & structured items for acknowledgement email
    const itemRows = document.querySelectorAll('#oe-items-tbody .oe-item-row');
    const items = [];
    const rawItemsForEmail = [];
    
    itemRows.forEach((row, idx) => {
        const lineNum = String(idx + 1);
        const itemRmsPo = row.querySelector('.oe-item-rms-po')?.value.trim() || '';
        const itemVendorPo = row.querySelector('.oe-item-vendor-po')?.value.trim() || '';
        const itemOrderDate = row.querySelector('.oe-item-rms-order-date')?.value.trim() || '';
        const itemNeedByDate = row.querySelector('.oe-item-rms-need-by-date')?.value.trim() || '';
        const partNo = row.querySelector('.item-part-no')?.value.trim() || '';
        const desc = row.querySelector('.item-desc')?.value.trim() || '';
        const qty = row.querySelector('.item-qty')?.value.trim() || '1';
        const itemHsCode = isJords ? (row.querySelector('.item-hs-code')?.value.trim() || '') : '';
        const manufacturer = row.querySelector('.item-manufacturer')?.value.trim() || '';
        const itemVendor = row.querySelector('.item-vendor')?.value.trim() || '';
        const notes = row.querySelector('.item-notes')?.value.trim() || '';
        
        let parts = [];
        if (qty) parts.push(`QTY ${qty}`);
        if (partNo) parts.push(`PN ${partNo}`);
        const descBits = [
            desc,
            manufacturer ? `MFR: ${manufacturer}` : '',
            itemVendor ? `VENDOR: ${itemVendor}` : '',
            notes ? `NOTES: ${notes}` : ''
        ].filter(Boolean);
        if (descBits.length > 0) parts.push(descBits.join(' '));
        
        const partReceivedVal = parts.join(' ').trim();
        
        items.push({
            line_num: lineNum,
            part_received: partReceivedVal,
            part_no: partNo,
            desc: desc,
            qty: qty,
            manufacturer: manufacturer,
            vendor: itemVendor,
            notes: notes,
            hs_code: itemHsCode,
            rms_po: itemRmsPo,
            vendor_po: itemVendorPo,
            rms_order_date: itemOrderDate,
            rms_need_by_date: itemNeedByDate
        });

        rawItemsForEmail.push({
            line_num: lineNum,
            rms_po: itemRmsPo,
            vendor_po: itemVendorPo,
            part_no: partNo,
            desc: desc,
            qty: qty,
            hs_code: itemHsCode,
            manufacturer: manufacturer,
            vendor: itemVendor,
            notes: notes
        });
    });

    if (isJords && items.length > 0) {
        commonOrderData.hs_code = items[0].hs_code || '';
    }

    // RMS P.O. used to be a required field on the form. It is now per line, so
    // check every row rather than silently writing rows with no RMS P.O.
    const missingRmsPo = items
        .map((it, i) => (it.rms_po ? null : i + 1))
        .filter(Boolean);
    if (missingRmsPo.length > 0) {
        saveBtn.disabled = false;
        saveBtn.innerHTML = originalText;
        document.querySelectorAll('#oe-items-tbody .oe-item-row').forEach((row, i) => {
            const el = row.querySelector('.oe-item-rms-po');
            if (el) el.classList.toggle('input-error', !items[i] || !items[i].rms_po);
        });
        const which = missingRmsPo.join(', ');
        showToast(
            'RMS P.O. Required',
            `Enter an RMS P.O. for ${missingRmsPo.length > 1 ? 'lines' : 'line'} ${which} before saving.`,
            null, true);
        const firstBad = document.querySelector('#oe-items-tbody .oe-item-rms-po.input-error');
        if (firstBad) { firstBad.scrollIntoView({ behavior: 'smooth', block: 'center' }); firstBad.focus(); }
        return;
    }
    document.querySelectorAll('#oe-items-tbody .oe-item-rms-po')
        .forEach(el => el.classList.remove('input-error'));

    const payload = {
        ...commonOrderData,
        items: items.length > 0 ? items : [{ line_num: '1', part_received: '' }]
    };
    
    fetch('/api/save-order', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json'
        },
        body: JSON.stringify(payload)
    })
    .then(res => res.json())
    .then(data => {
        saveBtn.disabled = false;
        saveBtn.innerHTML = originalText;
        
        if (data.success) {
            showToast("Order Saved", "New order added to the database successfully!", null, false);
            
            // Send acknowledgement email if Customer Contact email is provided
            const customerEmail = commonOrderData.customer_contact.trim();
            if (customerEmail) {
                fetch('/api/send-email', {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json'
                    },
                    body: JSON.stringify({
                        email_type: 'acknowledgement',
                        customer_emails: customerEmail,
                        customer: commonOrderData.customer,
                        customer_po: commonOrderData.customer_po,
                        hs_code: commonOrderData.hs_code,
                        received_date: commonOrderData.received_date || commonOrderData.outbound_date,
                        items: rawItemsForEmail
                    })
                })
                .then(res => res.json())
                .then(emailRes => {
                    if (emailRes.success) {
                        if (emailRes.warning) {
                            showToast("Order Saved & Email Logged", emailRes.warning, null, false);
                        } else {
                            showToast("Email Sent", `Acknowledgement email sent to ${customerEmail}!`, null, false);
                        }
                    } else {
                        console.warn("Acknowledgement email notice:", emailRes.error);
                    }
                })
                .catch(emailErr => {
                    console.error("Acknowledgement email error:", emailErr);
                });
            }

            form.reset();
            resetOeItemsTable();
            prefillOrderEntryDefaults();
            
            // Reload the database records
            fetch('/api/records')
                .then(res => res.json())
                .then(recordsList => {
                    setRecords(recordsList);
                    if (recordsCount) recordsCount.textContent = `${records.length} records loaded`;
                    renderTable();
                    renderReceivingTable();
                    loadWarehouseNotifications();
                    
                    // Switch back to Dashboard page
                    const tabDashboard = document.getElementById('tab-dashboard');
                    if (tabDashboard) tabDashboard.click();
                    
                    // Find and select the newly added row
                    const newRmsPo = commonOrderData.rms_po.trim();
                    const newCustPo = commonOrderData.customer_po.trim();
                    
                    const matchedRecord = records.find(r => 
                        (r.rms_po || '').trim() === newRmsPo && 
                        (r.customer_po || '').trim() === newCustPo
                    );
                    
                    if (matchedRecord) {
                        const itemIndex = filteredRecords.findIndex(r => r.row_id === matchedRecord.row_id);
                        if (itemIndex !== -1) {
                            currentPage = Math.floor(itemIndex / rowsPerPage) + 1;
                            renderTable();
                            
                            // Select row in table after DOM update
                            setTimeout(() => {
                                const trs = document.querySelectorAll('#table-body tr');
                                for (let tr of trs) {
                                    if (tr.getAttribute('data-row-id') == matchedRecord.row_id) {
                                        tr.click();
                                        break;
                                    }
                                }
                            }, 100);
                        }
                    }
                })
                .catch(err => {
                    console.error("Error reloading database:", err);
                });
        } else {
            showToast("Save Error", data.error || "Failed to save order", null, true);
        }
    })
    .catch(err => {
        saveBtn.disabled = false;
        saveBtn.innerHTML = originalText;
        showToast("Server Error", "An error occurred on the server.", null, true);
        console.error("Save Error:", err);
    });
}

// ==========================================
// RECEIVING VIEW IMPLEMENTATION
// ==========================================

// Render Receiving Table
function renderReceivingTable() {
    const recTableBody = document.getElementById('receiving-table-body');
    const recPageIndicator = document.getElementById('receiving-page-indicator');
    const recPrevPageBtn = document.getElementById('receiving-prev-page');
    const recNextPageBtn = document.getElementById('receiving-next-page');
    
    if (!recTableBody) return;
    
    // Set filtered records based on search
    const searchVal = document.getElementById('receiving-search-input')?.value.toLowerCase().trim() || '';
    if (searchVal === '') {
        receivingFilteredRecords = [...records];
    } else {
        receivingFilteredRecords = records.filter(rec => {
            return (
                (rec.rms_po && rec.rms_po.toLowerCase().includes(searchVal)) ||
                (rec.customer_po && rec.customer_po.toLowerCase().includes(searchVal)) ||
                (rec.customer && rec.customer.toLowerCase().includes(searchVal)) ||
                (rec.vendor && rec.vendor.toLowerCase().includes(searchVal)) ||
                (rec.part_received && rec.part_received.toLowerCase().includes(searchVal)) ||
                (rec.outbound_date && rec.outbound_date.toLowerCase().includes(searchVal)) ||
                (rec.inbound_date && rec.inbound_date.toLowerCase().includes(searchVal))
            );
        });
    }
    
    // Sort records by Date descending (newest to oldest), then by RMS PO descending (high to low)
    receivingFilteredRecords.sort((a, b) => {
        const parseDateVal = (rec) => {
            const raw = rec.received_date || rec.inbound_date || '';
            if (!raw || typeof raw !== 'string') return 0;
            const str = raw.trim();
            if (!str || str.toLowerCase().includes('came with')) return 0;

            if (/^\d{4}-\d{2}-\d{2}$/.test(str)) {
                const ts = Date.parse(str);
                if (!isNaN(ts)) return ts;
            }

            const parts = str.split('/');
            if (parts.length === 3) {
                let [p1, p2, p3] = parts.map(p => parseInt(p, 10));
                if (p3 < 100) p3 += 2000;
                let month = p1 > 12 ? p2 : p1;
                let day = p1 > 12 ? p1 : p2;
                let year = p3;
                const d = new Date(year, month - 1, day);
                if (!isNaN(d.getTime())) return d.getTime();
            }

            const ts = Date.parse(str);
            return isNaN(ts) ? 0 : ts;
        };

        const dateA = parseDateVal(a);
        const dateB = parseDateVal(b);
        if (dateB !== dateA) {
            return dateB - dateA;
        }

        const parsePoNum = (val) => {
            if (!val) return 0;
            const cleaned = String(val).replace(/[^\d]/g, '');
            return cleaned ? parseInt(cleaned, 10) : 0;
        };
        const poA = parsePoNum(a.rms_po);
        const poB = parsePoNum(b.rms_po);
        if (poB !== poA) {
            return poB - poA;
        }
        return a.row_id - b.row_id;
    });

    if (receivingFilteredRecords.length === 0) {
        recTableBody.innerHTML = `<tr><td colspan="6" style="text-align: center; padding: 30px;">No records found matching search.</td></tr>`;
        if (recPageIndicator) recPageIndicator.textContent = 'Page 0 of 0';
        if (recPrevPageBtn) recPrevPageBtn.disabled = true;
        if (recNextPageBtn) recNextPageBtn.disabled = true;
        return;
    }
    
    const startIdx = (receivingCurrentPage - 1) * rowsPerPage;
    const endIdx = Math.min(startIdx + rowsPerPage, receivingFilteredRecords.length);
    const totalPages = Math.ceil(receivingFilteredRecords.length / rowsPerPage);
    
    if (recPageIndicator) recPageIndicator.textContent = `Page ${receivingCurrentPage} of ${totalPages}`;
    if (recPrevPageBtn) recPrevPageBtn.disabled = receivingCurrentPage === 1;
    if (recNextPageBtn) recNextPageBtn.disabled = receivingCurrentPage === totalPages;
    
    recTableBody.innerHTML = '';
    
    for (let i = startIdx; i < endIdx; i++) {
        const rec = receivingFilteredRecords[i];
        const tr = document.createElement('tr');
        tr.style.cursor = 'pointer';
        
        const po = (rec.rms_po || '').trim();
        let isChild = false;
        if (po) {
            if (i > 0 && (receivingFilteredRecords[i - 1].rms_po || '').trim() === po) {
                isChild = true;
            }
        }
        
        if (isChild) {
            tr.classList.add('child-record');
        }
        
        tr.setAttribute('data-rms-po', po);
        tr.setAttribute('data-row-id', rec.row_id);
        
        // Highlight active row if it's selected directly or part of selected group
        const isSelected = selectedReceivingRowIds.has(rec.row_id) || (po !== '' && activeReceivingRecords.some(r => (r.rms_po || '').trim() === po));
        if (isSelected) {
            tr.classList.add('receiving-selected');
        }
        
        const recTrackingEl = document.getElementById('rec-tracking');
        const trackingInputVal = isSelected && recTrackingEl ? recTrackingEl.value : '';
        const { statusClass, statusLabel } = getReceivingInvoiceStatus(rec, trackingInputVal);
        const partReceivedText = rec.part_received || '';
        const shortDesc = partReceivedText.length > 35 ? partReceivedText.substring(0, 35) + '...' : partReceivedText;
        const rmsPoText = escapeHtml(rec.rms_po || 'N/A');
        const rmsDisplay = isChild ? `↳ ${rmsPoText}` : `<strong>${rmsPoText}</strong>`;
        
        tr.innerHTML = `
            <td>${rmsDisplay}</td>
            <td>${escapeHtml(rec.customer || 'N/A')}</td>
            <td>${escapeHtml(rec.customer_po || 'N/A')}</td>
            <td title="${escapeAttr(rec.part_received)}">${escapeHtml(shortDesc)}</td>
            <td>${escapeHtml(rec.received_date || rec.inbound_date || 'N/A')}</td>
            <td><span class="status-badge ${statusClass}">${statusLabel}</span></td>
        `;
        
        tr.addEventListener('click', () => {
            let groupRecords = [rec];
            if (po) {
                groupRecords = records.filter(r => (r.rms_po || '').trim() === po);
            }
            
            selectedReceivingRowIds.clear();
            groupRecords.forEach(r => selectedReceivingRowIds.add(r.row_id));
            
            handleReceiveAction();
            renderReceivingTable();
        });
        
        recTableBody.appendChild(tr);
    }
}

function updateReceivingSelectionControls() {
    // No-op
}

function handleReceivingSearch() {
    receivingCurrentPage = 1;
    renderReceivingTable();
}

function changeReceivingPage(direction) {
    const totalPages = Math.ceil(receivingFilteredRecords.length / rowsPerPage);
    const newPage = receivingCurrentPage + direction;
    
    if (newPage >= 1 && newPage <= totalPages) {
        receivingCurrentPage = newPage;
        renderReceivingTable();
    }
}

function handleReceivingSelectAllChange(e) {
    // No-op
}

// Toggle recent scans list as a dropdown (shared for receiving & shipping)
function handleScansDropdownToggle(btnId, dropdownId, trackingInputId) {
    const dropdown = document.getElementById(dropdownId);
    const btn = document.getElementById(btnId);
    const trackingInput = document.getElementById(trackingInputId);
    if (!dropdown || !btn) return;
    
    // Close other scan dropdowns
    ['scans-dropdown-menu', 'shipping-scans-dropdown-menu'].forEach(id => {
        if (id !== dropdownId) {
            const other = document.getElementById(id);
            if (other) other.classList.add('hidden');
        }
    });
    
    if (!dropdown.classList.contains('hidden')) {
        dropdown.classList.add('hidden');
        return;
    }
    
    btn.disabled = true;
    btn.innerHTML = `⏳ Checking...`;
    
    fetch('/api/check-scans')
        .then(res => res.json())
        .then(data => {
            btn.disabled = false;
            btn.innerHTML = `🔍 Check for scans`;
            
            if (data.success && data.scans && data.scans.length > 0) {
                dropdown.innerHTML = '';
                
                data.scans.forEach(scan => {
                    const item = document.createElement('div');
                    item.className = 'scan-dropdown-item';
                    
                    let timeStr = '';
                    try {
                        timeStr = new Date(scan.scannedAt).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
                    } catch(e) {
                        timeStr = scan.scannedAt;
                    }
                    
                    item.innerHTML = `
                        <span style="font-family: monospace; font-weight: 600; text-align: left;">${scan.trackingId}</span>
                        <span style="font-size: 11px; color: var(--text-secondary); opacity: 0.7; margin-left: 8px;">${timeStr}</span>
                    `;
                    
                    item.addEventListener('click', () => {
                        if (trackingInput) {
                            trackingInput.value = scan.trackingId;
                            trackingInput.dispatchEvent(new Event('input'));
                        }
                        dropdown.classList.add('hidden');
                        showToast("Scan Auto-Filled", `Tracking ID set to ${scan.trackingId}`, null, false);
                    });
                    
                    dropdown.appendChild(item);
                });
                
                dropdown.classList.remove('hidden');
            } else {
                dropdown.innerHTML = `
                    <div style="padding: 12px; text-align: center; font-size: 12px; color: var(--text-secondary); line-height: 1.4;">
                        No scans found in the last 5 minutes.
                    </div>
                `;
                dropdown.classList.remove('hidden');
                showToast("No Scans Found", "No parcel scans in the last 5 minutes.", null, true);
            }
        })
        .catch(err => {
            btn.disabled = false;
            btn.innerHTML = `🔍 Check for scans`;
            console.error("Error fetching scans:", err);
            showToast("Fetch Failed", "Could not load scans from database.", null, true);
        });
}

function toggleScansDropdown() {
    handleScansDropdownToggle('btn-check-scans-dropdown', 'scans-dropdown-menu', 'rec-tracking');
}

function toggleShippingScansDropdown() {
    handleScansDropdownToggle('btn-check-shipping-scans-dropdown', 'shipping-scans-dropdown-menu', 'outbound_tracking');
}

// On clicking "Receive Selected"
function handleReceiveAction() {
    if (selectedReceivingRowIds.size === 0) return;
    
    activeReceivingRecords = records.filter(r => selectedReceivingRowIds.has(r.row_id));
    
    const emptyState = document.getElementById('receiving-empty-state');
    const editorContent = document.getElementById('receiving-editor-content');
    emptyState.classList.add('hidden');
    editorContent.classList.remove('hidden');
    
    const poTitle = document.getElementById('receiving-po-title');
    if (poTitle) {
        const uniquePos = [...new Set(activeReceivingRecords.map(r => r.rms_po).filter(Boolean))];
        poTitle.textContent = uniquePos.length > 0 ? uniquePos.join(', ') : 'N/A';
    }
    
    // Reset/Pre-fill fields from the first selected record
    const firstRec = activeReceivingRecords[0];
    document.getElementById('rec-date').value = firstRec.received_date || getFormattedToday();
    setCarrierValue(inputRecCourier, inputRecCourierOther, firstRec.inbound_carrier);
    document.getElementById('rec-tracking').value = firstRec.inbound_tracking || '';
    const recBoxesEl = document.getElementById('rec-boxes');
    const recNumBoxes = parseInt(firstRec.no_of_boxes) || 1;
    if (recBoxesEl) recBoxesEl.value = String(recNumBoxes);

    const recWeightsVal = firstRec.inbound_weight || '';
    const recLVal = firstRec.inbound_l || '';
    const recWVal = firstRec.inbound_w || '';
    const recHVal = firstRec.inbound_h || '';

    renderBoxInputsUI('receiving', recNumBoxes, recWeightsVal, recLVal, recWVal, recHVal);
    
    const recNotesEl = document.getElementById('rec-notes');
    if (recNotesEl) {
        recNotesEl.value = firstRec.inbound_notes || '';
    }
    
    // Render linked receiving documents
    renderReceivingDocuments(firstRec.receiving_documents);

    // Dynamically build and render receiving item cards for all items in the RMS PO group
    const recItemsContainer = document.getElementById('receiving-items-container');
    if (recItemsContainer) {
        recItemsContainer.innerHTML = '';
        
        let customerType = 'DEFAULT';
        const custNameUpper = (firstRec.customer || '').toUpperCase();
        if (custNameUpper.includes('GE')) {
            customerType = 'GE';
        } else if (custNameUpper.includes('JORD')) {
            customerType = 'JORDS';
        }
        const defaultHs = customerType === 'JORDS' ? '8481.80.3060' : '3926.90.9985';
        
        activeReceivingRecords.forEach((item, index) => {
            const parsed = parsePartReceived(item.part_received);
            const lineNumVal = (item.line_num && typeof item.line_num === 'string' && /^\d+$/.test(item.line_num.trim())) ? item.line_num.trim() : String(index + 1);
            const isAccountingUser = (currentUsername || '').toLowerCase() === 'accounting';
            const card = document.createElement('div');
            card.className = 'item-edit-card rec-item-card';
            card.setAttribute('data-row-id', item.row_id);

            if (isAccountingUser) {
                const isReceived = (item.received_date || '').trim() !== '';
                const invStatus = (item.invoice_status || '').trim() || 'To Be Invoiced';
                const invDate = (item.invoice_date || '').trim();
                const invNum = (item.invoice_number || item.rms_invoice || '').trim();
                const payType = (item.payment_type || '').trim();
                const payRef = (item.payment_reference || item.payment_ref || '').trim();
                const payDate = (item.payment_date || '').trim();
                const payMode = (item.payment_mode || '').trim();

                card.innerHTML = `
                    <div class="item-card-header">
                        <h4>Line #${lineNumVal}</h4>
                        <input type="hidden" class="rec-item-row-id" value="${escapeAttr(item.row_id)}">
                        <input type="hidden" class="rec-item-rms-po" value="${escapeAttr(item.rms_po || '')}">
                    </div>
                    <div class="form-grid">
                        <div class="form-group">
                            <label>Line Number</label>
                            <input type="text" class="rec-item-line-num input-readonly" value="${escapeAttr(lineNumVal)}" readonly>
                        </div>
                        <div class="form-group">
                            <label>Part Number</label>
                            <input type="text" class="rec-item-part-num input-readonly" value="${escapeAttr(item.part_num || parsed.partNum)}" readonly>
                        </div>
                        <div class="form-group span-2">
                            <label>Description</label>
                            <input type="text" class="rec-item-part-desc input-readonly" value="${escapeAttr(item.part_desc || parsed.desc)}" readonly>
                        </div>
                    </div>
                    <div class="accounting-inputs-section" style="margin-top: 14px; padding-top: 12px; border-top: 1px dashed var(--card-border);">
                        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 14px; margin-bottom: 12px;">
                            <div class="form-group">
                                <label>Invoice Date</label>
                                <input type="text" class="item-invoice-date" placeholder="MM/DD/YYYY" value="${escapeAttr(invDate)}">
                            </div>
                            <div class="form-group">
                                <label>Invoice Number</label>
                                <input type="text" class="item-invoice-number" placeholder="Invoice #" value="${escapeAttr(invNum)}">
                            </div>
                        </div>
                        <div style="font-weight: 600; font-size: 0.8rem; color: var(--text-secondary); margin-bottom: 8px;">Payment Details</div>
                        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 14px;">
                            <div class="form-group">
                                <label>Payment Type</label>
                                <input type="text" class="item-payment-type" placeholder="e.g. Full / Partial" value="${escapeAttr(payType)}">
                            </div>
                            <div class="form-group">
                                <label>Payment Reference</label>
                                <input type="text" class="item-payment-reference" placeholder="e.g. Check # / Ref #" value="${escapeAttr(payRef)}">
                            </div>
                            <div class="form-group">
                                <label>Payment Date</label>
                                <input type="text" class="item-payment-date" placeholder="MM/DD/YYYY" value="${escapeAttr(payDate)}">
                            </div>
                            <div class="form-group">
                                <label>Payment Mode</label>
                                <input type="text" class="item-payment-mode" placeholder="e.g. Wire / Check / ACH" value="${escapeAttr(payMode)}">
                            </div>
                        </div>
                    </div>
                `;
                const numInput = card.querySelector('.item-invoice-number');
                const dateInput = card.querySelector('.item-invoice-date');
                if (numInput && dateInput) {
                    numInput.addEventListener('input', () => {
                        if (numInput.value.trim() !== '' && !dateInput.value.trim()) {
                            dateInput.value = getFormattedToday();
                        }
                    });
                }
                const payRefInput = card.querySelector('.item-payment-reference');
                const payModeInput = card.querySelector('.item-payment-mode');
                const payDateInput = card.querySelector('.item-payment-date');
                const autoFillPayDate = () => {
                    if (((payRefInput && payRefInput.value.trim() !== '') || (payModeInput && payModeInput.value.trim() !== '')) && payDateInput && !payDateInput.value.trim()) {
                        payDateInput.value = getFormattedToday();
                    }
                };
                if (payRefInput) payRefInput.addEventListener('input', autoFillPayDate);
                if (payModeInput) payModeInput.addEventListener('input', autoFillPayDate);

                recItemsContainer.appendChild(card);
                return;
            }

            card.innerHTML = `
                <div class="item-card-header">
                    <h4>Line #${lineNumVal}</h4>
                    <input type="hidden" class="rec-item-row-id" value="${escapeAttr(item.row_id)}">
                    <input type="hidden" class="rec-item-rms-po" value="${escapeAttr(item.rms_po || '')}">
                </div>
                <div class="form-grid">
                    <div class="form-group span-2">
                        <label>Item Description</label>
                        <input type="text" class="rec-item-part-received input-readonly" value="${escapeAttr(item.part_received || '')}" readonly>
                    </div>
                    <div class="form-group">
                        <label>Line Number</label>
                        <input type="text" class="rec-item-line-num" value="${escapeAttr(lineNumVal)}">
                    </div>
                    <div class="form-group">
                        <label>Part Number</label>
                        <input type="text" class="rec-item-part-num" value="${escapeAttr(item.part_num || parsed.partNum)}">
                    </div>
                    <div class="form-group span-2">
                        <label>Description</label>
                        <input type="text" class="rec-item-part-desc" value="${escapeAttr(item.part_desc || parsed.desc)}">
                    </div>
                    <div class="form-group">
                        <label>Quantity Received</label>
                        <input type="number" class="rec-item-qty" min="0" value="${escapeAttr(item.qty || parsed.qty)}">
                    </div>
                    <div class="form-group">
                        <label>Backordered Qty</label>
                        <input type="number" class="rec-item-backordered" min="0" value="${escapeAttr(item.backordered || '0')}">
                    </div>
                    <div class="form-group">
                        <label>HS Code</label>
                        <input type="text" class="rec-item-hs-code" value="${escapeAttr(item.hs_code || defaultHs)}">
                    </div>
                    <div class="form-group">
                        <label>Invoice Amount ($)</label>
                        <input type="text" class="rec-item-amount" value="${escapeAttr(item.amount || '120.00')}">
                    </div>
                </div>

                <!-- Linked Receiving Documents List for Item -->
                <div class="rec-item-linked-docs-container ${(item.receiving_documents && item.receiving_documents.length > 0) ? '' : 'hidden'}" style="margin-top: 14px; padding-top: 10px; border-top: 1px dashed var(--card-border);">
                    <label style="font-weight: 600; font-size: 0.8rem; color: var(--text-secondary); margin-bottom: 6px; display: block;">Linked Documents</label>
                    <div class="rec-item-linked-docs-list" style="display: flex; flex-direction: column; gap: 6px; background: var(--input-bg); border-radius: 8px; padding: 8px; border: 1px solid var(--input-border); max-height: 120px; overflow-y: auto;">
                    </div>
                </div>

                <!-- Item Action Row with Capture Documents button -->
                <div class="item-acceptance-row" style="margin-top: 10px; padding-top: 10px; border-top: 1px dashed var(--card-border); display: flex; align-items: center; justify-content: flex-end; gap: 8px;">
                    <button type="button" class="btn btn-secondary btn-capture-rec-item-doc" style="padding: 4px 10px; font-size: 12px; width: auto;">
                        <span class="btn-icon">📷</span> Capture Documents
                    </button>
                </div>
            `;

            // Bind Capture Documents button listener for this specific item
            const btnCaptureItemDoc = card.querySelector('.btn-capture-rec-item-doc');
            if (btnCaptureItemDoc) {
                btnCaptureItemDoc.addEventListener('click', () => {
                    openReceivingDocumentsModalHandler(item);
                });
            }

            // Render linked documents list if available for this item
            renderItemCardDocuments(card, item.receiving_documents);

            recItemsContainer.appendChild(card);
        });
    }
    
    updateReceivingLockState();
}

// Individual Report selection handling
function handleReportRecordSelectChange() {
    const recordSelect = document.getElementById('rec-record-select');
    const selectedRowId = recordSelect.value;
    const reportInputGroup = document.getElementById('rec-report-input-group');
    const reportTextarea = document.getElementById('rec-report-text');
    
    if (!selectedRowId) {
        reportInputGroup.classList.add('hidden');
        return;
    }
    
    if (!reportInputGroup.classList.contains('hidden')) {
        reportTextarea.value = receivingReports[selectedRowId] || '';
    }
}

function handleOpenReportClick() {
    const recordSelect = document.getElementById('rec-record-select');
    const selectedRowId = recordSelect.value;
    const reportInputGroup = document.getElementById('rec-report-input-group');
    const reportTextarea = document.getElementById('rec-report-text');
    
    if (!selectedRowId) {
        showToast("Record Required", "Please select a record from the dropdown first.", null, true);
        return;
    }
    
    reportInputGroup.classList.remove('hidden');
    reportTextarea.value = receivingReports[selectedRowId] || '';
    reportTextarea.focus();
}

function handleReportTextareaInput() {
    const recordSelect = document.getElementById('rec-record-select');
    const selectedRowId = recordSelect.value;
    const reportTextarea = document.getElementById('rec-report-text');
    
    if (selectedRowId) {
        receivingReports[selectedRowId] = reportTextarea.value;
    }
}

// Photo Upload handlers
function handleUploadPhotoClick() {
    document.getElementById('rec-photo-file').click();
}

function handlePhotoFileChange(e) {
    const file = e.target.files[0];
    if (!file) return;
    
    const uploadBtn = document.getElementById('btn-upload-photo');
    const photoInput = document.getElementById('rec-photo');
    const previewContainer = document.getElementById('photo-preview-container');
    const previewImg = document.getElementById('photo-preview');
    
    uploadBtn.disabled = true;
    uploadBtn.textContent = 'Uploading...';
    
    const formData = new FormData();
    formData.append('file', file);
    
    fetch('/api/upload-photo', {
        method: 'POST',
        body: formData
    })
    .then(res => res.json())
    .then(data => {
        uploadBtn.disabled = false;
        uploadBtn.textContent = '📷 Choose Photo';
        
        if (data.success) {
            uploadedPhotoName = data.filename;
            photoInput.value = data.filename;
            
            previewImg.src = data.url;
            previewContainer.classList.remove('hidden');
            
            showToast("Photo Uploaded", "Photo uploaded successfully!", null, false);
        } else {
            showToast("Upload Error", data.error || "Failed to upload photo", null, true);
        }
    })
    .catch(err => {
        uploadBtn.disabled = false;
        uploadBtn.textContent = '📷 Choose Photo';
        showToast("Server Error", "An error occurred while uploading photo.", null, true);
        console.error("Photo upload error:", err);
    });
}

// Save receiving edits back to Excel/CSV
function handleReceivingSave(e) {
    e.preventDefault();
    if (activeReceivingRecords.length === 0) return;

    const isAccounting = (currentUsername || '').toLowerCase() === 'accounting';
    if (isAccounting) {
        const saveBtn = document.getElementById('btn-save-receiving');
        const originalText = saveBtn ? saveBtn.innerHTML : '';
        if (saveBtn) {
            saveBtn.disabled = true;
            saveBtn.innerHTML = `<span class="btn-icon">⏳</span> Saving...`;
        }

        const recCards = document.querySelectorAll('#receiving-items-container .rec-item-card');
        const updates = [];
        recCards.forEach((card) => {
            const rId = card.querySelector('.rec-item-row-id')?.value || card.getAttribute('data-row-id');
            const rec = activeReceivingRecords.find(r => String(r.row_id) === String(rId));
            if (!rec) return;

            const invDate = card.querySelector('.item-invoice-date')?.value.trim() || '';
            const invNum = card.querySelector('.item-invoice-number')?.value.trim() || '';
            const payType = card.querySelector('.item-payment-type')?.value.trim() || '';
            const payRef = card.querySelector('.item-payment-reference')?.value.trim() || '';
            const payDate = card.querySelector('.item-payment-date')?.value.trim() || '';
            const payMode = card.querySelector('.item-payment-mode')?.value.trim() || '';
            const isBothEntered = invDate !== '' && invNum !== '';
            const invStatus = isBothEntered ? 'Invoiced' : 'To Be Invoiced';

            updates.push({
                row_id: rec.row_id,
                row_hash: rec.row_hash,
                invoice_status: invStatus,
                invoice_date: invDate,
                invoice_number: invNum,
                payment_type: payType,
                payment_reference: payRef,
                payment_date: payDate,
                payment_mode: payMode
            });
        });

        fetch('/api/update-records', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ updates })
        })
        .then(res => res.json())
        .then(data => {
            if (saveBtn) {
                saveBtn.disabled = false;
                saveBtn.innerHTML = originalText;
            }
            if (data.success) {
                showToast("Invoice Details Saved", `Successfully updated invoice details for ${updates.length} records.`, null, false);
                loadDatabase();
            } else {
                showToast("Save Failed", data.error || "Failed to update invoice details.", null, true);
            }
        })
        .catch(err => {
            if (saveBtn) {
                saveBtn.disabled = false;
                saveBtn.innerHTML = originalText;
            }
            showToast("Save Error", "An error occurred while saving invoice details.", null, true);
        });
        return;
    }

    if (currentUserRole !== 'admin') {
        const recTrackingEl = document.getElementById('rec-tracking');
        const trackingInInput = recTrackingEl ? recTrackingEl.value.trim() : '';
        if (isReceivingGroupCompleted(activeReceivingRecords) || trackingInInput !== '') {
            showToast("Access Denied", "This order is completed (Tracking / Pro # present). Only an Admin can edit details. Please ask an admin to make changes.", null, true);
            return;
        }
    }
    
    const saveBtn = document.getElementById('btn-save-receiving');
    const originalText = saveBtn.innerHTML;
    
    saveBtn.disabled = true;
    saveBtn.innerHTML = `<span class="btn-icon">⏳</span> Saving...`;
    
    const dateVal = document.getElementById('rec-date').value.trim();
    const courierVal = getEffectiveRecCourierValue();
    const trackingVal = document.getElementById('rec-tracking').value.trim();
    
    // Read box weights & dimensions
    const boxVals = getBoxInputsValues('receiving');

    const photoVal = document.getElementById('rec-photo') ? document.getElementById('rec-photo').value.trim() : '';
    const recNotesEl = document.getElementById('rec-notes');
    const notesVal = recNotesEl ? recNotesEl.value.trim() : '';
    
    const recCards = document.querySelectorAll('.rec-item-card');
    const recCardMap = {};
    recCards.forEach(card => {
        const rId = card.querySelector('.rec-item-row-id')?.value || card.getAttribute('data-row-id');
        if (rId) {
            const lineNum = card.querySelector('.rec-item-line-num')?.value.trim() || '';
            const partNum = card.querySelector('.rec-item-part-num')?.value.trim() || '';
            const partDesc = card.querySelector('.rec-item-part-desc')?.value.trim() || '';
            const qty = card.querySelector('.rec-item-qty')?.value.trim() || '1';
            const backordered = card.querySelector('.rec-item-backordered')?.value.trim() || '0';
            const hsCode = card.querySelector('.rec-item-hs-code')?.value.trim() || '';
            const amount = card.querySelector('.rec-item-amount')?.value.trim() || '';
            
            let constructedPartReceived = `QTY ${qty} PN ${partNum} ${partDesc}`.trim();
            
            recCardMap[rId] = {
                line_num: lineNum,
                part_num: partNum,
                part_desc: partDesc,
                qty: qty,
                backordered: backordered,
                hs_code: hsCode,
                amount: amount,
                part_received: constructedPartReceived
            };
        }
    });

    const updates = activeReceivingRecords.map(rec => {
        const itemCardData = recCardMap[rec.row_id] || {};
        return {
            row_id: rec.row_id,
            row_hash: rec.row_hash,
            received_date: dateVal,
            inbound_carrier: courierVal,
            inbound_tracking: trackingVal,
            no_of_boxes: boxVals.no_of_boxes,
            inbound_weight: boxVals.weight,
            inbound_l: boxVals.l,
            inbound_w: boxVals.w,
            inbound_h: boxVals.h,
            inbound_notes: notesVal,
            photo: photoVal,
            ...(itemCardData.line_num !== undefined ? { line_num: itemCardData.line_num } : {}),
            ...(itemCardData.part_received !== undefined ? { part_received: itemCardData.part_received } : {}),
            ...(itemCardData.hs_code !== undefined ? { hs_code: itemCardData.hs_code } : {})
        };
    });
    
    fetch('/api/update-records', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json'
        },
        body: JSON.stringify({ updates })
    })
    .then(res => res.json())
    .then(data => {
        saveBtn.disabled = false;
        saveBtn.innerHTML = originalText;
        
        if (data.success) {
            showToast("Records Saved", `Successfully updated ${updates.length} records in the database.`, null, false);
            
            selectedReceivingRowIds.clear();
            activeReceivingRecords = [];
            receivingReports = {};
            uploadedPhotoName = '';
            
            const recFormEl = document.getElementById('receiving-form');
            if (recFormEl) recFormEl.reset();

            const previewContainer = document.getElementById('photo-preview-container');
            if (previewContainer) previewContainer.classList.add('hidden');

            const previewImg = document.getElementById('photo-preview');
            if (previewImg) previewImg.src = '';

            const reportInputGroup = document.getElementById('rec-report-input-group');
            if (reportInputGroup) reportInputGroup.classList.add('hidden');

            const emptyState = document.getElementById('receiving-empty-state');
            if (emptyState) emptyState.classList.remove('hidden');

            const editorContent = document.getElementById('receiving-editor-content');
            if (editorContent) editorContent.classList.add('hidden');
            
            loadDatabase();
        } else {
            showToast("Save Error", data.error || "Failed to update records", null, true);
        }
    })
    .catch(err => {
        saveBtn.disabled = false;
        saveBtn.innerHTML = originalText;
        console.error("Save receiving error:", err);
        const errMsg = (err && err.message) ? err.message : "An error occurred while communicating with the server.";
        showToast("Save Error", errMsg, null, true);
    });
}

let selectedCaptureIds = new Set();
let currentCaptureItem = null;

function openCapturesModalHandler(item = null) {
    if (!item && !selectedRecord) {
        showToast("Error", "No record selected.", null, true);
        return;
    }
    currentCaptureItem = item || selectedRecord;
    
    selectedCaptureIds.clear();
    if (btnLinkImages) {
        btnLinkImages.disabled = true;
    }
    if (capturesModal) {
        capturesModal.classList.remove('hidden');
    }
    updateCapturesPath();
    loadCaptures();
}

function closeCapturesModalHandler() {
    if (capturesModal) {
        capturesModal.classList.add('hidden');
    }
}

function refreshCapturesHandler() {
    loadCaptures();
}

function loadCaptures() {
    if (!capturesGrid) return;
    
    capturesGrid.innerHTML = `<div style="grid-column: 1/-1; text-align: center; padding: 40px; color: var(--text-secondary);">⏳ Loading captures...</div>`;
    
    fetch('/api/shipping-captures')
    .then(res => res.json())
    .then(data => {
        if (!data.success) {
            throw new Error(data.error || "Failed to fetch captures");
        }
        
        const captures = data.captures || [];
        if (captures.length === 0) {
            capturesGrid.innerHTML = `<div style="grid-column: 1/-1; text-align: center; padding: 40px; color: var(--text-secondary);">📷 No shipping captures found in database.</div>`;
            return;
        }
        
        capturesGrid.innerHTML = '';
        captures.forEach(cap => {
            const card = document.createElement('div');
            card.className = `capture-card ${selectedCaptureIds.has(cap.id) ? 'selected' : ''}`;
            card.setAttribute('data-id', cap.id);
            
            let timeStr = cap.capturedAt;
            try {
                const date = new Date(cap.capturedAt);
                timeStr = date.toLocaleString();
            } catch(e) {}
            
            card.innerHTML = `
                <div class="capture-image-wrapper">
                    <img src="${escapeAttr(cap.image)}" class="capture-image" alt="Capture">
                </div>
                <div class="capture-details">
                    <span class="capture-meta-item user-badge">${cap.username || 'unknown'}</span>
                    <span class="capture-meta-item time-label">📅 ${timeStr}</span>
                </div>
            `;
            
            card.addEventListener('click', () => {
                const id = cap.id;
                if (selectedCaptureIds.has(id)) {
                    selectedCaptureIds.delete(id);
                    card.classList.remove('selected');
                } else {
                    selectedCaptureIds.add(id);
                    card.classList.add('selected');
                }
                
                if (btnLinkImages) {
                    btnLinkImages.disabled = selectedCaptureIds.size === 0;
                }
            });
            
            capturesGrid.appendChild(card);
        });
    })
    .catch(err => {
        console.error("Load Captures Error:", err);
        capturesGrid.innerHTML = `<div style="grid-column: 1/-1; text-align: center; padding: 40px; color: #f87171;">⚠️ Error: ${err.message || "Failed to load captures"}</div>`;
    });
}

let customBaseDirectory = "";

function updateCapturesPath() {
    const rec = currentCaptureItem || selectedRecord;
    if (!rec) return;
    
    const customerName = (rec.customer || (selectedRecord ? selectedRecord.customer : '') || '').trim();
    const customerPo = (inputCustomerPo ? inputCustomerPo.value.trim() : '') || (rec.customer_po || '').trim();
    const rmsPo = (rec.rms_po || '').trim();

    const cleanCustomer = customerName.replace(/[^a-zA-Z0-9\s-_]/g, '').trim() || 'Customer';
    const cleanPo = customerPo.replace(/[^a-zA-Z0-9\s-_]/g, '').trim() || 'PO';
    const cleanRms = rmsPo.replace(/[^a-zA-Z0-9\s-_]/g, '').trim() || 'RMS';

    const folderName = `${cleanCustomer}_${cleanPo}_${cleanRms}`;
    
    const baseDir = customBaseDirectory || "Z:/shipping_captures";
    const finalPath = `${baseDir}/${folderName}`;
    
    if (shippingCapturesPath) {
        shippingCapturesPath.value = finalPath;
    }
}

function handleBrowseCapturesFolder() {
    if (btnBrowseCapturesFolder) {
        btnBrowseCapturesFolder.disabled = true;
        btnBrowseCapturesFolder.innerHTML = `⏳ Browsing...`;
    }
    
    fetch('/api/browse-directory', {
        method: 'POST'
    })
    .then(res => res.json())
    .then(data => {
        if (btnBrowseCapturesFolder) {
            btnBrowseCapturesFolder.disabled = false;
            btnBrowseCapturesFolder.innerHTML = `📂 Browse`;
        }
        
        if (data.success && data.directory) {
            customBaseDirectory = data.directory;
            updateCapturesPath();
            showToast("Directory Updated", `Base directory set to: ${data.directory}`, null, false);
        } else if (data.message) {
            console.log(data.message);
        } else if (data.error) {
            showToast("Browse Error", data.error, null, true);
        }
    })
    .catch(err => {
        console.error("Browse Directory Error:", err);
        showToast("Error", "Could not trigger local directory selector.", null, true);
        if (btnBrowseCapturesFolder) {
            btnBrowseCapturesFolder.disabled = false;
            btnBrowseCapturesFolder.innerHTML = `📂 Browse`;
        }
    });
}

/**
 * Merge freshly linked captures into the record we already hold and repaint
 * just that item card, with no round trip to the server.
 */
function applyLinkedCaptures(rowId, newCaptures) {
    if (!Array.isArray(newCaptures) || newCaptures.length === 0) return;

    // Same object lives in records / filteredRecords / selectedRecord, so
    // updating it once keeps every view consistent.
    const targets = [];
    const collect = (list) => {
        if (!Array.isArray(list)) return;
        list.forEach(r => {
            if (r && String(r.row_id) === String(rowId) && !targets.includes(r)) targets.push(r);
        });
    };
    collect(records);
    collect(filteredRecords);
    if (selectedRecord && String(selectedRecord.row_id) === String(rowId)
        && !targets.includes(selectedRecord)) {
        targets.push(selectedRecord);
    }

    targets.forEach(r => {
        if (!Array.isArray(r.captures)) r.captures = [];
        newCaptures.forEach(c => {
            if (!r.captures.some(existing => existing.path === c.path)) r.captures.push(c);
        });
    });

    const merged = targets.length > 0 ? targets[0].captures : newCaptures;

    // Repaint the matching item card, and the record-level list if this is the
    // selected record.
    const card = document.querySelector(
        `#items-container .item-edit-card[data-row-id="${CSS.escape(String(rowId))}"]`);
    if (card) renderItemCardCaptures(card, merged);
    if (selectedRecord && String(selectedRecord.row_id) === String(rowId)) {
        renderLinkedImages(selectedRecord);
    }
}

function linkImagesHandler() {
    const rec = currentCaptureItem || selectedRecord;
    if (!rec) return;
    if (selectedCaptureIds.size === 0) return;
    
    const folderPath = (shippingCapturesPath ? shippingCapturesPath.value : '').trim();
    if (!folderPath) {
        showToast("Validation Error", "Please ensure the destination folder path is specified.", null, true);
        return;
    }
    
    if (btnLinkImages) {
        btnLinkImages.disabled = true;
        btnLinkImages.innerHTML = `⏳ Linking...`;
    }
    
    fetch('/api/link-shipping-images', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json'
        },
        body: JSON.stringify({
            image_ids: Array.from(selectedCaptureIds),
            folder_path: folderPath,
            row_id: rec.row_id,
            customer_po: (inputCustomerPo ? inputCustomerPo.value.trim() : '') || rec.customer_po || '',
            rms_po: rec.rms_po || ''
        })
    })
    .then(res => res.json())
    .then(data => {
        if (btnLinkImages) {
            btnLinkImages.innerHTML = `🔗 Link images to current shipping`;
        }
        
        if (data.success) {
            showToast("Linked Successfully", data.message, null, false);
            closeCapturesModalHandler();
            // Show the new images straight away. The sheet has already been
            // written; re-reading all 602 records just to display one filename
            // is what used to make this feel like a refresh.
            applyLinkedCaptures(data.row_id != null ? data.row_id : rec.row_id, data.captures);
        } else {
            showToast("Linking Error", data.error || "Failed to link images", null, true);
            if (btnLinkImages) {
                btnLinkImages.disabled = false;
            }
        }
    })
    .catch(err => {
        console.error("Link Images Error:", err);
        showToast("Server Error", "An error occurred while linking images.", null, true);
        if (btnLinkImages) {
            btnLinkImages.innerHTML = `🔗 Link images to current shipping`;
            btnLinkImages.disabled = false;
        }
    });
}

// Receiving Documents Modal Handlers
let selectedReceivingDocIds = new Set();
let currentReceivingItem = null;

function openReceivingDocumentsModalHandler(item = null) {
    const activeRecs = (typeof activeReceivingRecords !== 'undefined' && activeReceivingRecords.length > 0) ? activeReceivingRecords[0] : selectedRecord;
    const targetItem = item || activeRecs;
    if (!targetItem) {
        showToast("Error", "No receiving record selected.", null, true);
        return;
    }
    currentReceivingItem = targetItem;
    
    selectedReceivingDocIds.clear();
    const btnLink = document.getElementById('btn-link-receiving-documents');
    if (btnLink) {
        btnLink.disabled = true;
    }
    const receivingDocsModal = document.getElementById('receiving-documents-modal');
    if (receivingDocsModal) {
        receivingDocsModal.classList.remove('hidden');
    }
    updateReceivingDocumentsPath();
    loadReceivingDocuments();
}

function closeReceivingDocumentsModalHandler() {
    const receivingDocsModal = document.getElementById('receiving-documents-modal');
    if (receivingDocsModal) {
        receivingDocsModal.classList.add('hidden');
    }
}

function refreshReceivingDocumentsHandler() {
    loadReceivingDocuments();
}

function loadReceivingDocuments() {
    const grid = document.getElementById('receiving-documents-grid');
    if (!grid) return;
    
    grid.innerHTML = `<div style="grid-column: 1/-1; text-align: center; padding: 40px; color: var(--text-secondary);">⏳ Loading documents...</div>`;
    
    fetch('/api/receiving-documents')
    .then(res => res.json())
    .then(data => {
        if (!data.success) {
            throw new Error(data.error || "Failed to fetch receiving documents");
        }
        
        const docs = data.documents || [];
        if (docs.length === 0) {
            grid.innerHTML = `<div style="grid-column: 1/-1; text-align: center; padding: 40px; color: var(--text-secondary);">📄 No receiving documents found in database.</div>`;
            return;
        }
        
        grid.innerHTML = '';
        docs.forEach(doc => {
            const card = document.createElement('div');
            card.className = `capture-card ${selectedReceivingDocIds.has(doc.id) ? 'selected' : ''}`;
            card.setAttribute('data-id', doc.id);
            
            let timeStr = doc.capturedAt;
            try {
                const date = new Date(doc.capturedAt);
                timeStr = date.toLocaleString();
            } catch(e) {}
            
            const pageBadge = doc.pagesCount ? `${doc.pagesCount} Page${doc.pagesCount > 1 ? 's' : ''}` : 'Document';
            
            card.innerHTML = `
                <div class="capture-image-wrapper" style="background: #1e293b; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 8px;">
                    <span style="font-size: 42px;">📄</span>
                    <span style="font-size: 11px; font-weight: bold; color: #60a5fa; background: rgba(59, 130, 246, 0.2); padding: 2px 8px; border-radius: 4px;">${pageBadge}</span>
                </div>
                <div class="capture-details">
                    <span class="capture-meta-item user-badge">${doc.username || 'unknown'}</span>
                    <span class="capture-meta-item time-label">📅 ${timeStr}</span>
                </div>
            `;
            
            card.addEventListener('click', () => {
                const id = doc.id;
                if (selectedReceivingDocIds.has(id)) {
                    selectedReceivingDocIds.delete(id);
                    card.classList.remove('selected');
                } else {
                    selectedReceivingDocIds.add(id);
                    card.classList.add('selected');
                }
                
                const btnLink = document.getElementById('btn-link-receiving-documents');
                if (btnLink) {
                    btnLink.disabled = selectedReceivingDocIds.size === 0;
                }
            });
            
            grid.appendChild(card);
        });
    })
    .catch(err => {
        console.error("Load Receiving Documents Error:", err);
        grid.innerHTML = `<div style="grid-column: 1/-1; text-align: center; padding: 40px; color: #f87171;">⚠️ Error: ${err.message || "Failed to load documents"}</div>`;
    });
}

let customReceivingBaseDirectory = "";

function updateReceivingDocumentsPath() {
    const rec = currentReceivingItem || ((typeof activeReceivingRecords !== 'undefined' && activeReceivingRecords.length > 0) ? activeReceivingRecords[0] : null) || selectedRecord;
    if (!rec) return;
    
    const customerName = (rec.customer || '').trim();
    const customerPo = (rec.customer_po || '').trim();
    const rmsPo = (rec.rms_po || '').trim();

    const cleanCustomer = customerName.replace(/[^a-zA-Z0-9\s-_]/g, '').trim() || 'Customer';
    const cleanPo = customerPo.replace(/[^a-zA-Z0-9\s-_]/g, '').trim() || 'PO';
    const cleanRms = rmsPo.replace(/[^a-zA-Z0-9\s-_]/g, '').trim() || 'RMS';

    const folderName = `${cleanCustomer}_${cleanPo}_${cleanRms}`;
    
    const baseDir = customReceivingBaseDirectory || "Z:/receiving_captures";
    const finalPath = `${baseDir}/${folderName}`;
    
    const inputPath = document.getElementById('receiving_documents_path');
    if (inputPath) {
        inputPath.value = finalPath;
    }
}

function handleBrowseReceivingDocumentsFolder() {
    const btnBrowse = document.getElementById('btn-browse-receiving-documents-folder');
    if (btnBrowse) {
        btnBrowse.disabled = true;
        btnBrowse.innerHTML = `⏳ Browsing...`;
    }
    
    fetch('/api/browse-directory', {
        method: 'POST'
    })
    .then(res => res.json())
    .then(data => {
        if (btnBrowse) {
            btnBrowse.disabled = false;
            btnBrowse.innerHTML = `📂 Browse`;
        }
        
        if (data.success && data.directory) {
            customReceivingBaseDirectory = data.directory;
            updateReceivingDocumentsPath();
            showToast("Directory Updated", `Base directory set to: ${data.directory}`, null, false);
        } else if (data.error) {
            showToast("Browse Error", data.error, null, true);
        }
    })
    .catch(err => {
        console.error("Browse Directory Error:", err);
        showToast("Error", "Could not trigger local directory selector.", null, true);
        if (btnBrowse) {
            btnBrowse.disabled = false;
            btnBrowse.innerHTML = `📂 Browse`;
        }
    });
}

// --- Linked receiving-document rendering ------------------------------------
// Mirrors the capture helpers above: one builder used by both the per-item card
// list and the record-level list.

function buildLinkedDocRow(doc, compact = false) {
    const row = document.createElement('div');
    row.style.cssText = compact
        ? 'display: flex; align-items: center; justify-content: space-between; padding: 4px 8px; font-size: 12px; font-family: monospace; border-bottom: 1px dashed var(--card-border); background: var(--card-bg); border-radius: 4px;'
        : 'display: flex; align-items: center; justify-content: space-between; padding: 6px 10px; font-size: 12px; font-family: monospace; border-bottom: 1px dashed var(--card-border); background: var(--card-bg); border-radius: 6px; margin-top: 4px;';
    const plainPath = (doc.path || '').replace('file:///', '');
    row.innerHTML = `
        <a href="${escapeAttr(doc.path)}" target="_blank" style="color: var(--accent-primary); font-weight: 600; text-decoration: underline;" title="${escapeAttr(plainPath)}">
            \u{1F4C4} ${escapeHtml(doc.name)}
        </a>
    `;
    return row;
}

/** Fill one receiving item card's document list and show or hide its container. */
function renderItemCardDocuments(card, documents) {
    if (!card) return;
    const list = card.querySelector('.rec-item-linked-docs-list');
    const container = card.querySelector('.rec-item-linked-docs-container');
    if (!list) return;
    list.innerHTML = '';
    (documents || []).forEach(doc => list.appendChild(buildLinkedDocRow(doc, true)));
    if (container) {
        container.classList.toggle('hidden', !(documents && documents.length > 0));
    }
}

/** Fill the record-level receiving documents list. */
function renderReceivingDocuments(documents) {
    const container = document.getElementById('linked-receiving-documents-container');
    if (!container) return;
    container.innerHTML = '';
    const docs = documents || [];
    docs.forEach(doc => container.appendChild(buildLinkedDocRow(doc)));
    container.classList.toggle('hidden', docs.length === 0);
}

/**
 * Merge freshly linked documents into the record we already hold and repaint
 * just that card, with no round trip to the server.
 */
function applyLinkedDocuments(rowId, newDocs) {
    if (!Array.isArray(newDocs) || newDocs.length === 0) return;

    const targets = [];
    const collect = (list) => {
        if (!Array.isArray(list)) return;
        list.forEach(r => {
            if (r && String(r.row_id) === String(rowId) && !targets.includes(r)) targets.push(r);
        });
    };
    collect(records);
    collect(filteredRecords);
    collect(typeof activeReceivingRecords !== 'undefined' ? activeReceivingRecords : null);

    targets.forEach(r => {
        if (!Array.isArray(r.receiving_documents)) r.receiving_documents = [];
        newDocs.forEach(d => {
            if (!r.receiving_documents.some(existing => existing.path === d.path)) {
                r.receiving_documents.push(d);
            }
        });
    });

    const merged = targets.length > 0 ? targets[0].receiving_documents : newDocs;

    const card = document.querySelector(
        `#receiving-items-container .rec-item-card[data-row-id="${CSS.escape(String(rowId))}"]`);
    if (card) renderItemCardDocuments(card, merged);

    // The record-level list shows the first record of the open group.
    if (typeof activeReceivingRecords !== 'undefined' && activeReceivingRecords.length > 0
        && String(activeReceivingRecords[0].row_id) === String(rowId)) {
        renderReceivingDocuments(merged);
    }
}

function linkReceivingDocumentsHandler() {
    const rec = currentReceivingItem || ((typeof activeReceivingRecords !== 'undefined' && activeReceivingRecords.length > 0) ? activeReceivingRecords[0] : null) || selectedRecord;
    if (!rec) return;
    if (selectedReceivingDocIds.size === 0) return;
    
    const pathEl = document.getElementById('receiving_documents_path');
    const folderPath = (pathEl ? pathEl.value : '').trim();
    if (!folderPath) {
        showToast("Validation Error", "Please ensure the destination folder path is specified.", null, true);
        return;
    }
    
    const btnLink = document.getElementById('btn-link-receiving-documents');
    if (btnLink) {
        btnLink.disabled = true;
        btnLink.innerHTML = `⏳ Linking...`;
    }
    
    fetch('/api/link-receiving-documents', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json'
        },
        body: JSON.stringify({
            document_ids: Array.from(selectedReceivingDocIds),
            folder_path: folderPath,
            row_id: rec.row_id,
            customer_po: rec.customer_po || '',
            rms_po: rec.rms_po || '',
            customer_name: rec.customer || ''
        })
    })
    .then(res => res.json())
    .then(data => {
        if (btnLink) {
            btnLink.innerHTML = `🔗 Link Documents`;
        }
        
        if (data.success) {
            showToast("Linked Successfully", data.message, null, false);
            closeReceivingDocumentsModalHandler();
            // Show the new documents straight away; the sheet has already been
            // written, so there is nothing to re-read.
            applyLinkedDocuments(data.row_id != null ? data.row_id : rec.row_id, data.documents);
        } else {
            showToast("Linking Error", data.error || "Failed to link documents", null, true);
            if (btnLink) {
                btnLink.disabled = false;
            }
        }
    })
    .catch(err => {
        console.error("Link Documents Error:", err);
        showToast("Server Error", "An error occurred while linking documents.", null, true);
        if (btnLink) {
            btnLink.innerHTML = `🔗 Link Documents`;
            btnLink.disabled = false;
        }
    });
}

// ============================================================
// Help & User Guides Hub Functionality
// ============================================================

let helpGuidesData = null;
let activeGuideId = null;
let activeHelpFilter = 'all';
let currentHelpSearchQuery = '';
let helpSearchDebounceTimer = null;

function loadHelpGuides(force = false) {
    if (helpGuidesData && !force) {
        renderGuideRibbon();
        renderActiveGuide();
        return;
    }

    const canvas = document.getElementById('help-content-canvas');
    if (canvas && !helpGuidesData) {
        canvas.innerHTML = `
            <div style="padding: 40px; text-align: center; color: var(--text-secondary);">
                <div class="user-pulse" style="margin: 0 auto 12px auto; width: 12px; height: 12px;"></div>
                <div>Loading documentation and preparing guides...</div>
            </div>
        `;
    }

    fetch('/api/help-guides')
        .then(res => {
            if (!res.ok) {
                throw new Error(res.status === 401 ? 'Please sign in to access guides.' : 'Failed to load guides.');
            }
            return res.json();
        })
        .then(data => {
            helpGuidesData = data;
            const currentUser = (data.current_user || '').toLowerCase();
            
            // Default active guide to the current user's guide if valid, else rms-scanner
            if (!activeGuideId || !data.guides[activeGuideId]) {
                if (data.guides[currentUser]) {
                    activeGuideId = currentUser;
                } else if (data.guides['rms-scanner']) {
                    activeGuideId = 'rms-scanner';
                } else {
                    activeGuideId = Object.keys(data.guides)[0];
                }
            }

            updateHelpUserStatus(data);
            renderGuideRibbon();
            renderActiveGuide();
            initHelpSearchAndFilters();
        })
        .catch(err => {
            console.error("Error loading help guides:", err);
            if (canvas) {
                canvas.innerHTML = `
                    <div style="padding: 30px; text-align: center; color: #ef4444;">
                        <h3>Failed to Load Guides</h3>
                        <p style="margin-top: 8px; color: var(--text-secondary);">${escapeHtml(err.message || 'Error communicating with server.')}</p>
                        <button class="btn btn-secondary btn-sm" onclick="loadHelpGuides(true)" style="margin-top: 14px;">Try Again</button>
                    </div>
                `;
            }
        });
}

function updateHelpUserStatus(data) {
    const badgeText = document.getElementById('help-user-status-text');
    if (!badgeText) return;

    const guides = data.guides || {};
    const count = Object.keys(guides).length;
    const username = data.current_user || currentUsername || 'User';
    badgeText.innerHTML = `Signed in as: <strong>${escapeHtml(username)}</strong> • 📘 <strong>${count}</strong> Available ${count === 1 ? 'Guide' : 'Guides'}`;
}

function renderGuideRibbon() {
    const ribbon = document.getElementById('help-guides-ribbon');
    if (!ribbon || !helpGuidesData || !helpGuidesData.guides) return;

    const guides = helpGuidesData.guides;
    const currentUser = (helpGuidesData.current_user || '').toLowerCase();

    // Priority ordering: current user first, rms-scanner second, then remaining
    const sortedIds = Object.keys(guides).sort((a, b) => {
        if (a === currentUser) return -1;
        if (b === currentUser) return 1;
        if (a === 'rms-scanner') return -1;
        if (b === 'rms-scanner') return 1;
        return a.localeCompare(b);
    });

    ribbon.innerHTML = sortedIds.map(id => {
        const g = guides[id];
        const isActive = (id === activeGuideId);
        const isCurrent = (id === currentUser || g.is_current_user);
        const isScanner = (id === 'rms-scanner');
        const isLocked = !!g.is_locked;

        let statusClass = 'tag-active';
        let statusText = 'Your Guide';
        if (isScanner) {
            statusClass = 'tag-shared';
            statusText = 'Shared Tool';
        } else if (isCurrent) {
            statusClass = 'tag-active';
            statusText = 'Active User';
        } else if (isLocked) {
            statusClass = 'tag-locked';
            statusText = 'Locked';
        }

        const roleDisplay = g.role ? (g.role === 'admin' ? 'Administrator' : (g.role === 'employee' ? 'Staff Employee' : 'Mobile Companion')) : '';

        return `
            <div class="guide-pill-card ${isActive ? 'active' : ''} ${isLocked ? 'is-locked' : ''}" data-guide-id="${escapeHtml(id)}">
                <div class="guide-pill-top">
                    <span class="guide-pill-icon">${g.icon || '📖'}</span>
                    <span class="guide-pill-status-tag ${statusClass}">${statusText}</span>
                </div>
                <div class="guide-pill-title">${escapeHtml(g.title)}</div>
                <div class="guide-pill-role">${escapeHtml(roleDisplay)}</div>
            </div>
        `;
    }).join('');

    // Attach click events to guide selector cards
    ribbon.querySelectorAll('.guide-pill-card').forEach(card => {
        card.addEventListener('click', () => {
            const guideId = card.getAttribute('data-guide-id');
            if (guideId && guideId !== activeGuideId) {
                activeGuideId = guideId;
                renderGuideRibbon();
                renderActiveGuide();
            }
        });
    });
}

function renderActiveGuide() {
    if (!helpGuidesData || !helpGuidesData.guides) return;
    const guide = helpGuidesData.guides[activeGuideId];
    if (!guide) return;

    // 1. Update Sidebar
    const sideIcon = document.getElementById('sidebar-guide-icon');
    const sideTitle = document.getElementById('sidebar-guide-title');
    const sideRole = document.getElementById('sidebar-guide-role');
    const partsNav = document.getElementById('help-parts-nav');
    const btnDl = document.getElementById('btn-download-pdf-guide');

    if (sideIcon) sideIcon.textContent = guide.icon || '📘';
    if (sideTitle) sideTitle.textContent = guide.title;
    if (sideRole) {
        sideRole.style.background = '';
        sideRole.style.color = '';
        sideRole.className = 'sidebar-role-badge';
        if (guide.is_locked) {
            sideRole.textContent = '🔒 Encrypted';
            sideRole.classList.add('role-locked');
        } else if (guide.is_current_user) {
            sideRole.textContent = 'Your Active Guide 🔓';
            sideRole.classList.add('role-active');
        } else if (guide.id === 'rms-scanner') {
            sideRole.textContent = 'Companion Mobile App 📱';
            sideRole.classList.add('role-shared');
        } else {
            sideRole.textContent = 'Unlocked 🔓';
            sideRole.classList.add('role-active');
        }
    }

    // PDF Download button state
    if (btnDl) {
        if (guide.pdf_filename && (!guide.is_locked || currentUserRole === 'admin')) {
            btnDl.classList.remove('hidden');
            btnDl.disabled = false;
            btnDl.title = `Download original ${guide.title} PDF`;
            btnDl.innerHTML = `📥 Download PDF Guide`;
            btnDl.onclick = () => {
                window.location.href = `/api/user-guides/download/${encodeURIComponent(guide.id)}`;
            };
        } else {
            btnDl.classList.add('hidden');
            btnDl.onclick = null;
        }
    }

    // 2. Populate Sidebar Parts Nav & Content Canvas
    const canvas = document.getElementById('help-content-canvas');
    if (!canvas) return;

    if (guide.is_locked) {
        // Locked state
        if (partsNav) {
            partsNav.innerHTML = `
                <div style="padding: 10px; font-size: 12px; color: var(--text-secondary); text-align: center;">
                    🔒 Guide contents are encrypted. Unlock below with account credentials to view parts.
                </div>
            `;
        }

        canvas.innerHTML = `
            <div class="locked-shield-card">
                <span class="shield-lock-icon">🔒</span>
                <h3 class="shield-title">Guide Encrypted & Access Locked</h3>
                <div class="shield-subtitle">Restricted to @${escapeHtml(guide.owner)} (${escapeHtml(guide.role || 'Staff')})</div>
                <p class="shield-desc">
                    This guide contains confidential operational procedures. It is cryptographically locked with <strong>${escapeHtml(guide.cipher_algo || 'AES/CTR-PBKDF2')}</strong> so only the authenticated user (@${escapeHtml(guide.owner)}) can access its details.
                </p>
                <div class="cipher-meta-box">
                    <div><strong>Algorithm:</strong> ${escapeHtml(guide.cipher_algo || 'AES/CTR-PBKDF2-HMAC-SHA256')}</div>
                    <div><strong>Ciphertext Preview:</strong> <span class="cipher-preview-text">${escapeHtml(guide.cipher_preview || 'ENCRYPTED_BLOB')}</span></div>
                    <div><strong>Access Status:</strong> Encrypted payload delivered by server</div>
                </div>
                <form class="shield-unlock-form" id="form-unlock-guide">
                    <input type="password" id="input-unlock-password" placeholder="Enter password for @${escapeHtml(guide.owner)} to decrypt..." autocomplete="current-password" required />
                    <button type="submit" class="btn btn-primary" id="btn-submit-unlock" style="width: auto; white-space: nowrap;">
                        🔓 Decrypt & View
                    </button>
                </form>
                <div id="shield-unlock-error" class="shield-error hidden"></div>
            </div>
        `;

        const unlockForm = document.getElementById('form-unlock-guide');
        if (unlockForm) {
            unlockForm.addEventListener('submit', (e) => {
                e.preventDefault();
                const pwdInput = document.getElementById('input-unlock-password');
                const errDiv = document.getElementById('shield-unlock-error');
                const btnSubmit = document.getElementById('btn-submit-unlock');
                if (!pwdInput) return;

                const pwd = pwdInput.value.trim();
                if (!pwd) return;

                if (btnSubmit) {
                    btnSubmit.disabled = true;
                    btnSubmit.textContent = 'Decrypting...';
                }
                if (errDiv) errDiv.classList.add('hidden');

                fetch('/api/help-guides/unlock', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        guide_id: guide.id,
                        password: pwd
                    })
                })
                .then(res => res.json())
                .then(data => {
                    if (data.success && data.guide) {
                        helpGuidesData.guides[guide.id] = data.guide;
                        updateHelpUserStatus(helpGuidesData);
                        renderGuideRibbon();
                        renderActiveGuide();
                        showToast("Guide Decrypted", `Successfully unlocked ${data.guide.title}!`, null, false);
                    } else {
                        if (errDiv) {
                            errDiv.textContent = data.error || 'Incorrect password. Access denied.';
                            errDiv.classList.remove('hidden');
                        }
                        if (btnSubmit) {
                            btnSubmit.disabled = false;
                            btnSubmit.textContent = '🔓 Decrypt & View';
                        }
                    }
                })
                .catch(err => {
                    console.error("Unlock error:", err);
                    if (errDiv) {
                        errDiv.textContent = 'Failed to connect to server.';
                        errDiv.classList.remove('hidden');
                    }
                    if (btnSubmit) {
                        btnSubmit.disabled = false;
                        btnSubmit.textContent = '🔓 Decrypt & View';
                    }
                });
            });
        }
        return;
    }

    // Unlocked Guide Rendering
    let partsNavHtml = `
        <button class="part-nav-btn active" data-target="guide-sec-overview">
            <span class="part-nav-number">★</span> Overview & Scope
        </button>
    `;

    let canvasHtml = '';

    // Render Overview
    if (guide.overview) {
        canvasHtml += `
            <section class="guide-overview-card" id="guide-sec-overview">
                <div class="overview-header">
                    <div class="overview-title">
                        <h3>${escapeHtml(guide.title)}</h3>
                        <p class="overview-summary">${escapeHtml(guide.overview.summary || '')}</p>
                    </div>
                    <span class="overview-badge">${escapeHtml(guide.badge || guide.role)}</span>
                </div>
                ${guide.overview.what_you_can_do && guide.overview.what_you_can_do.length ? `
                    <div class="overview-scope-box">
                        <div class="scope-title">What you can do with this sign-in</div>
                        <ul class="scope-list">
                            ${guide.overview.what_you_can_do.map(item => `<li>${escapeHtml(item)}</li>`).join('')}
                        </ul>
                    </div>
                ` : ''}
            </section>
        `;
    }

    // Special RMS Scanner Hero section
    if (guide.id === 'rms-scanner' && guide.credentials) {
        canvasHtml += `
            <section class="scanner-hero-card">
                <div class="scanner-hero-header">
                    <div>
                        <h3 style="font-size: 18px; margin-bottom: 4px;">RMS Mobile Web Scanner</h3>
                        <p style="font-size: 13px; color: var(--text-secondary);">Direct mobile access URL & credentials for phone barcode capture:</p>
                    </div>
                    <a href="${escapeHtml(guide.tool_url)}" target="_blank" rel="noopener noreferrer" class="btn btn-primary btn-sm" style="white-space: nowrap;">
                        🚀 Open ${escapeHtml(guide.tool_url)} ↗
                    </a>
                </div>
                <div class="scanner-credentials-box">
                    <div class="cred-item">
                        <span class="cred-label">Scanner Username</span>
                        <div class="cred-value-wrap">
                            <span class="cred-value">${escapeHtml(guide.credentials.username)}</span>
                            <button class="btn-copy-cred" onclick="copyCredText('${escapeHtml(guide.credentials.username)}', this)">📋 Copy</button>
                        </div>
                    </div>
                    <div class="cred-item">
                        <span class="cred-label">Scanner Password</span>
                        <div class="cred-value-wrap">
                            <span class="cred-value">${escapeHtml(guide.credentials.password)}</span>
                            <button class="btn-copy-cred" onclick="copyCredText('${escapeHtml(guide.credentials.password)}', this)">📋 Copy</button>
                        </div>
                    </div>
                </div>
            </section>
        `;
    }

    // Render Parts
    if (guide.parts && Array.isArray(guide.parts)) {
        guide.parts.forEach((part, pIdx) => {
            const partSecId = `guide-sec-${part.id || ('part-' + (pIdx + 1))}`;
            partsNavHtml += `
                <button class="part-nav-btn" data-target="${partSecId}">
                    <span class="part-nav-number">${pIdx + 1}</span>
                    <span style="overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">${escapeHtml(part.title.replace(/^Part \d+ · /, ''))}</span>
                </button>
            `;

            canvasHtml += `
                <section class="guide-part-section" id="${partSecId}">
                    <div class="part-header">
                        <h3>${escapeHtml(part.title)}</h3>
                        ${part.description ? `<p class="part-intro">${escapeHtml(part.description)}</p>` : ''}
                    </div>
            `;

            // Steps
            if (part.steps && Array.isArray(part.steps)) {
                part.steps.forEach(step => {
                    canvasHtml += `
                        <div class="guide-step-card searchable-card">
                            <div class="step-header">
                                <span class="step-badge">${step.step_number}</span>
                                <h4 class="step-title">${escapeHtml(step.title)}</h4>
                            </div>
                            <div class="step-desc">${escapeHtml(step.description)}</div>
                            ${step.image ? `
                                <div class="guide-step-image-wrap" style="margin: 12px 0; border: 1.5px solid var(--card-border); border-radius: 10px; overflow: hidden; background: #0f172a; box-shadow: 0 4px 14px rgba(0,0,0,0.15);">
                                    <img src="${escapeHtml(step.image)}" alt="${escapeHtml(step.title)}" style="width: 100%; height: auto; display: block; max-height: 480px; object-fit: contain; cursor: pointer; transition: opacity 0.2s;" onclick="window.open('${escapeHtml(step.image)}', '_blank')" title="Click to view full resolution in new tab" />
                                    ${step.image_caption ? `
                                        <div style="padding: 8px 14px; font-size: 12px; color: var(--text-secondary); background: var(--bg-secondary); border-top: 1px solid var(--card-border); display: flex; align-items: center; justify-content: space-between;">
                                            <span>📷 <strong>Screenshot:</strong> ${escapeHtml(step.image_caption)}</span>
                                            <span style="font-size: 11px; opacity: 0.8;">Click image to expand ↗</span>
                                        </div>
                                    ` : ''}
                                </div>
                            ` : ''}
                            ${step.buttons && Array.isArray(step.buttons) ? `
                                <div class="guide-buttons-box" style="margin: 12px 0; background: var(--input-bg); border: 1px solid var(--input-border); border-radius: 10px; padding: 12px 16px;">
                                    <div style="font-size: 13px; font-weight: 700; color: var(--text-primary); margin-bottom: 10px; display: flex; align-items: center; gap: 6px;">
                                        <span>🎛️</span> Functionality of Buttons & Controls:
                                    </div>
                                    <div style="display: flex; flex-direction: column; gap: 8px;">
                                        ${step.buttons.map(b => `
                                            <div style="display: flex; flex-wrap: wrap; gap: 10px; align-items: baseline; font-size: 12.5px; padding: 6px 0; border-bottom: 1px dashed var(--card-border);">
                                                <div style="min-width: 180px;">
                                                    <span style="font-weight: 700; display: inline-flex; align-items: center; gap: 4px; padding: 3px 10px; border-radius: 6px; font-size: 12px; background: var(--bg-secondary); border: 1px solid var(--card-border); color: var(--text-primary);">${escapeHtml(b.name || b.label)}</span>
                                                </div>
                                                <div style="color: var(--text-secondary); line-height: 1.45; flex: 1; min-width: 240px;">${escapeHtml(b.description || b.action)}</div>
                                            </div>
                                        `).join('')}
                                    </div>
                                </div>
                            ` : ''}
                            ${step.action_link ? `
                                <div style="padding-left: 40px;">
                                    <a href="${escapeHtml(step.action_link)}" target="_blank" rel="noopener noreferrer" class="btn btn-secondary btn-sm" style="display: inline-flex; align-items: center; gap: 6px;">
                                        🔗 Visit ${escapeHtml(step.action_link)} ↗
                                    </a>
                                </div>
                            ` : ''}
                            ${step.tip ? `
                                <div class="guide-tip-box">
                                    <span class="tip-label">💡 TIP</span>
                                    <span>${escapeHtml(step.tip)}</span>
                                </div>
                            ` : ''}
                            ${step.note ? `
                                <div class="guide-note-box">
                                    <span class="note-label">⚠️ NOTE</span>
                                    <span>${escapeHtml(step.note)}</span>
                                </div>
                            ` : ''}
                        </div>
                    `;
                });
            }

            // Quick Reference Table
            if (part.quick_reference && Array.isArray(part.quick_reference)) {
                canvasHtml += `
                    <div class="searchable-card" style="margin-top: 8px;">
                        <h4 style="font-size: 15px; margin-bottom: 8px; color: var(--text-primary);">Quick Reference Lookup</h4>
                        <table class="guide-quick-ref-table">
                            <thead>
                                <tr>
                                    <th>If you want to...</th>
                                    <th>Do this</th>
                                </tr>
                            </thead>
                            <tbody>
                                ${part.quick_reference.map(qr => `
                                    <tr>
                                        <td>${escapeHtml(qr.action)}</td>
                                        <td>${escapeHtml(qr.instructions)}</td>
                                    </tr>
                                `).join('')}
                            </tbody>
                        </table>
                    </div>
                `;
            }

            // Troubleshooting
            if (part.troubleshooting && Array.isArray(part.troubleshooting)) {
                canvasHtml += `
                    <div class="searchable-card" style="margin-top: 14px;">
                        <h4 style="font-size: 15px; margin-bottom: 10px; color: var(--text-primary); display: flex; align-items: center; gap: 6px;">
                            <span>🛠️</span> Troubleshooting & Solutions
                        </h4>
                        <div class="guide-troubleshoot-list">
                            ${part.troubleshooting.map(tb => `
                                <div class="guide-troubleshoot-item">
                                    <div class="troubleshoot-issue">
                                        <span>❗</span>
                                        <span>${escapeHtml(tb.issue)}</span>
                                    </div>
                                    <div class="troubleshoot-solution">${escapeHtml(tb.solution)}</div>
                                </div>
                            `).join('')}
                        </div>
                    </div>
                `;
            }

            canvasHtml += `</section>`;
        });
    }

    if (partsNav) partsNav.innerHTML = partsNavHtml;
    canvas.innerHTML = canvasHtml;

    // Attach Sidebar Navigation clicks
    if (partsNav) {
        partsNav.querySelectorAll('.part-nav-btn').forEach(btn => {
            btn.addEventListener('click', () => {
                partsNav.querySelectorAll('.part-nav-btn').forEach(b => b.classList.remove('active'));
                btn.classList.add('active');
                const targetId = btn.getAttribute('data-target');
                const targetEl = document.getElementById(targetId);
                if (targetEl) {
                    targetEl.scrollIntoView({ behavior: 'smooth', block: 'start' });
                }
            });
        });
    }

    // Apply live search or filter if already typed
    applyHelpFiltersAndSearch();
}

function initHelpSearchAndFilters() {
    const searchInput = document.getElementById('help-search-input');
    const searchClear = document.getElementById('help-search-clear');

    if (searchInput && !searchInput.dataset.initialized) {
        searchInput.dataset.initialized = 'true';
        searchInput.addEventListener('input', (e) => {
            currentHelpSearchQuery = e.target.value.trim();
            if (searchClear) {
                if (currentHelpSearchQuery) searchClear.classList.remove('hidden');
                else searchClear.classList.add('hidden');
            }
            clearTimeout(helpSearchDebounceTimer);
            helpSearchDebounceTimer = setTimeout(() => {
                applyHelpFiltersAndSearch();
            }, 150);
        });
    }

    if (searchClear && !searchClear.dataset.initialized) {
        searchClear.dataset.initialized = 'true';
        searchClear.addEventListener('click', () => {
            if (searchInput) {
                searchInput.value = '';
                currentHelpSearchQuery = '';
                searchClear.classList.add('hidden');
                applyHelpFiltersAndSearch();
            }
        });
    }
}

function applyHelpFiltersAndSearch() {
    const canvas = document.getElementById('help-content-canvas');
    if (!canvas) return;

    const cards = canvas.querySelectorAll('.searchable-card, .guide-step-card, .guide-overview-card');
    const query = (currentHelpSearchQuery || '').toLowerCase();

    cards.forEach(card => {
        const text = (card.textContent || '').toLowerCase();
        let matchesQuery = true;
        if (query) {
            matchesQuery = text.includes(query);
        }

        if (matchesQuery) {
            card.style.display = '';
        } else {
            card.style.display = 'none';
        }
    });
}

function copyCredText(text, btn) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(() => {
            const orig = btn.textContent;
            btn.textContent = '✓ Copied!';
            btn.style.color = '#10b981';
            setTimeout(() => {
                btn.textContent = orig;
                btn.style.color = '';
            }, 1500);
        });
    } else {
        const temp = document.createElement('textarea');
        temp.value = text;
        document.body.appendChild(temp);
        temp.select();
        document.execCommand('copy');
        document.body.removeChild(temp);
        const orig = btn.textContent;
        btn.textContent = '✓ Copied!';
        btn.style.color = '#10b981';
        setTimeout(() => {
            btn.textContent = orig;
            btn.style.color = '';
        }, 1500);
    }
}

// ==========================================================================
// Pending Orders Module (Admin Only)
// ==========================================================================
let currentPendingOrders = [];
let activeViewingPendingOrder = null;
let activeViewingOlderVersion = null;

function initPendingOrdersModule() {
    const toggleBtn = document.getElementById('pending-orders-toggle');
    const content = document.getElementById('pending-orders-content');
    const arrow = document.getElementById('pending-accordion-arrow');
    const btnRefresh = document.getElementById('btn-refresh-pending');

    if (toggleBtn && content && arrow) {
        toggleBtn.addEventListener('click', (e) => {
            if (e.target.closest('#btn-refresh-pending')) return;
            const isHidden = content.classList.contains('hidden');
            if (isHidden) {
                content.classList.remove('hidden');
                arrow.classList.add('open');
                loadPendingOrders();
            } else {
                content.classList.add('hidden');
                arrow.classList.remove('open');
            }
        });
    }

    if (btnRefresh) {
        btnRefresh.addEventListener('click', (e) => {
            e.stopPropagation();
            loadPendingOrders(true);
        });
    }

    // Modal listeners
    const modal = document.getElementById('pending-details-modal');
    const btnCloseModal = document.getElementById('btn-close-pending-modal');
    const btnModalLoad = document.getElementById('btn-modal-load-to-form');
    const btnModalAccept = document.getElementById('btn-modal-accept');
    const btnModalDelete = document.getElementById('btn-modal-delete');

    // View mode toggle listeners
    const btnToggleDiff = document.getElementById('btn-toggle-diff-view');
    const btnToggleSingle = document.getElementById('btn-toggle-single-view');
    const diffView = document.getElementById('modal-diff-view');
    const singleView = document.getElementById('modal-single-view');

    if (btnToggleDiff && btnToggleSingle && diffView && singleView) {
        btnToggleDiff.addEventListener('click', () => {
            btnToggleDiff.style.background = '#ffffff';
            btnToggleDiff.style.color = '#0f172a';
            btnToggleDiff.style.fontWeight = '700';
            btnToggleDiff.style.boxShadow = '0 1px 2px rgba(0,0,0,0.06)';

            btnToggleSingle.style.background = 'transparent';
            btnToggleSingle.style.color = '#64748b';
            btnToggleSingle.style.fontWeight = '600';
            btnToggleSingle.style.boxShadow = 'none';

            diffView.classList.remove('hidden');
            singleView.classList.add('hidden');
        });

        btnToggleSingle.addEventListener('click', () => {
            btnToggleSingle.style.background = '#ffffff';
            btnToggleSingle.style.color = '#0f172a';
            btnToggleSingle.style.fontWeight = '700';
            btnToggleSingle.style.boxShadow = '0 1px 2px rgba(0,0,0,0.06)';

            btnToggleDiff.style.background = 'transparent';
            btnToggleDiff.style.color = '#64748b';
            btnToggleDiff.style.fontWeight = '600';
            btnToggleDiff.style.boxShadow = 'none';

            singleView.classList.remove('hidden');
            diffView.classList.add('hidden');
        });
    }

    const verifyCheckbox = document.getElementById('modal-verify-checkbox');
    const verifyLabel = document.getElementById('modal-verify-label');

    if (verifyCheckbox) {
        verifyCheckbox.addEventListener('change', () => {
            if (verifyCheckbox.checked) {
                if (btnModalAccept) {
                    btnModalAccept.disabled = false;
                    btnModalAccept.style.opacity = '1';
                    btnModalAccept.style.cursor = 'pointer';
                    btnModalAccept.title = '';
                }
                if (verifyLabel) {
                    verifyLabel.style.background = '#f0fdf4';
                    verifyLabel.style.borderColor = '#22c55e';
                    verifyLabel.style.color = '#15803d';
                }
            } else {
                if (btnModalAccept) {
                    btnModalAccept.disabled = true;
                    btnModalAccept.style.opacity = '0.5';
                    btnModalAccept.style.cursor = 'not-allowed';
                    btnModalAccept.title = 'Please check the verification checkbox to confirm the PO data before accepting.';
                }
                if (verifyLabel) {
                    verifyLabel.style.background = '#ffffff';
                    verifyLabel.style.borderColor = '#cbd5e1';
                    verifyLabel.style.color = '#1e293b';
                }
            }
        });
    }

    if (btnCloseModal && modal) {
        const handleCloseModal = () => {
            modal.classList.add('hidden');
            const pdfIframe = document.getElementById('modal-pdf-iframe');
            if (pdfIframe) pdfIframe.src = 'about:blank';
        };
        btnCloseModal.addEventListener('click', handleCloseModal);
        modal.addEventListener('click', (e) => {
            if (e.target === modal) handleCloseModal();
        });
    }

    if (btnModalLoad) {
        btnModalLoad.addEventListener('click', () => {
            if (activeViewingPendingOrder) {
                populateFormFromPendingOrder(activeViewingPendingOrder);
                if (modal) modal.classList.add('hidden');
                showToast("Order Loaded", `PO #${activeViewingPendingOrder.customer_po} loaded into order entry form.`, null, false);
            }
        });
    }

    if (btnModalAccept) {
        btnModalAccept.addEventListener('click', () => {
            const vCheck = document.getElementById('modal-verify-checkbox');
            if (vCheck && !vCheck.checked) {
                showToast("Verification Required", "Please check the verification checkbox to confirm you have reviewed the customer PO document.", null, true);
                return;
            }
            if (activeViewingPendingOrder) {
                const isUpdated = activeViewingPendingOrder.is_updated === true || !!activeViewingOlderVersion;
                handleAcceptPendingOrder(activeViewingPendingOrder.id || activeViewingPendingOrder._id || activeViewingPendingOrder.customer_po, isUpdated);
            }
        });
    }

    if (btnModalDelete) {
        btnModalDelete.addEventListener('click', () => {
            if (activeViewingPendingOrder) {
                handleDeletePendingOrder(activeViewingPendingOrder.id || activeViewingPendingOrder._id || activeViewingPendingOrder.customer_po);
            }
        });
    }
}

function loadPendingOrders(showFeedback = false) {
    if (currentUserRole !== 'admin') return;

    const badge = document.getElementById('pending-orders-badge');
    const emptyState = document.getElementById('pending-orders-empty');
    const tableContainer = document.getElementById('pending-orders-table-container');
    const tbody = document.getElementById('pending-orders-tbody');

    if (showFeedback) {
        showToast("Pending Orders", "Refreshing pending orders...", null, false);
    }

    fetch('/api/pending-orders')
        .then(res => {
            if (!res.ok) {
                if (res.status === 403) return { success: false, pending_orders: [] };
                return res.json().then(e => { throw new Error(e.error || 'Failed to load pending orders'); });
            }
            return res.json();
        })
        .then(data => {
            if (!data.success) return;
            currentPendingOrders = data.pending_orders || [];

            const count = currentPendingOrders.length;
            if (badge) {
                badge.textContent = `${count} Pending`;
                badge.style.background = count > 0 ? '#fef3c7' : '#e0f2fe';
                badge.style.color = count > 0 ? '#b45309' : '#0369a1';
            }

            if (!tbody) return;
            tbody.innerHTML = '';

            if (count === 0) {
                if (emptyState) emptyState.classList.remove('hidden');
                if (tableContainer) tableContainer.classList.add('hidden');
                return;
            }

            if (emptyState) emptyState.classList.add('hidden');
            if (tableContainer) tableContainer.classList.remove('hidden');

            currentPendingOrders.forEach(order => {
                const tr = document.createElement('tr');
                const custName = (order.customer || '').toUpperCase();
                const isGe = custName.includes('GE');
                const custBadgeClass = isGe ? 'badge-customer-ge' : 'badge-customer-jord';

                const isExistingOrUpdated = (order.is_updated === true || order.has_existing_record === true);
                const hasDiff = (order.has_difference !== false && order.is_identical !== true);

                let statusBadge = '';
                if (isExistingOrUpdated) {
                    if (hasDiff) {
                        statusBadge = `<span class="badge-status-updated">⚠️ Revision / Updated</span>`;
                    } else {
                        statusBadge = `<span class="badge-status-existing">⚠️ Existing</span>`;
                    }
                } else {
                    statusBadge = `<span class="badge-status-new">New RFQ / PO</span>`;
                }

                const itemsCount = (order.items && Array.isArray(order.items)) ? order.items.length : 0;
                const poId = order.id || order._id || order.customer_po;

                let actionButtonsHtml = '';
                if (isExistingOrUpdated && hasDiff) {
                    actionButtonsHtml = `
                        <button type="button" class="btn-action-diff" data-po="${escapeHtml(poId)}">🔍 Review Difference</button>
                        <button type="button" class="btn-action-delete" data-po="${escapeHtml(poId)}">🗑️ Delete</button>
                    `;
                } else if (isExistingOrUpdated && !hasDiff) {
                    actionButtonsHtml = `
                        <button type="button" class="btn-action-view" data-po="${escapeHtml(poId)}">👁️ View Details</button>
                        <button type="button" class="btn-action-accept" data-po="${escapeHtml(poId)}">✅ Accept</button>
                        <button type="button" class="btn-action-delete" data-po="${escapeHtml(poId)}">🗑️ Delete</button>
                    `;
                } else {
                    actionButtonsHtml = `
                        <button type="button" class="btn-action-verify" data-po="${escapeHtml(poId)}">🔍 Verify & Accept</button>
                        <button type="button" class="btn-action-delete" data-po="${escapeHtml(poId)}">🗑️ Delete</button>
                    `;
                }

                tr.innerHTML = `
                    <td><span class="${custBadgeClass}">${escapeHtml(order.customer || 'Unknown')}</span></td>
                    <td style="font-weight: 700; color: #0f172a;">${escapeHtml(order.customer_po || '-')}</td>
                    <td>${escapeHtml(order.received_date || order.outbound_date || '-')}</td>
                    <td>${escapeHtml(order.need_by_date || '-')}</td>
                    <td style="text-align: center;"><span style="font-weight: 600;">${itemsCount}</span> item${itemsCount === 1 ? '' : 's'}</td>
                    <td>${statusBadge}</td>
                    <td style="text-align: right; white-space: nowrap;">
                        <div class="pending-actions-cell">${actionButtonsHtml}</div>
                    </td>
                `;

                // Row action buttons
                const btnDiff = tr.querySelector('.btn-action-diff');
                const btnView = tr.querySelector('.btn-action-view');
                const btnVerify = tr.querySelector('.btn-action-verify');
                const btnAccept = tr.querySelector('.btn-action-accept');
                const btnDelete = tr.querySelector('.btn-action-delete');

                if (btnDiff) {
                    btnDiff.addEventListener('click', () => openPendingOrderDetailsModal(order, 'diff'));
                }
                if (btnView) {
                    btnView.addEventListener('click', () => openPendingOrderDetailsModal(order, 'single'));
                }
                if (btnVerify) {
                    btnVerify.addEventListener('click', () => openPendingOrderDetailsModal(order, 'single'));
                }
                if (btnAccept) {
                    btnAccept.addEventListener('click', () => {
                        if (!isExistingOrUpdated) {
                            openPendingOrderDetailsModal(order, 'single');
                        } else {
                            handleAcceptPendingOrder(poId, isExistingOrUpdated);
                        }
                    });
                }
                if (btnDelete) {
                    btnDelete.addEventListener('click', () => handleDeletePendingOrder(poId));
                }

                tbody.appendChild(tr);
            });
        })
        .catch(err => {
            console.error("Error loading pending orders:", err);
        });
}

function formatDiffHtml(oldVal, newVal, isMultiline = false) {
    const sOld = String(oldVal || '').trim();
    const sNew = String(newVal || '').trim();
    if (sOld === sNew) {
        return sNew ? escapeHtml(sNew) : '-';
    }
    if (!sNew) {
        return `<span style="color: #94a3b8; font-style: italic;">(Cleared)</span>`;
    }
    return `<span class="diff-val-added">${escapeHtml(sNew)}</span>`;
}

function computeItemsDiff(olderItems = [], newerItems = []) {
    const diffRows = [];
    const usedNewIndices = new Set();
    const usedOldIndices = new Set();

    const norm = s => String(s || '').trim().toLowerCase();

    // Pass 1: Match by exact part_no if both non-empty
    olderItems.forEach((oldIt, oldIdx) => {
        const oldPart = norm(oldIt.part_no || oldIt.item_code);
        if (!oldPart) return;
        const newIdx = newerItems.findIndex((newIt, idx) => {
            if (usedNewIndices.has(idx)) return false;
            return norm(newIt.part_no || newIt.item_code) === oldPart;
        });
        if (newIdx !== -1) {
            usedOldIndices.add(oldIdx);
            usedNewIndices.add(newIdx);
            diffRows.push({
                oldItem: oldIt,
                newItem: newerItems[newIdx],
                matchType: 'part_no'
            });
        }
    });

    // Pass 2: Match remaining by line_num
    olderItems.forEach((oldIt, oldIdx) => {
        if (usedOldIndices.has(oldIdx)) return;
        const oldLine = norm(oldIt.line_num);
        if (!oldLine) return;
        const newIdx = newerItems.findIndex((newIt, idx) => {
            if (usedNewIndices.has(idx)) return false;
            const newLine = norm(newIt.line_num);
            return newLine && (newLine === oldLine || (parseInt(newLine, 10) === parseInt(oldLine, 10) && !isNaN(parseInt(newLine, 10))));
        });
        if (newIdx !== -1) {
            usedOldIndices.add(oldIdx);
            usedNewIndices.add(newIdx);
            diffRows.push({
                oldItem: oldIt,
                newItem: newerItems[newIdx],
                matchType: 'line_num'
            });
        }
    });

    // Pass 3: Remaining old items are REMOVED
    olderItems.forEach((oldIt, oldIdx) => {
        if (!usedOldIndices.has(oldIdx)) {
            diffRows.push({
                oldItem: oldIt,
                newItem: null,
                status: 'removed'
            });
        }
    });

    // Pass 4: Remaining new items are ADDED
    newerItems.forEach((newIt, newIdx) => {
        if (!usedNewIndices.has(newIdx)) {
            diffRows.push({
                oldItem: null,
                newItem: newIt,
                status: 'added'
            });
        }
    });

    // Classify matched items as 'same' or 'modified'
    diffRows.forEach(row => {
        if (row.status) return; // already marked 'added' or 'removed'
        const o = row.oldItem;
        const n = row.newItem;
        const oQty = String(o.qty || o.quantity || o.customer_qty || '1').trim();
        const nQty = String(n.qty || n.quantity || n.customer_qty || '1').trim();
        const oDesc = norm(o.desc || o.description || o.customer_description);
        const nDesc = norm(n.desc || n.description || n.customer_description);
        const oPart = norm(o.part_no || o.item_code);
        const nPart = norm(n.part_no || n.item_code);

        if (oQty !== nQty || oDesc !== nDesc || oPart !== nPart) {
            row.status = 'modified';
            row.qtyChanged = (oQty !== nQty);
            row.descChanged = (oDesc !== nDesc);
            row.partChanged = (oPart !== nPart);
        } else {
            row.status = 'same';
        }
    });

    return diffRows;
}

function checkPoHasDifferences(older, newer) {
    if (!older || !newer) return false;

    const norm = s => String(s || '').replace(/\r\n/g, '\n').replace(/\s+/g, ' ').trim().toLowerCase();

    // Check key fields
    if (norm(older.customer) !== norm(newer.customer)) return true;
    if (norm(older.customer_po) !== norm(newer.customer_po)) return true;

    const oDate = norm(older.received_date || older.outbound_date);
    const nDate = norm(newer.received_date || newer.outbound_date);
    if (oDate && nDate && oDate !== nDate) return true;

    const oNeed = norm(older.need_by_date);
    const nNeed = norm(newer.need_by_date);
    if (oNeed && nNeed && oNeed !== nNeed) return true;

    const oContact = norm(older.customer_contact);
    const nContact = norm(newer.customer_contact);
    if (oContact && nContact && oContact !== nContact) return true;

    const oShip = norm(older.ship_to);
    const nShip = norm(newer.ship_to);
    if (oShip && nShip && oShip !== nShip) return true;

    const oNotes = norm(older.notes);
    const nNotes = norm(newer.notes || newer.outbound_notes);
    if (oNotes && nNotes && oNotes !== nNotes) return true;

    const olderItems = older.items || [];
    const newerItems = newer.items || [];
    if (olderItems.length !== newerItems.length) return true;

    const diffRows = computeItemsDiff(olderItems, newerItems);
    const hasItemDiff = diffRows.some(r => r.status === 'added' || r.status === 'removed' || r.status === 'modified');
    if (hasItemDiff) return true;

    return false;
}

function openPendingOrderDetailsModal(order, requestedMode = 'auto') {
    activeViewingPendingOrder = order;
    activeViewingOlderVersion = null;

    const modal = document.getElementById('pending-details-modal');
    if (!modal) return;

    const poId = order.id || order._id || order.customer_po;
    document.getElementById('modal-po-title').textContent = `Purchase Order #${order.customer_po || ''}`;

    const diffBanner = document.getElementById('modal-diff-banner');
    const viewToggle = document.getElementById('modal-view-mode-toggle');
    const diffView = document.getElementById('modal-diff-view');
    const singleView = document.getElementById('modal-single-view');
    const btnToggleDiff = document.getElementById('btn-toggle-diff-view');
    const btnToggleSingle = document.getElementById('btn-toggle-single-view');
    const btnModalAccept = document.getElementById('btn-modal-accept');

    function setViewMode(mode) {
        if (mode === 'diff') {
            if (btnToggleDiff) {
                btnToggleDiff.style.background = '#ffffff';
                btnToggleDiff.style.color = '#0f172a';
                btnToggleDiff.style.fontWeight = '700';
                btnToggleDiff.style.boxShadow = '0 1px 2px rgba(0,0,0,0.06)';
            }
            if (btnToggleSingle) {
                btnToggleSingle.style.background = 'transparent';
                btnToggleSingle.style.color = '#64748b';
                btnToggleSingle.style.fontWeight = '600';
                btnToggleSingle.style.boxShadow = 'none';
            }
            if (diffView) diffView.classList.remove('hidden');
            if (singleView) singleView.classList.add('hidden');
        } else {
            if (btnToggleSingle) {
                btnToggleSingle.style.background = '#ffffff';
                btnToggleSingle.style.color = '#0f172a';
                btnToggleSingle.style.fontWeight = '700';
                btnToggleSingle.style.boxShadow = '0 1px 2px rgba(0,0,0,0.06)';
            }
            if (btnToggleDiff) {
                btnToggleDiff.style.background = 'transparent';
                btnToggleDiff.style.color = '#64748b';
                btnToggleDiff.style.fontWeight = '600';
                btnToggleDiff.style.boxShadow = 'none';
            }
            if (singleView) singleView.classList.remove('hidden');
            if (diffView) diffView.classList.add('hidden');
        }
    }

    // Reset verification checkbox and accept button on modal open
    const verifyCheckbox = document.getElementById('modal-verify-checkbox');
    const verifyLabel = document.getElementById('modal-verify-label');
    if (verifyCheckbox) verifyCheckbox.checked = false;
    if (verifyLabel) {
        verifyLabel.style.background = '#ffffff';
        verifyLabel.style.borderColor = '#cbd5e1';
        verifyLabel.style.color = '#1e293b';
    }
    if (btnModalAccept) {
        btnModalAccept.disabled = true;
        btnModalAccept.style.opacity = '0.5';
        btnModalAccept.style.cursor = 'not-allowed';
        btnModalAccept.title = 'Please check the verification checkbox to confirm the PO data before accepting.';
    }

    // Populate Standard Single View fields
    function populateSingleView(currOrder) {
        document.getElementById('modal-customer').textContent = currOrder.customer || '-';
        document.getElementById('modal-customer-po').textContent = currOrder.customer_po || '-';
        document.getElementById('modal-received-date').textContent = currOrder.received_date || currOrder.outbound_date || '-';
        document.getElementById('modal-need-by-date').textContent = currOrder.need_by_date || '-';
        document.getElementById('modal-contact').textContent = currOrder.customer_contact || '-';
        document.getElementById('modal-ship-to').textContent = currOrder.ship_to || '-';
        document.getElementById('modal-notes').textContent = currOrder.notes || currOrder.outbound_notes || '-';

        // Load PDF preview in iframe with navigation panel (thumbnails/page count) collapsed
        const pdfUrl = `/api/pending-orders/${encodeURIComponent(poId)}/pdf`;
        const pdfPreviewUrl = `${pdfUrl}#navpanes=0&pagemode=none`;
        const pdfFilename = currOrder.pdf_filename || `${poId}.pdf`;
        const pdfFilenameEl = document.getElementById('modal-pdf-filename');
        const pdfPopout = document.getElementById('modal-pdf-popout');
        const pdfIframe = document.getElementById('modal-pdf-iframe');
        const pdfUnavailable = document.getElementById('modal-pdf-unavailable');
        const pdfFallbackBtn = document.getElementById('modal-pdf-fallback-btn');
        const pdfUnavailableMsg = document.getElementById('modal-pdf-unavailable-msg');

        if (pdfFilenameEl) pdfFilenameEl.textContent = pdfFilename;
        if (pdfPopout) pdfPopout.href = pdfPreviewUrl;
        if (pdfFallbackBtn) pdfFallbackBtn.href = pdfPreviewUrl;

        if (pdfIframe) {
            pdfIframe.classList.remove('hidden');
            if (pdfUnavailable) pdfUnavailable.classList.add('hidden');
            pdfIframe.src = pdfPreviewUrl;
            pdfIframe.onerror = () => {
                pdfIframe.classList.add('hidden');
                if (pdfUnavailable) {
                    pdfUnavailable.classList.remove('hidden');
                    if (pdfUnavailableMsg) pdfUnavailableMsg.textContent = `Could not load inline preview for ${pdfFilename}.`;
                }
            };
        }

        const items = currOrder.items || [];
        document.getElementById('modal-items-count').textContent = items.length;
        const itemsTbody = document.getElementById('modal-items-tbody');
        if (itemsTbody) {
            itemsTbody.innerHTML = '';
            if (items.length === 0) {
                itemsTbody.innerHTML = `<tr><td colspan="6" style="text-align: center; color: #94a3b8; padding: 14px;">No line items extracted.</td></tr>`;
            } else {
                items.forEach((it, idx) => {
                    const tr = document.createElement('tr');
                    tr.innerHTML = `
                        <td style="text-align: center; font-weight: 600;">${escapeHtml(it.line_num || idx + 1)}</td>
                        <td style="font-weight: 600;">${escapeHtml(it.part_no || '-')}</td>
                        <td>${escapeHtml(it.desc || it.customer_description || '-')}</td>
                        <td style="text-align: center; font-weight: 700; color: #0284c7;">${escapeHtml(it.qty || '1')}</td>
                        <td>${escapeHtml(it.rms_need_by_date || it.need_by_date || '-')}</td>
                        <td style="color: #64748b;">${escapeHtml(it.notes || '-')}</td>
                    `;
                    itemsTbody.appendChild(tr);
                });
            }
        }
    }

    // Populate Side-by-Side Diff View
    function populateDiffView(currOrder, olderOrder) {
        // Source labels
        const oldSrcEl = document.getElementById('diff-older-source');
        if (oldSrcEl) oldSrcEl.textContent = olderOrder.source ? `(${olderOrder.source})` : '(Current in System)';

        const newSrcEl = document.getElementById('diff-newer-source');
        if (newSrcEl) newSrcEl.textContent = '(Latest Updated PO)';

        // Left Panel (Older Version)
        document.getElementById('diff-old-customer').textContent = olderOrder.customer || '-';
        document.getElementById('diff-old-customer-po').textContent = olderOrder.customer_po || '-';
        document.getElementById('diff-old-received-date').textContent = olderOrder.received_date || olderOrder.outbound_date || '-';
        document.getElementById('diff-old-need-by-date').textContent = olderOrder.need_by_date || '-';
        document.getElementById('diff-old-contact').textContent = olderOrder.customer_contact || '-';
        document.getElementById('diff-old-ship-to').textContent = olderOrder.ship_to || '-';
        document.getElementById('diff-old-notes').textContent = olderOrder.notes || '-';

        // Right Panel (Newer Version: shows new values directly in green if changed, no red cutouts)
        const oldRecDate = olderOrder.received_date || olderOrder.outbound_date;
        const newRecDate = currOrder.received_date || currOrder.outbound_date;

        document.getElementById('diff-new-customer').innerHTML = formatDiffHtml(olderOrder.customer, currOrder.customer);
        document.getElementById('diff-new-customer-po').innerHTML = formatDiffHtml(olderOrder.customer_po, currOrder.customer_po);
        document.getElementById('diff-new-received-date').innerHTML = formatDiffHtml(oldRecDate, newRecDate);
        document.getElementById('diff-new-need-by-date').innerHTML = formatDiffHtml(olderOrder.need_by_date, currOrder.need_by_date);
        document.getElementById('diff-new-contact').innerHTML = formatDiffHtml(olderOrder.customer_contact, currOrder.customer_contact);
        document.getElementById('diff-new-ship-to').innerHTML = formatDiffHtml(olderOrder.ship_to, currOrder.ship_to, true);
        document.getElementById('diff-new-notes').innerHTML = formatDiffHtml(olderOrder.notes, currOrder.notes || currOrder.outbound_notes);

        // Line Items Diff
        const olderItems = olderOrder.items || [];
        const newerItems = currOrder.items || [];

        document.getElementById('diff-older-items-count').textContent = olderItems.length;
        document.getElementById('diff-newer-items-count').textContent = newerItems.length;

        const diffItemsTbody = document.getElementById('diff-items-tbody');
        if (diffItemsTbody) {
            diffItemsTbody.innerHTML = '';
            const diffRows = computeItemsDiff(olderItems, newerItems);

            if (diffRows.length === 0) {
                diffItemsTbody.innerHTML = `<tr><td colspan="8" style="text-align: center; color: #94a3b8; padding: 14px;">No line items to compare.</td></tr>`;
            } else {
                diffRows.forEach(row => {
                    const tr = document.createElement('tr');
                    const o = row.oldItem;
                    const n = row.newItem;

                    if (row.status === 'added') {
                        tr.className = 'diff-row-add';
                        const nQty = escapeHtml(n.qty || '1');
                        tr.innerHTML = `
                            <td style="text-align: center; color: #94a3b8;">-</td>
                            <td style="color: #94a3b8; font-style: italic;">(None)</td>
                            <td style="color: #94a3b8; font-style: italic;">(None)</td>
                            <td style="text-align: center; color: #94a3b8; border-right: 2px solid #cbd5e1;">-</td>
                            <td style="text-align: center; font-weight: 700; color: #166534;">${escapeHtml(n.line_num || '+')}</td>
                            <td style="font-weight: 700; color: #166534;"><span class="diff-val-added">${escapeHtml(n.part_no || '-')}</span></td>
                            <td><span class="diff-val-added">${escapeHtml(n.desc || n.customer_description || '-')}</span></td>
                            <td style="text-align: center; white-space: nowrap;"><span class="diff-val-added">${nQty}</span> <span class="diff-tag-added">+ ADDED</span></td>
                        `;
                    } else if (row.status === 'removed') {
                        tr.className = 'diff-row-del';
                        const oQty = escapeHtml(o.qty || '1');
                        tr.innerHTML = `
                            <td style="text-align: center; font-weight: 600;">${escapeHtml(o.line_num || '-')}</td>
                            <td style="font-weight: 600;">${escapeHtml(o.part_no || '-')}</td>
                            <td>${escapeHtml(o.desc || o.customer_description || '-')}</td>
                            <td style="text-align: center; font-weight: 600; border-right: 2px solid #cbd5e1;">${oQty}</td>
                            <td style="text-align: center; color: #94a3b8;">-</td>
                            <td style="color: #94a3b8; font-style: italic;">(None)</td>
                            <td style="color: #94a3b8; font-style: italic;">(None)</td>
                            <td style="text-align: center; color: #94a3b8;">-</td>
                        `;
                    } else if (row.status === 'modified') {
                        tr.className = 'diff-row-mod';
                        const nQty = escapeHtml(n.qty || '1');

                        let partHtml = escapeHtml(n.part_no || '-');
                        if (row.partChanged) {
                            partHtml = `<span class="diff-val-added">${escapeHtml(n.part_no || '-')}</span>`;
                        }

                        let descHtml = escapeHtml(n.desc || n.customer_description || '-');
                        if (row.descChanged) {
                            descHtml = `<span class="diff-val-added">${escapeHtml(n.desc || n.customer_description || '-')}</span>`;
                        }

                        let qtyHtml = nQty;
                        if (row.qtyChanged) {
                            qtyHtml = `<span class="diff-val-added">${nQty}</span> <span class="diff-tag-modified">● Modified</span>`;
                        } else {
                            qtyHtml = `${nQty} <span class="diff-tag-modified">● Modified</span>`;
                        }

                        tr.innerHTML = `
                            <td style="text-align: center; font-weight: 600;">${escapeHtml(o.line_num || '-')}</td>
                            <td style="font-weight: 600;">${escapeHtml(o.part_no || '-')}</td>
                            <td>${escapeHtml(o.desc || o.customer_description || '-')}</td>
                            <td style="text-align: center; font-weight: 600; border-right: 2px solid #cbd5e1;">${escapeHtml(o.qty || '1')}</td>
                            <td style="text-align: center; font-weight: 600;">${escapeHtml(n.line_num || '-')}</td>
                            <td style="font-weight: 600;">${partHtml}</td>
                            <td>${descHtml}</td>
                            <td style="text-align: center; white-space: nowrap;">${qtyHtml}</td>
                        `;
                    } else {
                        // Unchanged row
                        const qty = escapeHtml(n.qty || '1');
                        tr.innerHTML = `
                            <td style="text-align: center; color: #64748b;">${escapeHtml(o.line_num || '-')}</td>
                            <td style="font-weight: 600;">${escapeHtml(o.part_no || '-')}</td>
                            <td>${escapeHtml(o.desc || o.customer_description || '-')}</td>
                            <td style="text-align: center; font-weight: 600; border-right: 2px solid #cbd5e1;">${qty}</td>
                            <td style="text-align: center; color: #64748b;">${escapeHtml(n.line_num || '-')}</td>
                            <td style="font-weight: 600;">${escapeHtml(n.part_no || '-')}</td>
                            <td>${escapeHtml(n.desc || n.customer_description || '-')}</td>
                            <td style="text-align: center; font-weight: 600; color: #0284c7;">${qty}</td>
                        `;
                    }

                    diffItemsTbody.appendChild(tr);
                });
            }
        }
    }

    // Default fast population from passed order
    populateSingleView(order);

    // Fetch full order and older_version from backend
    fetch(`/api/pending-orders/${encodeURIComponent(poId)}`)
        .then(res => res.ok ? res.json() : { success: false, order: order })
        .then(data => {
            const currOrder = data.order || order;
            activeViewingPendingOrder = currOrder;
            activeViewingOlderVersion = data.older_version || null;

            const hasOlder = !!activeViewingOlderVersion;
            const hasDiff = hasOlder && (
                (data.has_difference !== undefined && data.has_difference !== null)
                    ? data.has_difference
                    : checkPoHasDifferences(activeViewingOlderVersion, currOrder)
            );
            const isIdentical = hasOlder && !hasDiff;
            const isUpdated = hasOlder || !!data.is_updated || !!currOrder.is_updated || !!currOrder.has_existing_record;

            if (isIdentical) {
                document.getElementById('modal-po-subtitle').textContent = `Customer: ${currOrder.customer || ''} • Status: Same PO exists with the same values`;
            } else if (hasDiff) {
                document.getElementById('modal-po-subtitle').textContent = `Customer: ${currOrder.customer || ''} • Status: Existing PO in System (Revision)`;
            } else {
                document.getElementById('modal-po-subtitle').textContent = `Customer: ${currOrder.customer || ''} • Status: Document Verification Required (New PO)`;
            }

            populateSingleView(currOrder);

            if (hasOlder) {
                if (diffBanner) diffBanner.classList.remove('hidden');
                if (viewToggle) viewToggle.classList.remove('hidden');
                if (btnModalAccept) btnModalAccept.textContent = '💾 Accept & Update in Sheet';

                const bannerTitle = document.getElementById('modal-diff-banner-title');
                const bannerDesc = document.getElementById('modal-diff-banner-desc');
                const bannerBadge = document.getElementById('modal-diff-banner-badge');

                if (isIdentical) {
                    if (bannerTitle) bannerTitle.textContent = 'Existing PO in System — Same Values';
                    if (bannerDesc) bannerDesc.textContent = 'Same PO exists with the same values. No differences detected between the existing record and incoming PO.';
                    if (bannerBadge) {
                        bannerBadge.textContent = '⚠️ Existing';
                        bannerBadge.style.background = '#fef9c3';
                        bannerBadge.style.color = '#854d0e';
                        bannerBadge.style.border = '1px solid #fef08a';
                    }
                } else {
                    if (bannerTitle) bannerTitle.textContent = 'Existing PO Detected in System — PO Revision Comparison';
                    if (bannerDesc) bannerDesc.textContent = 'Comparing older version (left) with the latest incoming updated PO (right). Added values are shown in light green and removed values in light red.';
                    if (bannerBadge) {
                        bannerBadge.textContent = '⚠️ Revision / Updated';
                        bannerBadge.style.background = '#fef3c7';
                        bannerBadge.style.color = '#b45309';
                        bannerBadge.style.border = '1px solid #fcd34d';
                    }
                }

                populateDiffView(currOrder, activeViewingOlderVersion);

                // If identical, show standard view by default unless diff was explicitly requested
                if (isIdentical) {
                    if (requestedMode === 'diff') {
                        setViewMode('diff');
                    } else {
                        setViewMode('single');
                    }
                } else {
                    // There are differences: show diff view by default unless single was explicitly requested
                    if (requestedMode === 'single') {
                        setViewMode('single');
                    } else {
                        setViewMode('diff');
                    }
                }
            } else {
                if (diffBanner) diffBanner.classList.add('hidden');
                if (viewToggle) viewToggle.classList.add('hidden');
                if (btnModalAccept) btnModalAccept.textContent = '💾 Accept & Add to Sheet';
                setViewMode('single');
                if (requestedMode === 'diff') {
                    showToast("Standard View", "No previous PO version exists in the system to compare against. Displaying order details.", null, false);
                }
            }
        })
        .catch(err => {
            console.error("Error fetching pending order detail:", err);
            populateSingleView(order);
            setViewMode('single');
            if (btnModalAccept) btnModalAccept.textContent = '💾 Accept & Add to Sheet';
        });

    modal.classList.remove('hidden');
}

function populateFormFromPendingOrder(order) {
    if (!order) return;

    let targetCust = order.customer || '';
    const custNames = Object.keys(globalCustomersData || {});
    if (targetCust && !custNames.includes(targetCust)) {
        const matchedKey = custNames.find(c => c.toLowerCase() === targetCust.toLowerCase() || (targetCust.toLowerCase() === 'jord' && c.toLowerCase().startsWith('jord')));
        if (matchedKey) targetCust = matchedKey;
    }
    populateCustomerDropdown(targetCust, order.ship_to, order.customer_contact);

    const custPoInput = document.getElementById('oe-customer-po');
    if (custPoInput && order.customer_po) custPoInput.value = order.customer_po;

    const recDateInput = document.getElementById('oe-outbound-date');
    if (recDateInput && (order.received_date || order.outbound_date)) {
        recDateInput.value = order.received_date || order.outbound_date;
    }

    const needByInput = document.getElementById('oe-need-by-date');
    if (needByInput && order.need_by_date) needByInput.value = order.need_by_date;

    const notesInput = document.getElementById('oe-outbound-notes');
    if (notesInput && (order.notes || order.outbound_notes)) {
        notesInput.value = order.notes || order.outbound_notes;
    }

    const tbody = document.getElementById('oe-items-tbody');
    if (tbody && Array.isArray(order.items) && order.items.length > 0) {
        tbody.innerHTML = '';
        order.items.forEach(item => {
            addOeItemRow(item);
        });
    }

    toggleOeHsCodeVisibility();

    const formCard = document.querySelector('.order-entry-section');
    if (formCard) formCard.scrollIntoView({ behavior: 'smooth' });
}

function handleAcceptPendingOrder(poId, isUpdated = false) {
    if (!poId) return;

    const promptMessage = isUpdated
        ? `Are you sure you want to ACCEPT and UPDATE PO #${poId} in the Excel sheet? This will apply the latest revision changes.`
        : `Are you sure you want to ACCEPT PO #${poId} and add it as a record in the Excel sheet?`;

    if (!confirm(promptMessage)) {
        return;
    }

    showToast("Processing Order", `Writing PO #${poId} to Excel sheet...`, null, false);

    fetch(`/api/pending-orders/${encodeURIComponent(poId)}/accept`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' }
    })
    .then(res => {
        if (!res.ok) {
            return res.json().then(e => { throw new Error(e.error || 'Failed to accept order'); });
        }
        return res.json();
    })
    .then(data => {
        showToast("Success", data.message || `PO #${poId} accepted and written to Excel!`, null, false);
        const modal = document.getElementById('pending-details-modal');
        if (modal) modal.classList.add('hidden');
        loadDatabase();
        loadPendingOrders();
        loadWarehouseNotifications();
    })
    .catch(err => {
        console.error("Error accepting pending order:", err);
        showToast("Accept Failed", err.message, null, true);
    });
}

function handleDeletePendingOrder(poId) {
    if (!poId) return;

    if (!confirm(`Are you sure you want to DELETE / reject pending PO #${poId}? This cannot be undone.`)) {
        return;
    }

    fetch(`/api/pending-orders/${encodeURIComponent(poId)}/delete`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' }
    })
    .then(res => {
        if (!res.ok) {
            return res.json().then(e => { throw new Error(e.error || 'Failed to delete order'); });
        }
        return res.json();
    })
    .then(data => {
        showToast("Order Deleted", `Pending PO #${poId} has been removed.`, null, false);
        const modal = document.getElementById('pending-details-modal');
        if (modal) modal.classList.add('hidden');
        loadPendingOrders();
    })
    .catch(err => {
        console.error("Error deleting pending order:", err);
        showToast("Delete Failed", err.message, null, true);
    });
}


// ==============================================================================
// WAREHOUSE NOTIFICATIONS & ORDERS TO RECEIVE
// ==============================================================================
let warehouseNotifications = [];
let notifPollInterval = null;

function initWarehouseNotifications() {
    const btnNotif = document.getElementById('btn-warehouse-notifs');
    const popup = document.getElementById('warehouse-notif-popup');
    const btnMarkAll = document.getElementById('btn-mark-all-notifs');
    const btnRefresh = document.getElementById('btn-refresh-notifs');
    const notifList = document.getElementById('warehouse-notif-list');

    if (!btnNotif || !popup) return;

    // Toggle dropdown popup
    btnNotif.addEventListener('click', (e) => {
        e.stopPropagation();
        if (!currentUsername || currentUsername.toLowerCase() !== 'warehouse') {
            popup.classList.add('hidden');
            btnNotif.classList.remove('active');
            return;
        }
        const isHidden = popup.classList.contains('hidden');
        if (isHidden) {
            popup.classList.remove('hidden');
            btnNotif.classList.add('active');
            loadWarehouseNotifications();
        } else {
            popup.classList.add('hidden');
            btnNotif.classList.remove('active');
        }
    });

    // Close on click outside
    document.addEventListener('click', (e) => {
        const wrapper = document.getElementById('warehouse-notif-wrapper');
        if (wrapper && !wrapper.contains(e.target)) {
            popup.classList.add('hidden');
            btnNotif.classList.remove('active');
        }
    });

    // Prevent closing when clicking inside popup
    popup.addEventListener('click', (e) => {
        e.stopPropagation();
    });

    // Mark all read
    if (btnMarkAll) {
        btnMarkAll.addEventListener('click', () => {
            fetch('/api/warehouse/notifications/mark-all-read', { method: 'POST' })
                .then(res => res.json())
                .then(data => {
                    if (data.success) {
                        loadWarehouseNotifications();
                    }
                })
                .catch(err => console.error("Error marking all read:", err));
        });
    }

    // Refresh notifications
    if (btnRefresh) {
        btnRefresh.addEventListener('click', () => {
            btnRefresh.style.transform = 'rotate(180deg)';
            setTimeout(() => { btnRefresh.style.transform = ''; }, 300);
            loadWarehouseNotifications();
        });
    }

    // Delegate click on [Print Items] buttons
    if (notifList) {
        notifList.addEventListener('click', (e) => {
            const printBtn = e.target.closest('.btn-print-items');
            if (printBtn) {
                const notifId = printBtn.getAttribute('data-notif-id');
                if (notifId) {
                    handlePrintWarehouseItems(notifId);
                }
            }
        });
    }

    // Start background polling every 20 seconds
    if (!notifPollInterval) {
        notifPollInterval = setInterval(() => {
            if (currentUsername && currentUsername.toLowerCase() === 'warehouse') {
                loadWarehouseNotifications();
            }
        }, 20000);
    }
}

function loadWarehouseNotifications() {
    const isWarehouseUser = (currentUsername && currentUsername.toLowerCase() === 'warehouse');
    const notifWrapper = document.getElementById('warehouse-notif-wrapper');
    const tabBadge = document.getElementById('receiving-tab-badge');

    if (!isWarehouseUser) {
        if (notifWrapper) notifWrapper.classList.add('hidden');
        if (tabBadge) tabBadge.classList.add('hidden');
        const notifPopup = document.getElementById('warehouse-notif-popup');
        if (notifPopup) notifPopup.classList.add('hidden');
        return;
    }

    if (notifWrapper) notifWrapper.classList.remove('hidden');

    fetch('/api/warehouse/notifications')
        .then(res => {
            if (!res.ok) return null;
            return res.json();
        })
        .then(data => {
            if (!data || !data.success) return;
            warehouseNotifications = data.notifications || [];
            renderWarehouseNotifications(warehouseNotifications, data.unread_count || 0);
        })
        .catch(err => {
            console.warn("Could not load warehouse notifications:", err);
        });
}

function renderWarehouseNotifications(notifs, unreadCount) {
    const badge = document.getElementById('notif-badge-count');
    const tabBadge = document.getElementById('receiving-tab-badge');
    const popupBadge = document.getElementById('notif-popup-count-badge');
    const listEl = document.getElementById('warehouse-notif-list');

    // Update Header Badge
    if (badge) {
        if (unreadCount > 0) {
            badge.textContent = unreadCount > 99 ? '99+' : unreadCount;
            badge.classList.remove('hidden');
        } else {
            badge.classList.add('hidden');
        }
    }

    // Update Receiving Tab Badge
    if (tabBadge) {
        if (unreadCount > 0) {
            tabBadge.textContent = unreadCount;
            tabBadge.classList.remove('hidden');
        } else {
            tabBadge.classList.add('hidden');
        }
    }

    // Update Popup Header Pill
    if (popupBadge) {
        popupBadge.textContent = unreadCount > 0 ? `${unreadCount} New` : 'All Caught Up';
        popupBadge.style.background = unreadCount > 0 ? '#dbeafe' : '#f1f5f9';
        popupBadge.style.color = unreadCount > 0 ? '#1d4ed8' : '#64748b';
    }

    if (!listEl) return;

    if (!notifs || notifs.length === 0) {
        listEl.innerHTML = `
            <div class="notif-empty-state">
                <span class="notif-empty-icon">📭</span>
                <p style="margin: 0; font-weight: 600; color: #334155;">No orders to receive</p>
                <small style="color: #94a3b8; font-size: 11.5px;">New orders accepted by admin will appear here automatically.</small>
            </div>
        `;
        return;
    }

    listEl.innerHTML = '';
    notifs.forEach(item => {
        const card = document.createElement('div');
        card.className = `notif-card ${item.read ? 'read' : 'unread'}`;
        
        const customerDisplay = item.customer || 'Unknown';
        const poDisplay = item.customer_po || '-';
        const itemsCount = item.items_count || 1;
        const timeDisplay = item.time_str || '';

        card.innerHTML = `
            <div class="notif-card-info">
                <div class="notif-title-row">
                    <span class="notif-indicator"></span>
                    <span class="notif-title">New Order by ${escapeHtml(customerDisplay)}</span>
                </div>
                <div class="notif-meta-row">
                    <span class="notif-po-pill">PO: ${escapeHtml(poDisplay)}</span>
                    <span class="notif-count-pill">${itemsCount} item${itemsCount === 1 ? '' : 's'}</span>
                </div>
                <div class="notif-time-row">
                    <span class="notif-time">${escapeHtml(timeDisplay)}</span>
                </div>
            </div>
            <div class="notif-card-action">
                <button type="button" class="btn-print-items" data-notif-id="${escapeHtml(item.id)}" title="Print Warehouse Checklist (No Price)">
                    🖨️ Print Items
                </button>
            </div>
        `;
        listEl.appendChild(card);
    });
}

function handlePrintWarehouseItems(notifId) {
    if (!notifId) return;

    // Immediately open PDF in new browser tab for preview/printing
    const pdfUrl = `/api/warehouse/orders/${encodeURIComponent(notifId)}/print-items`;
    window.open(pdfUrl, '_blank');

    // Mark as read in backend and update UI
    fetch(`/api/warehouse/notifications/${encodeURIComponent(notifId)}/read`, { method: 'POST' })
        .then(res => res.json())
        .then(data => {
            if (data.success) {
                // Update local status
                const found = warehouseNotifications.find(n => n.id === notifId);
                if (found) found.read = true;
                const unread = warehouseNotifications.filter(n => !n.read).length;
                renderWarehouseNotifications(warehouseNotifications, unread);
            }
        })
        .catch(err => console.error("Error marking notification read:", err));
}




