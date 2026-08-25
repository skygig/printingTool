import { NextRequest, NextResponse } from 'next/server';
import { getSessionUser } from '@/lib/auth';

/** Lets client components check sign-in state without reading the httpOnly cookie. */
export async function GET(request: NextRequest) {
  const username = await getSessionUser(request);
  if (!username) {
    return NextResponse.json({ authenticated: false }, { status: 200 });
  }
  return NextResponse.json({ authenticated: true, username });
}
