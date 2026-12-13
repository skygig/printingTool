import { NextRequest, NextResponse } from 'next/server';
import { verifySessionToken, SESSION_COOKIE } from '@/lib/auth';

/**
 * Gates the scanner pages on a valid server-issued session. Previously each
 * page checked a browser-set cookie in an effect, which any visitor could
 * satisfy by setting the cookie themselves.
 */
export async function middleware(request: NextRequest) {
  const { pathname } = request.nextUrl;
  const signedIn = Boolean(await verifySessionToken(request.cookies.get(SESSION_COOKIE)?.value));

  if (pathname === '/') {
    return NextResponse.redirect(new URL(signedIn ? '/scan' : '/login', request.url));
  }

  if (pathname.startsWith('/scan') && !signedIn) {
    return NextResponse.redirect(new URL('/login', request.url));
  }

  if (pathname.startsWith('/login') && signedIn) {
    return NextResponse.redirect(new URL('/scan', request.url));
  }

  return NextResponse.next();
}

export const config = {
  matcher: ['/', '/scan/:path*', '/login/:path*'],
};
