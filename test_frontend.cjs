const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

class Element {
  constructor(id = '') {
    this.id = id;
    this.value = '';
    this.disabled = false;
    this.style = {};
    this.children = [];
    this.attributes = {};
    const classes = new Set();
    this.classList = {
      add: (...values) => values.forEach(value => classes.add(value)),
      remove: (...values) => values.forEach(value => classes.delete(value)),
      contains: value => classes.has(value),
      toggle: (value, force) => {
        const active = force === undefined ? !classes.has(value) : force;
        if (active) classes.add(value); else classes.delete(value);
        return active;
      },
    };
  }
  setAttribute(key, value) { this.attributes[key] = String(value); }
  getAttribute(key) { return this.attributes[key] ?? null; }
  appendChild(child) { this.children.push(child); return child; }
  querySelector() { return null; }
  querySelectorAll() { return []; }
  getElementsByTagName() { return []; }
  addEventListener() {}
  scrollIntoView() {}
  focus() {}
}

function application(respond) {
  const elements = new Map();
  const element = id => {
    if (!elements.has(id)) elements.set(id, new Element(id));
    return elements.get(id);
  };
  const requests = [];
  const context = vm.createContext({
    console, URL, Headers, Date, Set, Map, JSON, Array, String, Number, Object,
    Event: class Event {}, CSS: { escape: String },
    setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1,
    localStorage: { getItem: () => null, setItem() {} },
    navigator: { clipboard: { writeText: async () => {} } },
    document: {
      getElementById: element, querySelectorAll: () => [], querySelector: () => null,
      createElement: () => new Element(), addEventListener() {},
      documentElement: new Element(), body: new Element(),
    },
    window: {
      location: { href: 'http://localhost:5001/' }, addEventListener() {},
      fetch: async (url, options) => {
        requests.push({ url, options, body: options?.body ? JSON.parse(options.body) : null });
        if (respond) return respond(requests[requests.length - 1]);
        return { status: 400, ok: false, headers: new Headers(), json: async () => ({ error: 'Fixture request captured' }) };
      },
    },
  });
  context.fetch = (...args) => context.window.fetch(...args);
  vm.runInContext(fs.readFileSync(path.join(__dirname, 'static/app.js'), 'utf8'), context);
  return { context, element, requests, run: source => vm.runInContext(source, context) };
}

function jsonResponse(status, data) {
  return { status, ok: status < 400, headers: new Headers(), json: async () => data };
}

function shippingEmailApplication(respond) {
  const app = application(respond);
  app.element('customer_po').value = 'PO-PREVIEW';
  app.element('outbound_tracking').value = 'UNSAVED-TRACKING';
  app.element('shipping-multi-box-container').classList.add('hidden');
  app.element('shipping-email-modal').classList.add('hidden');
  app.run(`currentUsername='warehouse'; currentUserRole='employee';
    selectedRecord={row_id:2,customer:'GE',customer_po:'PO-1',outbound_tracking:'OLD-TRACKING'};
    records=[selectedRecord]; customerEmails=['buyer@example.test'];`);
  return app;
}

const emailPreview = () => jsonResponse(200, {
  success: true, customer_emails: ['buyer@example.test'],
  subject: 'Shipment PO-PREVIEW', body: 'Dear customer,\nTracking: UNSAVED-TRACKING',
});

test('shipping Send Email only opens an editable preview and Cancel sends nothing', async () => {
  const app = shippingEmailApplication(emailPreview);
  await app.run('handleSendEmail()');
  assert.deepEqual(app.requests.map(request => request.url), ['/api/shipping-email-preview']);
  assert.equal(app.requests[0].body.record.outbound_tracking, 'UNSAVED-TRACKING');
  assert.equal(app.element('shipping-email-modal').classList.contains('hidden'), false);
  assert.equal(app.element('shipping-email-subject').value, 'Shipment PO-PREVIEW');
  app.run('closeShippingEmailPreview()');
  await app.run('handleConfirmShippingEmail()');
  assert.equal(app.element('shipping-email-modal').classList.contains('hidden'), true);
  assert.equal(app.requests.length, 1);
});

test('Confirm sends the edited draft once and blocks repeated clicks while sending', async () => {
  let finishSend;
  const app = shippingEmailApplication(request => request.url.endsWith('preview')
    ? emailPreview() : new Promise(resolve => { finishSend = resolve; }));
  await app.run('handleSendEmail()');
  app.element('shipping-email-to').value = 'edited@example.test; second@example.test';
  app.element('shipping-email-subject').value = 'Edited subject';
  app.element('shipping-email-body').value = 'Edited message';
  const sending = app.run('handleConfirmShippingEmail()');
  await app.run('handleConfirmShippingEmail()');
  app.run('closeShippingEmailPreview()');
  assert.equal(app.requests.length, 2);
  assert.equal(app.element('shipping-email-modal').classList.contains('hidden'), false);
  assert.equal(app.element('btn-confirm-shipping-email').disabled, true);
  const sent = app.requests[1];
  assert.equal(sent.url, '/api/send-email');
  assert.deepEqual(sent.body.customer_emails, ['edited@example.test', 'second@example.test']);
  assert.equal(sent.body.email_subject, 'Edited subject');
  assert.equal(sent.body.email_body, 'Edited message');
  assert.equal(sent.body.record.outbound_tracking, 'UNSAVED-TRACKING');
  finishSend(jsonResponse(200, { success: true }));
  await sending;
  assert.equal(app.element('shipping-email-modal').classList.contains('hidden'), true);
  assert.equal(app.run('shippingEmailDraft'), null);
});

test('a failed confirmed send retains the edits and restores the confirmation button', async () => {
  const app = shippingEmailApplication(request => request.url.endsWith('preview')
    ? emailPreview() : jsonResponse(502, { error: 'Mail service unavailable' }));
  await app.run('handleSendEmail()');
  app.element('shipping-email-body').value = 'Keep this draft';
  await app.run('handleConfirmShippingEmail()');
  assert.equal(app.element('shipping-email-modal').classList.contains('hidden'), false);
  assert.equal(app.element('shipping-email-body').value, 'Keep this draft');
  assert.equal(app.element('shipping-email-error').textContent, 'Mail service unavailable');
  assert.equal(app.element('btn-confirm-shipping-email').disabled, false);
});

test('invalid draft values cannot trigger a send', async () => {
  const app = shippingEmailApplication(emailPreview);
  await app.run('handleSendEmail()');
  app.element('shipping-email-to').value = 'invalid';
  await app.run('handleConfirmShippingEmail()');
  app.element('shipping-email-to').value = 'buyer@example.test';
  app.element('shipping-email-body').value = '   ';
  await app.run('handleConfirmShippingEmail()');
  assert.equal(app.requests.length, 1);
});

test('changing users discards an email draft and ignores a late preview response', async () => {
  let finishPreview;
  const app = shippingEmailApplication(() => new Promise(resolve => { finishPreview = resolve; }));
  const opening = app.run('handleSendEmail()');
  app.run('resetLoadedRecordState()');
  finishPreview(emailPreview());
  await opening;
  assert.equal(app.element('shipping-email-modal').classList.contains('hidden'), true);
  assert.equal(app.run('shippingEmailDraft'), null);
  assert.equal(app.requests.length, 1);
});

test('entering the first tracking number keeps both warehouse save actions available', () => {
  const app = application();
  app.element('outbound_tracking').value = 'OUT-1';
  app.element('rec-tracking').value = 'IN-1';
  app.run(`currentUsername = 'warehouse'; currentUserRole = 'employee';
    selectedRecord = {row_id: 2, customer: 'GE', customer_po: 'PO-1', outbound_tracking: ''};
    records = [selectedRecord]; activeReceivingRecords = [{row_id: 2, inbound_tracking: ''}];
    updateShippingLockState(); updateReceivingLockState();`);
  assert.equal(app.element('btn-save-shipping-changes').classList.contains('hidden'), false);
  assert.equal(app.element('btn-save-receiving').classList.contains('hidden'), false);
  app.run(`selectedRecord.outbound_tracking = 'OUT-1'; activeReceivingRecords[0].inbound_tracking = 'IN-1';
    updateShippingLockState(); updateReceivingLockState();`);
  assert.equal(app.element('btn-save-shipping-changes').classList.contains('hidden'), true);
  assert.equal(app.element('btn-save-receiving').classList.contains('hidden'), true);
});

test('grouping keeps customer identities and original worksheet line order', () => {
  const app = application();
  const grouped = app.run(`groupRecordsByCustomerPo([
    {customer:'GE', customer_po:'PO-1', row_id:3},
    {customer:'Jord', customer_po:'PO-1', row_id:4},
    {customer:'GE', customer_po:'PO-1', row_id:2}
  ]).map(row => row.row_id)`);
  assert.deepEqual(Array.from(grouped), [2, 3, 4]);
  assert.equal(app.run(`sameCustomerOrder({customer:'GE',customer_po:'PO-1'}, {customer:'Jord',customer_po:'PO-1'})`), false);
});

test('structured parts and zero quantities survive the editor parser', () => {
  const app = application();
  const parsed = app.run(`recordItemDetails({part_no:'0001-A', rms_qty:'0', part_received:'Seal & gasket'})`);
  assert.equal(parsed.partNum, '0001-A');
  assert.equal(parsed.qty, '0');
  assert.equal(parsed.desc, 'Seal & gasket');
  assert.equal(app.run(`parsePartReceived('QTY 2.5 PN A-1 Seal').qty`), 2.5);
});

test('resizing from one box reads the existing single-box dimensions', () => {
  const app = application();
  app.element('shipping-multi-box-container').classList.add('hidden');
  app.element('boxes').value = '2'; // The user has just changed the count.
  app.element('weight').value = '12';
  app.element('outbound_l').value = '10';
  app.element('outbound_w').value = '8';
  app.element('outbound_h').value = '6';
  const boxes = app.run(`getBoxInputsValues('shipping')`);
  assert.equal(boxes.weight, '12');
  assert.equal(boxes.l, '10');
  assert.equal(boxes.w, '8');
  assert.equal(boxes.h, '6');
});

test('payable invoice badges use vendor fields and leave receivable badges independent', () => {
  const app = application();
  const result = app.run(`(() => {
    const record = {invoice_status:'Invoiced',invoice_date:'11/18/2026',invoice_number:'C-1',
      vendor_invoice_date:'',vendor_invoice_number:'',vendor_invoice_status:''};
    return [getShippingInvoiceStatus(record).statusClass, getReceivingInvoiceStatus(record).statusClass];
  })()`);
  assert.deepEqual(Array.from(result), ['invoiced', 'to-be-invoiced']);
});

test('search finds customer and vendor invoice numbers as well as structured parts', () => {
  const app = application();
  assert.equal(app.run(`recordMatchesSearch({invoice_number:'AR-001'}, 'ar-001')`), true);
  assert.equal(app.run(`recordMatchesSearch({vendor_invoice_number:'AP-002'}, 'ap-002')`), true);
  assert.equal(app.run(`recordMatchesSearch({part_no:'0001-A'}, '0001-a')`), true);
  assert.equal(app.run(`recordMatchesSearch({customer:'GE'}, 'missing')`), false);
});

test('linking media refreshes the row version for the next form save', () => {
  const app = application();
  app.run(`records = [{row_id:2,captures:[],receiving_documents:[],row_hash:'before'}];
    filteredRecords = records; activeReceivingRecords = records; selectedRecord = records[0];
    applyLinkedCaptures(2, [{path:'file:///Z:/photo.jpg',name:'photo.jpg'}], 'after-photo');`);
  assert.equal(app.run('selectedRecord.row_hash'), 'after-photo');
  app.run(`applyLinkedDocuments(2, [{path:'file:///Z:/document.pdf',name:'document.pdf'}], 'after-document');`);
  assert.equal(app.run('selectedRecord.row_hash'), 'after-document');
});

test('changing users clears previous editor cards and selections', () => {
  const app = application();
  app.run(`selectedRecord = {row_id:2}; records = [selectedRecord]; filteredRecords = records;
    activeReceivingRecords = records; selectedReceivingRowIds.add(2); resetLoadedRecordState();`);
  assert.equal(app.run('selectedRecord'), null);
  assert.equal(app.run('records.length'), 0);
  assert.equal(app.run('activeReceivingRecords.length'), 0);
  assert.equal(app.element('editor-content').classList.contains('hidden'), true);
  assert.equal(app.element('receiving-editor-content').classList.contains('hidden'), true);
});

test('shipping saves match cards by row ID and retain structured descriptions', async () => {
  const app = application();
  const makeCard = (id, part) => {
    const card = new Element();
    card.setAttribute('data-row-id', id);
    const values = { '.item-line-num': String(id - 1), '.item-part-num': part,
      '.item-part-desc': 'Seal', '.item-qty': '3', '.item-hs-code': 'HS-1',
      '.item-amount': '20.00', '.item-backordered': '0' };
    card.querySelector = selector => ({ value: values[selector] || '' });
    return card;
  };
  const cards = [makeCard(3, 'SKU-2'), makeCard(2, 'SKU-1')];
  app.context.document.querySelectorAll = () => cards;
  app.element('customer_po').value = 'PO-1';
  app.element('outbound_tracking').value = 'FIRST-TRACKING';
  app.element('shipping-multi-box-container').classList.add('hidden');
  app.run(`currentUsername='warehouse';currentUserRole='employee';
    records=[{row_id:2,row_hash:'v1',customer:'GE',customer_po:'PO-1',part_no:'SKU-1'},
      {row_id:3,row_hash:'v2',customer:'GE',customer_po:'PO-1',part_no:'SKU-2'}];
    selectedRecord=records[0]; handleSaveShippingChanges();`);
  await Promise.resolve();
  const payload = app.requests[0].body;
  assert.equal(payload.section, 'shipping');
  assert.equal(payload.updates[0].row_id, 3);
  assert.equal(payload.updates[0].part_no, 'SKU-2');
  assert.equal(payload.updates[1].row_id, 2);
  assert.equal(payload.updates[1].part_no, 'SKU-1');
  assert.equal(payload.updates[0].part_received, 'Seal');
  assert.equal(payload.updates[0].outbound_tracking, 'FIRST-TRACKING');
});
