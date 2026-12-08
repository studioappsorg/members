/**
 * Talking to the Members API from the browser.
 *
 * The session cookie travels automatically. Every change also carries the session's CSRF
 * token, which the server checks so other websites can't act on the user's behalf. Errors
 * arrive as RFC 9457 problem details and are thrown as ApiError.
 */

import { API_ROOT } from './base';

export interface FieldError {
  location: string;
  message: string;
}

export class ApiError extends Error {
  readonly status: number;
  readonly type: string;
  readonly detail: string | undefined;
  readonly errors: FieldError[];

  constructor(status: number, body: Record<string, unknown> | null) {
    super(String(body?.title ?? `Request failed (${status})`));
    this.status = status;
    this.type = String(body?.type ?? '');
    this.detail = typeof body?.detail === 'string' ? body.detail : undefined;
    this.errors = Array.isArray(body?.errors) ? (body.errors as FieldError[]) : [];
  }

  get summary(): string {
    if (this.errors.length) return this.errors.map((e) => `${e.location.replace(/^body\./, '')}: ${e.message}`).join(' ');
    return this.detail ? `${this.message}. ${this.detail}` : this.message;
  }
}

/** Hears about it whenever something has been changed here. */
export const changes = new EventTarget();

let csrfToken: string | null = null;
let onSignedOut: (() => void) | null = null;

export function setCsrfToken(token: string | null): void {
  csrfToken = token;
}

export function csrf(): string | null {
  return csrfToken;
}

export function onSessionEnded(handler: () => void): void {
  onSignedOut = handler;
}

type Method = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';

export async function api<T>(path: string, method: Method = 'GET', body?: unknown): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json' };
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  if (method !== 'GET' && csrfToken) headers['X-CSRF-Token'] = csrfToken;
  const response = await fetch(`${API_ROOT}${path}`, {
    method,
    headers,
    credentials: 'same-origin',
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (method !== 'GET' && response.ok) changes.dispatchEvent(new Event('change'));
  if (response.status === 204) return undefined as T;
  const data: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const problem = (data && typeof data === 'object' ? data : null) as Record<string, unknown> | null;
    if (response.status === 401 && !path.startsWith('/auth/')) onSignedOut?.();
    throw new ApiError(response.status, problem);
  }
  return data as T;
}

/** Upload a file with extra form fields. */
export async function uploadForm<T>(path: string, form: FormData): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json' };
  if (csrfToken) headers['X-CSRF-Token'] = csrfToken;
  const response = await fetch(`${API_ROOT}${path}`, { method: 'POST', body: form, headers, credentials: 'same-origin' });
  const data: unknown = await response.json().catch(() => null);
  if (!response.ok) throw new ApiError(response.status, (data ?? null) as Record<string, unknown> | null);
  return data as T;
}

/** A download link for a GET endpoint (cookies carry the session). */
export function apiUrl(path: string): string {
  return `${API_ROOT}${path}`;
}

/** Every page of a list endpoint, for small collections. */
export async function all<T>(path: string): Promise<T[]> {
  const items: T[] = [];
  let cursor: string | null = null;
  do {
    const sep = path.includes('?') ? '&' : '?';
    const page: Page<T> = await api<Page<T>>(`${path}${sep}limit=500${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`);
    items.push(...page.data);
    cursor = page.next_cursor;
  } while (cursor);
  return items;
}

export interface Page<T> {
  data: T[];
  next_cursor: string | null;
}

export * from './types';
import type { Session } from './types';
export type { Session };
