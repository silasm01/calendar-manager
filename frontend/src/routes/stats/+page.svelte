<script lang="ts">
  import { onMount } from 'svelte';
  import { api, ApiError } from '$lib/api';
  import { toast } from '$lib/state.svelte';
  import Columns from '$lib/charts/Columns.svelte';
  import Heatmap from '$lib/charts/Heatmap.svelte';
  import LineChart from '$lib/charts/LineChart.svelte';
  import MeterList from '$lib/charts/MeterList.svelte';
  import NumbersTable from '$lib/charts/NumbersTable.svelte';
  import StackedColumns from '$lib/charts/StackedColumns.svelte';
  import { series as seriesColors } from '$lib/charts/palette';

  type Series = { key: string; name: string; values: number[]; color?: string };
  type Stats = {
    range: { start: string; end: string; days: number; unit: 'week' | 'month' };
    kpi: { decided: number; by_hand: number; by_rule: number; rule_share: number | null; median_wait_hours: number | null; shared_share: number | null };
    methods: { buckets: string[]; series: Series[] };
    busy: { buckets: string[]; series: Series[] };
    heat: { sources: string[]; minutes: number[][] };
    share_rate: { key: string; name: string; color: string; shared: number; skipped: number }[];
    work: null | { sources: string[]; shifts: number; hours: number; avg_shift_hours: number | null; evening_share: number | null;
      weekend_share: number | null; per_month: { month: string; hours: number }[] };
    top_titles: { source: string; title: string; shared: number; skipped: number; total: number }[];
    all_sources: { key: string; name: string; color: string; protect: boolean }[];
  };

  const RANGES = [{ days: 28, label: '4 weeks' }, { days: 91, label: '3 months' }, { days: 365, label: '12 months' }];
  let days = $state(28);
  let heat = $state<string[]>([]);
  let data = $state<Stats | null>(null);
  let loading = $state(false);
  let off = $state(false);

  async function load() {
    loading = true;
    try {
      const q = new URLSearchParams({ days: String(days) });
      if (heat.length) q.set('heat', heat.join(','));
      data = await api<Stats>(`/api/m/stats?${q}`);
      if (!heat.length) heat = [...data.heat.sources];
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) off = true;
      else toast((e as Error).message, 'error');
    } finally {
      loading = false;
    }
  }
  onMount(load);

  const pd = (iso: string) => new Date(`${iso}T12:00:00`);
  const bl = (iso: string) => new Intl.DateTimeFormat('en-GB', data?.range.unit === 'month' ? { month: 'short' } : { day: 'numeric', month: 'short' }).format(pd(iso));
  const ml = (iso: string) => new Intl.DateTimeFormat('en-GB', { month: 'short' }).format(pd(iso));
  const pct = (v: number | null) => (v === null ? '–' : `${Math.round(v * 100)}%`);
  const hrs = (v: number | null) => {
    if (v === null) return '–';
    if (v < 1) return `${Math.round(v * 60)} min`;
    if (v < 48) return `${v.toLocaleString('en-GB', { maximumFractionDigits: 1 })} h`;
    return `${Math.round(v / 24)} days`;
  };
  const methodSeries = $derived((data?.methods.series ?? []).map((s, i) => ({ ...s, color: seriesColors()[i] })));
  const busySeries = $derived((data?.busy.series ?? []).filter((s) => s.values.some((v) => v > 0)).map((s) => ({ ...s, color: s.color ?? seriesColors()[0] })));
  const noDecisions = $derived(!!data && data.kpi.decided === 0);

  function setRange(d: number) { days = d; load(); }
  function toggleHeat(k: string) {
    const next = heat.includes(k) ? heat.filter((x) => x !== k) : [...heat, k];
    if (!next.length) return;
    heat = next;
    load();
  }
</script>

<svelte:head><title>Statistics · CalManage</title></svelte:head>

<div class="page">
  <h1>Statistics</h1>

  {#if off}
    <section class="card"><p class="small">The Statistics module is off. Turn it on in <a href="/settings/modules">Settings → Modules</a>.</p></section>
  {:else}
    <div class="filters" role="radiogroup" aria-label="Time range">
      <div class="segmented">
        {#each RANGES as r}<button role="radio" aria-checked={days === r.days} onclick={() => setRange(r.days)}>{r.label}</button>{/each}
      </div>
      {#if data}<span class="tiny">{pd(data.range.start).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })} – today</span>{/if}
    </div>

    {#if data}
      <div class="body" class:dim={loading}>
        <div class="kpis">
          <div class="tile"><div class="tl">Decisions</div><div class="tv">{data.kpi.decided}</div>
            <div class="ts">{data.kpi.by_hand} by you · {data.kpi.by_rule} by rules</div></div>
          <div class="tile"><div class="tl">Decided by rules</div><div class="tv">{pct(data.kpi.rule_share)}</div>
            <div class="ts">of all decisions</div></div>
          <div class="tile"><div class="tl">Time to decide</div><div class="tv">{hrs(data.kpi.median_wait_hours)}</div>
            <div class="ts">median, from new to decided</div></div>
          <div class="tile"><div class="tl">Shared</div><div class="tv">{pct(data.kpi.shared_share)}</div>
            <div class="ts">of the events you decided</div></div>
        </div>

        <section class="card">
          <h3>How events were decided</h3>
          <p class="sub">Per {data.range.unit}. More "By a rule" means less work for you.</p>
          {#if noDecisions}<p class="small muted">No decisions in this period yet.</p>
          {:else}
            <StackedColumns labels={data.methods.buckets.map(bl)} series={methodSeries} partial />
            <NumbersTable head={[data.range.unit === 'week' ? 'Week of' : 'Month', ...methodSeries.map((s) => s.name)]}
              rows={data.methods.buckets.map((b, i) => [bl(b), ...methodSeries.map((s) => s.values[i])])} />
          {/if}
        </section>

        <section class="card">
          <h3>Busy hours per {data.range.unit}</h3>
          <p class="sub">Time with busy events in each calendar (overlaps in one calendar count once).</p>
          {#if !busySeries.length}<p class="small muted">No busy time in this period yet.</p>
          {:else}
            <LineChart labels={data.busy.buckets.map(bl)} series={busySeries} unit=" h" partial />
            <p class="tiny">The dashed end is this {data.range.unit}, which is not over yet.</p>
            <NumbersTable head={[data.range.unit === 'week' ? 'Week of' : 'Month', ...busySeries.map((s) => s.name)]}
              rows={data.busy.buckets.map((b, i) => [bl(b), ...busySeries.map((s) => s.values[i])])} />
          {/if}
        </section>

        <section class="card">
          <h3>When you are busy</h3>
          <p class="sub">How much of each hour is busy, on average per week.</p>
          <div class="chips" role="group" aria-label="Calendars in the heatmap">
            {#each data.all_sources as s (s.key)}
              <button class:on={heat.includes(s.key)} onclick={() => toggleHeat(s.key)}><i style="background:{s.color}"></i>{s.name}</button>
            {/each}
          </div>
          <Heatmap minutes={data.heat.minutes} />
          <NumbersTable head={['Day', ...Array.from({ length: 18 }, (_, i) => `${String(i + 6).padStart(2, '0')}`)]}
            rows={['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map((d, di) => [d, ...data!.heat.minutes[di].slice(6).map((v) => `${Math.round((v / 60) * 100)}%`)])} />
        </section>

        {#if data.share_rate.length}
          <section class="card">
            <h3>Share rate per calendar</h3>
            <p class="sub">Of the events you or a rule decided.</p>
            <MeterList rows={data.share_rate.map((r) => ({ name: r.name, color: r.color, part: r.shared, whole: r.shared + r.skipped,
              text: `${r.shared} of ${r.shared + r.skipped} shared` }))} />
          </section>
        {/if}

        {#if data.work}
          <section class="card">
            <h3>Work</h3>
            <p class="sub">{data.work.sources.join(', ')} · past shifts only.</p>
            <div class="kpis small3">
              <div class="tile"><div class="tl">Hours</div><div class="tv">{data.work.hours.toLocaleString('en-GB')}</div>
                <div class="ts">{data.work.shifts} shifts</div></div>
              <div class="tile"><div class="tl">Average shift</div><div class="tv">{hrs(data.work.avg_shift_hours)}</div></div>
              <div class="tile"><div class="tl">Evening hours</div><div class="tv">{pct(data.work.evening_share)}</div><div class="ts">after 18:00</div></div>
              <div class="tile"><div class="tl">Weekend hours</div><div class="tv">{pct(data.work.weekend_share)}</div><div class="ts">Sat and Sun</div></div>
            </div>
            {#if data.work.per_month.length > 1}
              <h4>Hours per month</h4>
              <Columns labels={data.work.per_month.map((m) => ml(m.month))} values={data.work.per_month.map((m) => m.hours)} unit=" h" />
              <NumbersTable head={['Month', 'Hours']} rows={data.work.per_month.map((m) => [ml(m.month), m.hours])} />
            {/if}
          </section>
        {/if}

        {#if data.top_titles.length}
          <section class="card">
            <h3>Most common events</h3>
            <div class="tw"><table>
              <thead><tr><th>Title</th><th>Calendar</th><th class="num">Shared</th><th class="num">Skipped</th></tr></thead>
              <tbody>{#each data.top_titles as t}<tr><td>{t.title}</td><td>{t.source}</td><td class="num">{t.shared}</td><td class="num">{t.skipped}</td></tr>{/each}</tbody>
            </table></div>
          </section>
        {/if}
        <p class="tiny">The history starts when CalManage started (plus 35 days back). Only past time counts.</p>
      </div>
    {/if}
  {/if}
</div>

<style>
  .page { max-width: 760px; margin: 0 auto; padding-top: 24px; display: flex; flex-direction: column; gap: 12px; }
  h3 { font-size: 16px; }
  h4 { font-size: 13px; color: var(--ink-2); margin: 6px 0 0; }
  p { margin: 0; }
  .sub { font-size: 12px; color: var(--ink-3); margin-top: -4px; }
  .filters { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
  .body { display: flex; flex-direction: column; gap: 12px; transition: opacity .15s; }
  .body.dim { opacity: .55; }
  .kpis { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; }
  .kpis.small3 .tile { background: var(--subtle); border: none; }
  .tile { background: var(--surface); border: 1px solid var(--line); border-radius: 14px; padding: 10px 12px; display: flex; flex-direction: column; gap: 2px; min-width: 0; }
  .tl { font-size: 12px; color: var(--ink-2); }
  .tv { font-size: 24px; font-weight: 600; letter-spacing: -0.3px; color: var(--ink); }
  .ts { font-size: 11px; color: var(--ink-3); }
  .chips { display: flex; gap: 6px; flex-wrap: wrap; }
  .chips button { height: 30px; padding: 0 12px; border-radius: 15px; border: 1px solid var(--line-strong); background: var(--field); font-size: 12px; display: inline-flex; gap: 6px; align-items: center; }
  .chips button.on { background: var(--ink); color: var(--on-ink); border-color: var(--ink); }
  .chips i { width: 8px; height: 8px; border-radius: 4px; }
  .tw { overflow-x: auto; }
  table { border-collapse: collapse; width: 100%; font-size: 13px; }
  th, td { text-align: left; padding: 6px 8px; border-bottom: 1px solid var(--line); }
  th { font-size: 12px; color: var(--ink-3); font-weight: 600; }
  .num { text-align: right; font-variant-numeric: tabular-nums; }
  @media (max-width: 600px) { .kpis { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
</style>
