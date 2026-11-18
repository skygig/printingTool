import { NextRequest } from 'next/server';
import { mediaHandlers } from '@/lib/media-route';

const handlers = mediaHandlers('image');

export async function GET(request: NextRequest) {
  return handlers.GET(request);
}

export async function POST(request: NextRequest) {
  return handlers.POST(request);
}
