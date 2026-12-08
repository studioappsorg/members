/** Remembered on/off choices (thin wrapper over prefs.ts). */

import { isBoolean, usePref } from './prefs';

export function prefsBoolean(key: string, fallback: boolean): [boolean, (v: boolean) => void] {
  return usePref<boolean>(key, fallback, isBoolean);
}
