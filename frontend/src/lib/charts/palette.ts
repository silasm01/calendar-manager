// Chart colours (validated with the dataviz validator, light surface #fff).
// Categorical slots in fixed order; never cycled. Text never uses these.
export const SERIES = ['#257de0', '#f47230', '#00b894'];
// Sequential blue, light -> dark (for magnitude).
export const BLUE = ['#cce3fd', '#b6d5f8', '#9dc8f7', '#84b9f3', '#6aabf1', '#519ced', '#338ced', '#257de0', '#2370cd', '#1b64be', '#1757ac', '#0f4a96', '#0e3d7e'];
export const GRID = '#ecece8';

/** A clean step (1, 2 or 5 × 10^k) so that about `n` steps reach v. */
export function niceStep(v: number, n = 4): number {
  const raw = Math.max(v, 1e-9) / n;
  const p = Math.pow(10, Math.floor(Math.log10(raw)));
  for (const m of [1, 2, 5, 10]) if (m * p >= raw) return Math.max(m * p, v >= 4 ? 1 : 0);
  return 10 * p;
}
export function niceMax(v: number, n = 4): number {
  if (v <= 0) return n;
  const step = niceStep(v, n);
  return Math.ceil(v / step) * step;
}
/** Gridline values 0..max on clean steps. */
export function ticks(max: number, n = 4): number[] {
  const step = niceStep(max, n);
  const out: number[] = [];
  for (let t = 0; t <= max + 1e-9; t += step) out.push(Math.round(t * 1000) / 1000);
  return out;
}
export function fmt(v: number): string {
  if (Math.abs(v) >= 10000) return `${Math.round(v / 1000)}K`;
  return Number.isInteger(v) ? v.toLocaleString('en-GB') : v.toLocaleString('en-GB', { maximumFractionDigits: 1 });
}
