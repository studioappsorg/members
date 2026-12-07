import type { Price } from './api';

export function money(cents: number, currency: string): string {
  const digits = currency === 'JPY' ? 1 : 100;
  return (cents / digits).toLocaleString(undefined, { style: 'currency', currency });
}

/** "A$19.00 a month, after 7 days free". */
export function describePrice(p: Price): string {
  const amount = money(p.amount, p.currency);
  switch (p.kind) {
    case 'free': return p.access_days ? `Free for ${p.access_days} days` : 'Free';
    case 'one_off': return p.access_days ? `${amount} once, for ${p.access_days} days` : `${amount} once`;
    case 'recurring': return `${amount} a ${p.interval}${p.trial_days ? `, after ${p.trial_days} days free` : ''}`;
    case 'plan': return `${p.payments} payments of ${amount}, one a ${p.interval}`;
  }
}
