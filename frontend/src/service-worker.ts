/// <reference types="@sveltejs/kit" />
/// <reference no-default-lib="true"/>
/// <reference lib="esnext" />
/// <reference lib="webworker" />

// Service worker: makes the app installable, keeps the app shell for
// offline start, shows push notifications and handles their buttons.

import { build, files, version } from '$service-worker';

const sw = self as unknown as ServiceWorkerGlobalScope;
const CACHE = `calmanage-${version}`;
const SHELL = [...build, ...files.filter((f) => !f.endsWith('.webmanifest'))];

sw.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE).then((c) => c.addAll([...SHELL, '/'])).then(() => sw.skipWaiting())
  );
});

sw.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => sw.clients.claim())
  );
});

sw.addEventListener('fetch', (event) => {
  const req = event.request;
  const url = new URL(req.url);
  if (req.method !== 'GET' || url.origin !== sw.location.origin) return;
  if (url.pathname.startsWith('/api/') || url.pathname === '/health') return; // always live

  if (SHELL.includes(url.pathname)) {
    // Built files never change under one name: cache first.
    event.respondWith(caches.match(req).then((hit) => hit ?? fetch(req)));
    return;
  }
  if (req.mode === 'navigate') {
    // Pages: network first, the cached app shell when offline.
    event.respondWith(
      fetch(req).catch(async () => (await caches.match('/')) ?? Response.error())
    );
  }
});

interface PushPayload {
  title: string;
  body: string;
  tag: string;
  url: string;
  actions: { action: string; title: string }[];
  token: string | null;
}

sw.addEventListener('push', (event) => {
  let data: PushPayload;
  try {
    data = event.data?.json() as PushPayload;
  } catch {
    data = { title: 'CalManage', body: event.data?.text() ?? '', tag: 'message', url: '/', actions: [], token: null };
  }
  event.waitUntil(
    sw.registration.showNotification(data.title, {
      body: data.body,
      tag: data.tag,
      icon: '/icon-192.png',
      badge: '/badge-96.png',
      data: { url: data.url, token: data.token },
      // @ts-expect-error: "actions" is in the Notifications API but not in every TS lib
      actions: data.actions
    })
  );
});

async function openApp(url: string) {
  const all = await sw.clients.matchAll({ type: 'window', includeUncontrolled: true });
  for (const c of all) {
    if (new URL(c.url).origin === sw.location.origin) {
      await c.focus();
      if ('navigate' in c) await (c as WindowClient).navigate(url);
      return;
    }
  }
  await sw.clients.openWindow(url);
}

sw.addEventListener('notificationclick', (event) => {
  const n = event.notification;
  const { url, token } = (n.data ?? {}) as { url: string; token: string | null };
  n.close();

  if (!event.action || !token) {
    event.waitUntil(openApp(url || '/'));
    return;
  }

  event.waitUntil((async () => {
    try {
      const res = await fetch('/api/push/action', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'same-origin',
        body: JSON.stringify({ token, action: event.action })
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.detail ?? 'The action failed');
      const done = event.action === 'share' ? 'Shared' : event.action === 'later' ? 'Later' : 'Skipped';
      const dry = body.write_mode === 'live' || event.action === 'later' ? '' : ' (dry run: nothing sent)';
      await sw.registration.showNotification(`${done}${dry}`, {
        body: n.body ? n.title : '',
        tag: `done-${n.tag}`,
        icon: '/icon-192.png',
        badge: '/badge-96.png',
        silent: true
      });
      setTimeout(async () => {
        for (const x of await sw.registration.getNotifications({ tag: `done-${n.tag}` })) x.close();
      }, 4000);
    } catch (e) {
      await sw.registration.showNotification('Could not save the decision', {
        body: `${(e as Error).message}. Open the app to decide.`,
        tag: `err-${n.tag}`,
        icon: '/icon-192.png',
        badge: '/badge-96.png',
        data: { url, token: null }
      });
    }
  })());
});
