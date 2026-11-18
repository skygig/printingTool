import { Collection, Document, Filter, ObjectId } from 'mongodb';

// Keep individual uploads below the hosting platform's request/response limit.
export const MAX_MEDIA_DATA_URL_LENGTH = 4_000_000;

export function validMediaDataUrl(value: unknown, kind: 'image' | 'pdf'): value is string {
  if (typeof value !== 'string' || value.length > MAX_MEDIA_DATA_URL_LENGTH) return false;
  const match = /^data:(image\/(?:jpeg|png|webp)|application\/pdf)(?:;filename=[^;,]+)?;base64,([A-Za-z0-9+/]+={0,2})$/.exec(value);
  if (!match || match[2].length % 4 !== 0) return false;
  const bytes = Buffer.from(match[2], 'base64');
  if (bytes.toString('base64') !== match[2]) return false;
  if (kind === 'pdf') return match[1] === 'application/pdf' && bytes.subarray(0, 5).toString() === '%PDF-';
  if (match[1] === 'image/jpeg') return bytes[0] === 0xff && bytes[1] === 0xd8 && bytes[2] === 0xff;
  if (match[1] === 'image/png') return bytes.subarray(0, 8).equals(Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]));
  return match[1] === 'image/webp' && bytes.subarray(0, 4).toString() === 'RIFF' && bytes.subarray(8, 12).toString() === 'WEBP';
}

export function validObjectIds(ids: unknown): ids is string[] {
  return Array.isArray(ids) && ids.length > 0 && ids.length <= 100 &&
    ids.every(id => typeof id === 'string' && /^[a-f0-9]{24}$/i.test(id));
}

/** Return a bounded page so a backlog of photos/PDFs cannot break every fetch. */
export async function readMediaPage(collection: Collection, params: URLSearchParams) {
  const query: Filter<Document> = {};
  const requestedIds = params.get('ids');
  if (requestedIds) {
    const ids = requestedIds.split(',');
    if (!validObjectIds(ids)) throw new TypeError('Invalid attachment IDs.');
    query._id = { $in: ids.map(id => new ObjectId(id)) };
  }
  const cursor = params.get('cursor');
  if (cursor) {
    if (!/^[a-f0-9]{24}$/i.test(cursor)) throw new TypeError('Invalid attachment cursor.');
    query._id = { ...(query._id as Document || {}), $lt: new ObjectId(cursor) };
  }
  const candidates = await collection.find(query).sort({ _id: -1 }).limit(51).toArray();
  const docs: Document[] = [];
  let bytes = 0;
  for (const doc of candidates) {
    const size = Buffer.byteLength(JSON.stringify(doc));
    if (docs.length && (bytes + size > 4_100_000 || docs.length === 50)) break;
    docs.push(doc);
    bytes += size;
  }
  return { docs, next_cursor: docs.length < candidates.length ? String(docs[docs.length - 1]._id) : null };
}
