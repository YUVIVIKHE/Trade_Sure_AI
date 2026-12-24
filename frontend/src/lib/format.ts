/** Adds Indian or international digit grouping to a decimal string without using floats. */
export function money(value: string | number | null | undefined, currency?: string | null): string {
  if (value === null || value === undefined || value === '') return '—'
  const [whole, fraction] = String(value).replace('-', '').split('.')
  let grouped: string
  if (!currency || currency === 'INR') {
    const head = whole.slice(0, -3)
    grouped = head ? head.replace(/\B(?=(\d{2})+$)/g, ',') + ',' + whole.slice(-3) : whole
  } else grouped = whole.replace(/\B(?=(\d{3})+$)/g, ',')
  const sign = String(value).startsWith('-') ? '-' : ''
  return `${currency ? currency + ' ' : ''}${sign}${grouped}${fraction ? '.' + fraction : ''}`
}

export const words = (value?: string | null) =>
  value ? value.replace(/_/g, ' ').toLowerCase().replace(/^\w/, (c) => c.toUpperCase()).replace(/\b(isin|sop)\b/gi, (w) => w.toUpperCase()) : '—'

export const when = (iso?: string | null) =>
  iso ? new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' }) : '—'
