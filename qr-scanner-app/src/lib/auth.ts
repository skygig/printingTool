/**
 * Server-side session handling for the scanner app.
 *
 * Replaces the previous scheme, where the browser set a plain `scan_user`
 * cookie and the API routes trusted whatever it contained. Anyone could set
 * that cookie by hand and write to the database. Sessions are now issued by
 * the server, signed with a secret, and stored in an httpOnly cookie the page
 * JavaScript cannot read or forge.
 *
 * Uses Web Crypto so the same code runs in both the Node and Edge runtimes
 * (the middleware needs the Edge-compatible path).
 */

export const SESSION_COOKIE = 'scan_session';
export const SESSION_MAX_AGE_SECONDS = 60 * 60 * 24 * 30; // 30 days

const encoder = new TextEncoder();

function getSessionSecret(): string | null {
  const secret = process.env.SCANNER_SESSION_SECRET;
  return secret && secret.length >= 16 ? secret : null;
}

export function getConfiguredUser(): string {
  return process.env.SCANNER_USER || 'raj@rmsint.net';
}

function base64UrlEncode(bytes: Uint8Array): string {
  let binary = '';
  for (const b of bytes) binary += String.fromCharCode(b);
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

function base64UrlDecode(value: string): string {
  const padded = value.replace(/-/g, '+').replace(/_/g, '/');
  const binary = atob(padded + '='.repeat((4 - (padded.length % 4)) % 4));
  return new TextDecoder().decode(Uint8Array.from(binary, char => char.charCodeAt(0)));
}

/** Compare every byte when the lengths agree. */
function timingSafeEqual(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

async function sign(payload: string, secret: string): Promise<string> {
  const key = await crypto.subtle.importKey(
    'raw',
    encoder.encode(secret),
    { name: 'HMAC', hash: 'SHA-256' },
    false,
    ['sign'],
  );
  const signature = await crypto.subtle.sign('HMAC', key, encoder.encode(payload));
  return base64UrlEncode(new Uint8Array(signature));
}

/** Issue a signed session token for `username`, or null if the app is misconfigured. */
export async function createSessionToken(username: string): Promise<string | null> {
  const secret = getSessionSecret();
  if (!secret) return null;

  const body = JSON.stringify({
    u: username,
    exp: Math.floor(Date.now() / 1000) + SESSION_MAX_AGE_SECONDS,
  });
  const payload = base64UrlEncode(encoder.encode(body));
  return `${payload}.${await sign(payload, secret)}`;
}

/** Return the username carried by a valid, unexpired token, else null. */
export async function verifySessionToken(token: string | undefined): Promise<string | null> {
  if (!token) return null;
  const secret = getSessionSecret();
  if (!secret) return null;

  const dot = token.lastIndexOf('.');
  if (dot <= 0) return null;

  const payload = token.slice(0, dot);
  const signature = token.slice(dot + 1);
  if (!timingSafeEqual(signature, await sign(payload, secret))) return null;

  try {
    const parsed = JSON.parse(base64UrlDecode(payload)) as { u?: string; exp?: number };
    if (typeof parsed.u !== 'string' || parsed.u !== getConfiguredUser()) return null;
    if (typeof parsed.exp !== 'number' || !Number.isSafeInteger(parsed.exp)) return null;
    if (parsed.exp <= Math.floor(Date.now() / 1000)) return null;
    return parsed.u;
  } catch {
    return null;
  }
}

/** Read the authenticated username from a request, or null when not signed in. */
export async function getSessionUser(
  request: { cookies: { get(name: string): { value: string } | undefined } },
): Promise<string | null> {
  return verifySessionToken(request.cookies.get(SESSION_COOKIE)?.value);
}

/** Check submitted credentials against the configured ones. */
export function credentialsAreValid(username: string, password: string): boolean {
  const expectedPassword = process.env.SCANNER_PASSWORD;
  if (!expectedPassword) return false;
  return (
    timingSafeEqual(username.trim().toLowerCase(), getConfiguredUser().trim().toLowerCase()) &&
    timingSafeEqual(password, expectedPassword)
  );
}

/** True when the required secrets are present; login is refused otherwise. */
export function authIsConfigured(): boolean {
  return Boolean(getSessionSecret() && process.env.SCANNER_PASSWORD);
}

export function isProxyAuthorized(request: { headers: { get(name: string): string | null } }): boolean {
  const token = process.env.SHARED_API_TOKEN;
  return Boolean(token && timingSafeEqual(request.headers.get('authorization') || '', `Bearer ${token}`));
}

export const sessionCookieOptions = {
  httpOnly: true,
  sameSite: 'lax' as const,
  secure: process.env.NODE_ENV === 'production',
  path: '/',
  maxAge: SESSION_MAX_AGE_SECONDS,
};
