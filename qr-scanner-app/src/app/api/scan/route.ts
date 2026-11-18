import { NextRequest, NextResponse } from 'next/server';
import getMongoClient from '@/lib/mongodb';
import { getSessionUser, isProxyAuthorized } from '@/lib/auth';

export async function GET(request: NextRequest) {
  try {
    if (!isProxyAuthorized(request)) {
      return NextResponse.json({ error: 'Unauthorized' }, { status: 401 });
    }

    const client = await getMongoClient();
    const db = client.db(process.env.MONGODB_DB || 'scanner_db');
    const collection = db.collection('scans');

    // Fetch scans in the last 5 minutes (or standard limit)
    const fiveMinsAgo = new Date(Date.now() - 5 * 60 * 1000);
    const scans = await collection
      .find({ scannedAt: { $gte: fiveMinsAgo } })
      .sort({ scannedAt: -1 })
      .limit(200)
      .toArray();

    const formatted = scans.map(doc => ({
      id: doc._id.toString(),
      trackingId: doc.trackingId,
      scannedAt: doc.scannedAt,
      username: doc.username || 'unknown'
    }));

    return NextResponse.json({ success: true, scans: formatted });
  } catch (error: unknown) {
    console.error('Error fetching scans from MongoDB:', error);
    return NextResponse.json(
      { error: 'The scanner database is unavailable. Please try again.' },
      { status: 500 }
    );
  }
}

export async function POST(request: NextRequest) {
  try {
    // Basic auth check from cookies
    const scanUser = await getSessionUser(request);
    if (!scanUser) {
      return NextResponse.json({ error: 'Unauthorized' }, { status: 401 });
    }

    const body = await request.json().catch(() => null);
    const trackingId: unknown = body?.trackingId;

    if (!trackingId || typeof trackingId !== 'string' || trackingId.trim() === '' || trackingId.length > 512 || trackingId.includes('\0')) {
      return NextResponse.json({ error: 'Invalid tracking ID' }, { status: 400 });
    }

    const cleanTrackingId = trackingId.trim();

    // Connect to MongoDB
    const client = await getMongoClient();
    const db = client.db(process.env.MONGODB_DB || 'scanner_db');
    const collection = db.collection('scans');

    // Insert scan document
    const result = await collection.insertOne({
      trackingId: cleanTrackingId,
      scannedAt: new Date(),
      username: scanUser,
    });

    return NextResponse.json({
      success: true,
      message: 'Scan saved successfully',
      id: result.insertedId,
      trackingId: cleanTrackingId,
    });
  } catch (error: unknown) {
    console.error('Error saving scan to MongoDB:', error);
    return NextResponse.json(
      { error: 'The scanner database is unavailable. Please try again.' },
      { status: 500 }
    );
  }
}
