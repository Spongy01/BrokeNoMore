// Helpers for calendar days ("YYYY-MM-DD") that must not shift with the browser's time zone.
// new Date('2026-12-13') is midnight UTC, so west of UTC it formats as Dec 12. These helpers
// never build a Date from the string until they hit local noon, so the day is the same everywhere.

const DATE_ONLY = /^(\d{4})-(\d{2})-(\d{2})/

export interface DateOnly {
  year: number
  month: number // 1-12
  day: number
}

/** Reads "YYYY-MM-DD" (extra time text after it is ignored). Returns null if it isn't one. */
export function parseDateOnly(value: string): DateOnly | null {
  const m = DATE_ONLY.exec(value)
  if (!m) return null
  const year = Number(m[1])
  const month = Number(m[2])
  const day = Number(m[3])
  // Reject days that don't exist (2026-02-31); a local-time Date rolls them over.
  const check = new Date(year, month - 1, day)
  if (check.getFullYear() !== year || check.getMonth() !== month - 1 || check.getDate() !== day) {
    return null
  }
  return { year, month, day }
}

/** Formats a calendar day, e.g. "Dec 13, 2026". Falls back to the raw text if it isn't a date. */
export function formatDateOnly(
  value: string,
  options: Intl.DateTimeFormatOptions = { month: 'short', day: 'numeric', year: 'numeric' }
): string {
  const p = parseDateOnly(value)
  if (!p) return value
  // Local noon: no time zone offset can move it to another day.
  return new Date(p.year, p.month - 1, p.day, 12).toLocaleDateString('en-US', options)
}

/** "YYYY-MM" key for grouping by month (a Dec 1 day always lands in December). */
export function monthKey(value: string): string | null {
  const p = parseDateOnly(value)
  return p ? `${p.year}-${String(p.month).padStart(2, '0')}` : null
}

/** Compares two calendar days: negative if a is earlier. Unparseable values sort first. */
export function compareDateOnly(a: string, b: string): number {
  return (a.slice(0, 10) || '').localeCompare(b.slice(0, 10) || '')
}

/** Today's calendar day in the browser's time zone, as "YYYY-MM-DD". */
export function todayDateOnly(): string {
  const d = new Date()
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}
