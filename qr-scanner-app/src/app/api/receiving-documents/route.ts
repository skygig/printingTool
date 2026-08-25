import { NextRequest, NextResponse } from 'next/server';
import clientPromise from '@/lib/mongodb';
import { getSessionUser } from '@/lib/auth';
import { ObjectId } from 'mongodb';

const SHARED_API_TOKEN = process.env.SHARED_API_TOKEN;

function isAuthorized(request: NextRequest): boolean {
  // No configured token means no caller can be authorized, rather than
  // everyone sharing a token that is checked into source control.
  if (!SHARED_API_TOKEN) return false;
  const authHeader = request.headers.get('authorization');
  return authHeader === `Bearer ${SHARED_API_TOKEN}`;
}

export async function GET(request: NextRequest) {
  try {
    if (!isAuthorized(request)) {
      return NextResponse.json({ error: 'Unauthorized' }, { status: 401 });
    }

    const client = await clientPromise;
    const db = client.db(process.env.MONGODB_DB || 'scanner_db');
    const collection = db.collection('receiving_documents');

    const docs = await collection.find({}).sort({ capturedAt: -1 }).toArray();

    const formatted = docs.map(doc => ({
      id: doc._id.toString(),
      pdf: doc.pdf,
      pagesCount: doc.pagesCount || 1,
      capturedAt: doc.capturedAt,
      username: doc.username || 'unknown'
    }));

    return NextResponse.json({ success: true, documents: formatted });
  } catch (error: any) {
    console.error('Error fetching receiving documents from MongoDB:', error);
    return NextResponse.json(
      { error: 'Internal Server Error', details: error.message },
      { status: 500 }
    );
  }
}

export async function POST(request: NextRequest) {
  try {
    // Check if proxy request
    const isProxy = request.headers.get('authorization') !== null;
    if (isProxy) {
      if (!isAuthorized(request)) {
        return NextResponse.json({ error: 'Unauthorized' }, { status: 401 });
      }

      const body = await request.json();
      const { action, document_ids, image_ids } = body;
      const idsToDelete = document_ids || image_ids;

      if (action === 'delete') {
        if (!idsToDelete || !Array.isArray(idsToDelete)) {
          return NextResponse.json({ error: 'Missing document_ids' }, { status: 400 });
        }

        const client = await clientPromise;
        const db = client.db(process.env.MONGODB_DB || 'scanner_db');
        const collection = db.collection('receiving_documents');

        // Skip malformed ids instead of letting `new ObjectId()` throw and
        // abort the whole batch with a 500.
        const objectIds = idsToDelete
          .filter((id): id is string => typeof id === 'string' && ObjectId.isValid(id))
          .map(id => new ObjectId(id));

        if (objectIds.length === 0) {
          return NextResponse.json({ error: 'No valid ids provided' }, { status: 400 });
        }

        const deleteResult = await collection.deleteMany({ _id: { $in: objectIds } });

        return NextResponse.json({ success: true, message: `Successfully deleted ${deleteResult.deletedCount} documents` });
      }

      return NextResponse.json({ error: 'Invalid proxy action' }, { status: 400 });
    }

    // Normal save document (Scanner App UI)
    const scanUser = await getSessionUser(request);
    if (!scanUser) {
      return NextResponse.json({ error: 'Unauthorized' }, { status: 401 });
    }

    const { pdf, pagesCount } = await request.json();

    if (!pdf || typeof pdf !== 'string') {
      return NextResponse.json({ error: 'Invalid or missing document PDF data' }, { status: 400 });
    }

    const client = await clientPromise;
    const db = client.db(process.env.MONGODB_DB || 'scanner_db');
    const collection = db.collection('receiving_documents');

    const result = await collection.insertOne({
      pdf: pdf,
      pagesCount: pagesCount || 1,
      capturedAt: new Date(),
      username: scanUser,
    });

    return NextResponse.json({
      success: true,
      message: 'Receiving document saved successfully',
      id: result.insertedId,
    });
  } catch (error: any) {
    console.error('Error handling receiving document:', error);
    return NextResponse.json(
      { error: 'Internal Server Error', details: error.message },
      { status: 500 }
    );
  }
}
