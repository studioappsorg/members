/**
 * The open account's settings every screen uses: how dates are written, what roles are called,
 * and which fields StudioHub looks after. Loaded once, before the first screen shows.
 */

import { api, type AccountSettings, type Role } from './api';

const DEFAULTS: AccountSettings = {
  general: { timezone: '', currency: 'AUD', week_starts: 1, date_format: '' },
  role_names: { owner: 'Owner', user: 'User' },
  locked: {},
  business: { types: [], chosen: false, choices: [], words: { credit: 'credit', credits: 'credits', library: 'Library', lead: 'Your library' }, templates: [] },
};

let current: AccountSettings = DEFAULTS;

export async function loadAccountSettings(): Promise<void> {
  current = await api<AccountSettings>('/settings').catch(() => DEFAULTS);
}

export function currency(): string {
  return current.general.currency;
}

export function roleName(role: Role): string {
  return current.role_names[role];
}

const LOCALES = { dmy: 'en-AU', mdy: 'en-US', ymd: 'en-CA' } as const;

/** The language tag dates are written in: undefined means as the browser does. */
export function dateLocale(): string | undefined {
  const format = current.general.date_format;
  return format ? LOCALES[format] : undefined;
}

const DAY = { day: '2-digit', month: '2-digit', year: 'numeric' } as const;

export function formatDateTime(when: Date): string {
  const locale = dateLocale();
  return locale
    ? when.toLocaleString(locale, { ...DAY, hour: 'numeric', minute: '2-digit' })
    : when.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
}

export function formatDay(when: Date): string {
  const locale = dateLocale();
  return locale ? when.toLocaleDateString(locale, DAY) : when.toLocaleDateString(undefined, { dateStyle: 'medium' });
}

/** The words that go with what the business sells: "classes" or "credits", and so on. */
export function words(): AccountSettings['business']['words'] {
  return current.business.words;
}
