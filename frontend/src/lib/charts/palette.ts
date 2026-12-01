import { store } from '../state.svelte';

// Chart colours, checked with the dataviz validator (light surface #fff, dark #1b1d21).
// Categorical slots in fixed order; never cycled. Text never uses these.
// Dark mode uses the same hues, stepped for the dark surface (not an automatic flip).
const SERIES_LIGHT = ['#257de0', '#f47230', '#00b894'];
const SERIES_DARK = ['#338ced', '#e76624', '#00a888'];
/** The categorical slots for the current theme. */
export function series(): string[] {
  return store.dark ? SERIES_DARK : SERIES_LIGHT;
}
/** @deprecated use series(); kept for the light default */
export const SERIES = SERIES_LIGHT;

// Sequential blue for magnitude: near zero recedes toward the surface, more stands out.
const HEAT_LIGHT = ['#cce3fd', '#9dc8f7', '#6aabf1', '#338ced', '#2370cd', '#1757ac', '#0e3d7e'];
const HEAT_DARK = ['#173257', '#1a4a8a', '#1f5fb0', '#2a74d2', '#3d8bea', '#6aabf1', '#b6d5f8'];
export function heatSteps(): string[] {
  return store.dark ? HEAT_DARK : HEAT_LIGHT;
}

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
