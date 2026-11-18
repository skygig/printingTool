import { NextRequest, NextResponse } from 'next/server';
import { ObjectId } from 'mongodb';
import getMongoClient from './mongodb';
import { getSessionUser, isProxyAuthorized } from './auth';
import { MAX_MEDIA_DATA_URL_LENGTH, readMediaPage, validMediaDataUrl, validObjectIds } from './media';

export function mediaHandlers(kind: 'image' | 'pdf') {
  const collectionName = kind === 'image' ? 'shipping_captures' : 'receiving_documents';
  const responseKey = kind === 'image' ? 'captures' : 'documents';
  const dataKey = kind === 'image' ? 'image' : 'pdf';
  const idsKey = kind === 'image' ? 'image_ids' : 'document_ids';
  return {
    async GET(request: NextRequest) {
      if (!isProxyAuthorized(request)) return NextResponse.json({ error: 'Unauthorized' }, { status: 401 });
      try {
        const client = await getMongoClient();
        const collection = client.db(process.env.MONGODB_DB || 'scanner_db').collection(collectionName);
        const { docs, next_cursor } = await readMediaPage(collection, request.nextUrl.searchParams);
        const items = docs.map(doc => ({
          id: String(doc._id), [dataKey]: doc[dataKey], capturedAt: doc.capturedAt,
          username: doc.username || 'unknown', ...(kind === 'pdf' ? { pagesCount: doc.pagesCount || 1 } : {}),
        }));
        return NextResponse.json({ success: true, [responseKey]: items, next_cursor });
      } catch (error: unknown) {
        if (error instanceof TypeError) return NextResponse.json({ error: error.message }, { status: 400 });
        console.error('Attachment retrieval failed:', error);
        return NextResponse.json({ error: 'Could not retrieve attachments. Please try again.' }, { status: 503 });
      }
    },
    async POST(request: NextRequest) {
      const proxy = request.headers.has('authorization');
      const user = proxy ? null : await getSessionUser(request);
      if (proxy ? !isProxyAuthorized(request) : !user) {
        return NextResponse.json({ error: 'Unauthorized' }, { status: 401 });
      }
      let body;
      try {
        body = await request.json();
      } catch {
        return NextResponse.json({ error: 'Invalid JSON request.' }, { status: 400 });
      }
      if (!body || typeof body !== 'object' || Array.isArray(body)) {
        return NextResponse.json({ error: 'A JSON object is required.' }, { status: 400 });
      }
      if (proxy) {
        const ids: unknown = body[idsKey] || (kind === 'pdf' ? body.image_ids : undefined);
        if (body.action !== 'delete' || !validObjectIds(ids)) {
          return NextResponse.json({ error: `A valid ${idsKey} list is required.` }, { status: 400 });
        }
        try {
          const client = await getMongoClient();
          const result = await client.db(process.env.MONGODB_DB || 'scanner_db').collection(collectionName)
            .deleteMany({ _id: { $in: ids.map(id => new ObjectId(id)) } });
          return NextResponse.json({ success: true, deleted_count: result.deletedCount });
        } catch (error: unknown) {
          console.error('Attachment cleanup failed:', error);
          return NextResponse.json({ error: 'Could not remove scanner copies. Please try again.' }, { status: 503 });
        }
      }
      const value: unknown = body[dataKey];
      if (typeof value === 'string' && value.length > MAX_MEDIA_DATA_URL_LENGTH) {
        return NextResponse.json({ error: 'This capture is too large. Use fewer document pages or a smaller photo.' }, { status: 413 });
      }
      if (!validMediaDataUrl(value, kind)) {
        return NextResponse.json({ error: 'Invalid capture data.' }, { status: 400 });
      }
      if (kind === 'pdf' && (!Number.isInteger(body.pagesCount) || body.pagesCount < 1)) {
        return NextResponse.json({ error: 'A positive document page count is required.' }, { status: 400 });
      }
      try {
        const client = await getMongoClient();
        const result = await client.db(process.env.MONGODB_DB || 'scanner_db').collection(collectionName).insertOne({
          [dataKey]: value, capturedAt: new Date(), username: user,
          ...(kind === 'pdf' ? { pagesCount: body.pagesCount } : {}),
        });
        return NextResponse.json({ success: true, id: result.insertedId.toString() });
      } catch (error: unknown) {
        console.error('Attachment save failed:', error);
        return NextResponse.json({ error: 'Could not save this capture. Please try again.' }, { status: 503 });
      }
    },
  };
}
