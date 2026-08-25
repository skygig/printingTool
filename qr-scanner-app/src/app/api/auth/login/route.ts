import { NextRequest, NextResponse } from 'next/server';
import {
  SESSION_COOKIE,
  authIsConfigured,
  createSessionToken,
  credentialsAreValid,
  getConfiguredUser,
  sessionCookieOptions,
} from '@/lib/auth';

export async function POST(request: NextRequest) {
  try {
    if (!authIsConfigured()) {
      return NextResponse.json(
        { error: 'Sign-in is not configured. Set SCANNER_PASSWORD and SCANNER_SESSION_SECRET.' },
        { status: 503 },
      );
    }

    const { username, password } = await request.json();

    if (typeof username !== 'string' || typeof password !== 'string') {
      return NextResponse.json({ error: 'Invalid username or password' }, { status: 400 });
    }

    if (!credentialsAreValid(username, password)) {
      // Deliberately vague: never reveal which half was wrong.
      return NextResponse.json({ error: 'Invalid username or password' }, { status: 401 });
    }

    const token = await createSessionToken(getConfiguredUser());
    if (!token) {
      return NextResponse.json({ error: 'Could not start a session' }, { status: 500 });
    }

    const response = NextResponse.json({ success: true, username: getConfiguredUser() });
    response.cookies.set(SESSION_COOKIE, token, sessionCookieOptions);
    return response;
  } catch (error: unknown) {
    console.error('Login error:', error);
    return NextResponse.json({ error: 'Internal Server Error' }, { status: 500 });
  }
}
