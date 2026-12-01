<script lang="ts">
  import { page } from '$app/state';
  import Icon from './Icon.svelte';
  import { ago } from './format';
  import { store } from './state.svelte';
  import { info } from './settingsInfo.svelte';

  const p = $derived(info.push?.prefs);
  const pushLine = $derived.by(() => {
    if (!info.push) return 'Push, quiet hours, daily summary';
    if (!p?.enabled) return 'Off';
    const parts = [info.push.devices.length ? `On · ${info.push.devices.length} ${info.push.devices.length === 1 ? 'device' : 'devices'}` : 'No device yet'];
    if (p.quiet_start && p.quiet_end) parts.push(`quiet ${p.quiet_start.slice(0, 5)}–${p.quiet_end.slice(0, 5)}`);
    if (p.daily_at) parts.push(`daily ${p.daily_at.slice(0, 5)}`);
    return parts.join(' · ');
  });
  const lastBackup = $derived(info.backups?.files?.[0]?.created ?? null);
  const groups = $derived([
    { head: 'Calendars', items: [
      { href: '/settings/calendars', icon: 'week', label: 'Calendars',
        sub: `${store.sources.length} to read from${info.targets ? ` · ${info.targets.length} to write to` : ''} · routes` }] },
    { head: 'App', items: [
      { href: '/settings/notifications', icon: 'bell', label: 'Notifications', sub: pushLine },
      { href: '/settings/appearance', icon: 'sun', label: 'Appearance', sub: { system: 'Follows the system', light: 'Light', dark: 'Dark' }[store.theme] },
      { href: '/settings/modules', icon: 'grid', label: 'Modules',
        sub: info.modules ? `${info.modules.filter((m) => m.enabled).length} of ${info.modules.length} on` : 'Extra features' }] },
    { head: 'Data and safety', items: [
      { href: '/settings/writes', icon: 'shield', label: 'Write safety',
        sub: `${store.me?.write_mode === 'live' ? 'Live' : 'Dry run'} · planned writes` },
      { href: '/settings/backups', icon: 'archive', label: 'Backups',
        sub: info.backups && !info.backups.available ? 'Not available' : lastBackup ? `Last ${ago(lastBackup)} · ${info.backups?.files.length} kept` : 'No backup yet' }] }
  ]);
  const here = (href: string) => page.url.pathname === href || page.url.pathname.startsWith(href + '/');
</script>

{#each groups as g (g.head)}
  <div class="listhead">{g.head}</div>
  <nav class="listcard" aria-label={g.head}>
    {#each g.items as it (it.href)}
      <a class="li" href={it.href} aria-current={here(it.href) ? 'page' : undefined}>
        <span class="lic"><Icon name={it.icon} size={20} /></span>
        <span class="lt"><b>{it.label}</b><small>{it.sub}</small></span>
        <span class="chev"><Icon name="right" size={18} /></span>
      </a>
    {/each}
  </nav>
{/each}
