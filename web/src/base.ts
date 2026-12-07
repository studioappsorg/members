/**
 * Where the app lives: "/" when it runs on its own host, "/members/" beside StudioHub.
 * The server writes it into the page (window.MB_BASE). Screens work with app paths like
 * "/products/prd_1"; these helpers turn them into real addresses and back.
 */

declare global {
  interface Window {
    MB_BASE?: string;
  }
}

const raw = typeof window !== 'undefined' && window.MB_BASE && !window.MB_BASE.includes('%') ? window.MB_BASE : '/';
export const BASE = raw.endsWith('/') ? raw : `${raw}/`;

/** "/products" → "/members/products". */
export function toUrl(appPath: string): string {
  return BASE + appPath.replace(/^\//, '');
}

/** "/members/products" → "/products". */
export function fromUrl(pathname: string): string {
  if (pathname.startsWith(BASE)) return '/' + pathname.slice(BASE.length);
  if (pathname === BASE.replace(/\/$/, '')) return '/';
  return pathname;
}

/** The API's address, e.g. "/members/api/v1". */
export const API_ROOT = `${BASE}api/v1`;
