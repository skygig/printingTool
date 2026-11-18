const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const Module = require('node:module');
const ts = require('typescript');
const { NextRequest } = require('next/server');
const { ObjectId } = require('mongodb');

function loadTypescript(relative, mocks = {}) {
  const filename = path.resolve(__dirname, '..', relative);
  const output = ts.transpileModule(fs.readFileSync(filename, 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020, esModuleInterop: true },
  }).outputText;
  const loaded = new Module(filename, module);
  loaded.filename = filename;
  loaded.paths = Module._nodeModulePaths(path.dirname(filename));
  const normalRequire = loaded.require.bind(loaded);
  loaded.require = name => Object.hasOwn(mocks, name) ? mocks[name] : normalRequire(name);
  loaded._compile(output, filename);
  return loaded.exports;
}

const auth = loadTypescript('src/lib/auth.ts');
const media = loadTypescript('src/lib/media.ts');
const tracking = loadTypescript('src/lib/tracking.ts');
process.env.SCANNER_USER = 'scanner@example.test';
process.env.SCANNER_PASSWORD = 'test-password';
process.env.SCANNER_SESSION_SECRET = 'fixture-session-secret-at-least-32-bytes';
process.env.SHARED_API_TOKEN = 'fixture-shared-token';

test('signed sessions reject tampering, expiry and changed accounts', async () => {
  const token = await auth.createSessionToken(auth.getConfiguredUser());
  assert.equal(await auth.verifySessionToken(token), 'scanner@example.test');
  assert.equal(await auth.verifySessionToken(token + 'x'), null);
  const originalNow = Date.now;
  try {
    Date.now = () => originalNow() + auth.SESSION_MAX_AGE_SECONDS * 1000;
    assert.equal(await auth.verifySessionToken(token), null);
  } finally { Date.now = originalNow; }
  process.env.SCANNER_USER = 'changed@example.test';
  assert.equal(await auth.verifySessionToken(token), null);
  process.env.SCANNER_USER = 'scanner@example.test';
});

test('session encoding preserves Unicode usernames', async () => {
  process.env.SCANNER_USER = 'warehouse-é@example.test';
  const token = await auth.createSessionToken(auth.getConfiguredUser());
  assert.equal(await auth.verifySessionToken(token), process.env.SCANNER_USER);
  process.env.SCANNER_USER = 'scanner@example.test';
});

test('missing secrets refuse authentication and shared API access', async () => {
  const secret = process.env.SCANNER_SESSION_SECRET;
  delete process.env.SCANNER_SESSION_SECRET;
  assert.equal(auth.authIsConfigured(), false);
  assert.equal(await auth.createSessionToken('scanner@example.test'), null);
  process.env.SCANNER_SESSION_SECRET = secret;
  assert.equal(auth.credentialsAreValid('SCANNER@example.test', 'test-password'), true);
  assert.equal(auth.credentialsAreValid('scanner@example.test', 'wrong'), false);
  assert.equal(auth.isProxyAuthorized({ headers: new Headers({ authorization: 'Bearer wrong' }) }), false);
});

test('valid short USPS/FedEx tracking numbers are not discarded by prefix', () => {
  for (const value of ['9205590175547700012345', '9612345678901234567890', '1Z999AA10123456784', 'QR-ORDER-1']) {
    assert.equal(tracking.isValidBarcodeValue(value), true);
  }
  assert.equal(tracking.isValidBarcodeValue(''), false);
  assert.equal(tracking.isValidBarcodeValue('x'.repeat(513)), false);
});

test('capture validation accepts jsPDF data and rejects corrupt or executable content', () => {
  const pdf = 'data:application/pdf;filename=generated.pdf;base64,' + Buffer.from('%PDF-1.4\nfixture').toString('base64');
  assert.equal(media.validMediaDataUrl(pdf, 'pdf'), true);
  assert.equal(media.validMediaDataUrl(pdf, 'image'), false);
  assert.equal(media.validMediaDataUrl('data:application/pdf;base64,' + Buffer.from('not a pdf').toString('base64'), 'pdf'), false);
  assert.equal(media.validMediaDataUrl('data:image/svg+xml;base64,PHN2Zz4=', 'image'), false);
  assert.equal(media.validMediaDataUrl('data:image/png;base64,INVALID!', 'image'), false);
  assert.equal(media.validMediaDataUrl('x'.repeat(media.MAX_MEDIA_DATA_URL_LENGTH + 1), 'image'), false);
  assert.equal(media.validObjectIds(['not-an-id']), false);
  assert.equal(media.validObjectIds(['64b0f9f3f9f3f9f3f9f3f9f3']), true);
});

function fakeCollection(docs = []) {
  const state = { queries: [], inserted: [], deleted: [] };
  const collection = {
    find(query) {
      state.queries.push(query);
      let selected = docs.filter(doc => !query._id?.$lt || doc._id.toString() < query._id.$lt.toString());
      if (query._id?.$in) selected = selected.filter(doc => query._id.$in.some(id => id.toString() === doc._id.toString()));
      const cursor = {
        sort() { selected.sort((a, b) => b._id.toString().localeCompare(a._id.toString())); return cursor; },
        limit(count) { selected = selected.slice(0, count); return cursor; },
        async toArray() { return selected; },
      };
      return cursor;
    },
    async insertOne(doc) { state.inserted.push(doc); return { insertedId: new ObjectId() }; },
    async deleteMany(query) { state.deleted.push(query); return { deletedCount: query._id.$in.length }; },
  };
  return { collection, state };
}

test('attachment pagination returns every ID once within response limits', async () => {
  const docs = Array.from({ length: 8 }, (_, i) => ({
    _id: new ObjectId(i.toString(16).padStart(24, '0')), image: 'x'.repeat(1_500_000),
  }));
  const { collection } = fakeCollection(docs);
  const seen = [];
  const params = new URLSearchParams();
  do {
    const page = await media.readMediaPage(collection, params);
    assert.ok(Buffer.byteLength(JSON.stringify(page)) < 4_200_000);
    seen.push(...page.docs.map(doc => String(doc._id)));
    if (!page.next_cursor) break;
    params.set('cursor', page.next_cursor);
  } while (true);
  assert.equal(seen.length, 8);
  assert.equal(new Set(seen).size, 8);
  await assert.rejects(media.readMediaPage(collection, new URLSearchParams('cursor=invalid')), TypeError);
});

function handlersWith(collection, connection = async () => ({ db: () => ({ collection: () => collection }) })) {
  return loadTypescript('src/lib/media-route.ts', {
    './mongodb': { __esModule: true, default: connection }, './auth': auth, './media': media,
  }).mediaHandlers;
}

test('attachment endpoints enforce auth before opening a database connection', async () => {
  let connections = 0;
  const handlers = handlersWith({}, async () => { connections++; throw Error('must not connect'); })('image');
  assert.equal((await handlers.GET(new NextRequest('https://scanner.test/api/shipping-capture'))).status, 401);
  assert.equal((await handlers.POST(new NextRequest('https://scanner.test/api/shipping-capture', { method: 'POST', body: '{}' }))).status, 401);
  assert.equal(connections, 0);
});

test('attachment API saves valid PDF pages and rejects malformed bodies', async () => {
  const { collection, state } = fakeCollection();
  const handlers = handlersWith(collection)('pdf');
  const token = await auth.createSessionToken(auth.getConfiguredUser());
  const request = body => new NextRequest('https://scanner.test/api/receiving-documents', {
    method: 'POST', headers: { cookie: `${auth.SESSION_COOKIE}=${token}`, 'content-type': 'application/json' },
    body: typeof body === 'string' ? body : JSON.stringify(body),
  });
  const pdf = 'data:application/pdf;base64,' + Buffer.from('%PDF-1.4\nfixture').toString('base64');
  assert.equal((await handlers.POST(request({ pdf, pagesCount: 2 }))).status, 200);
  assert.equal(state.inserted[0].pagesCount, 2);
  assert.equal(state.inserted[0].username, 'scanner@example.test');
  assert.equal((await handlers.POST(request({ pdf, pagesCount: -1 }))).status, 400);
  assert.equal((await handlers.POST(request('{bad json'))).status, 400);
  assert.equal((await handlers.POST(request([]))).status, 400);
  assert.equal((await handlers.POST(request({ pdf: 'x'.repeat(4_000_001), pagesCount: 1 }))).status, 413);
  assert.equal(state.inserted.length, 1);
});

test('cloud deletion validates the complete batch before deleting anything', async () => {
  const { collection, state } = fakeCollection();
  const handlers = handlersWith(collection)('image');
  const request = ids => new NextRequest('https://scanner.test/api/shipping-capture', {
    method: 'POST', headers: { authorization: 'Bearer fixture-shared-token', 'content-type': 'application/json' },
    body: JSON.stringify({ action: 'delete', image_ids: ids }),
  });
  assert.equal((await handlers.POST(request(['64b0f9f3f9f3f9f3f9f3f9f3', 'invalid']))).status, 400);
  assert.equal(state.deleted.length, 0);
  assert.equal((await handlers.POST(request(['64b0f9f3f9f3f9f3f9f3f9f3']))).status, 200);
  assert.equal(state.deleted.length, 1);
});

test('a failed MongoDB connection can be retried without restarting the service', async () => {
  const previousUri = process.env.MONGODB_URI;
  delete globalThis._mongoClientPromise;
  delete process.env.MONGODB_URI;
  let attempts = 0;
  class FakeClient {
    async connect() { if (++attempts === 1) throw Error('offline'); return this; }
    async close() {}
  }
  const { default: connect } = loadTypescript('src/lib/mongodb.ts', { mongodb: { MongoClient: FakeClient } });
  try {
    await assert.rejects(connect(), /not configured/);
    process.env.MONGODB_URI = 'mongodb://fixture';
    await assert.rejects(connect(), /offline/);
    assert.ok(await connect() instanceof FakeClient);
    assert.equal(attempts, 2);
  } finally {
    delete globalThis._mongoClientPromise;
    if (previousUri === undefined) delete process.env.MONGODB_URI;
    else process.env.MONGODB_URI = previousUri;
  }
});
