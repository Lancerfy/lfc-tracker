// LFC Tracker offline cache. Only same-origin files are cached; live match data from ESPN is never stored.
const CACHE = "lfc-e5184615ca";
const SHELL = ["./", "index.html", "data.json", "manifest.webmanifest", "icon-192.png", "icon-512.png", "apple-touch-icon.png"];
self.addEventListener("install", e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k.startsWith("lfc-") && k !== CACHE).map(k => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener("fetch", e => {
  const u = new URL(e.request.url);
  if (e.request.method !== "GET" || u.origin !== self.location.origin) return;
  // network first, so updates show straight away; fall back to the saved copy when offline
  // no-cache: always check with the server (cheap: unchanged files come back as 304), so the Home Screen app never shows an old version
  e.respondWith(fetch(u.href, { cache: "no-cache", credentials: "same-origin" }).then(r => {
    if (r.ok && r.type === "basic") { const c = r.clone(); caches.open(CACHE).then(x => x.put(e.request, c)); }
    return r;
  }).catch(() => caches.match(e.request, { ignoreSearch: true }).then(r => r || caches.match("index.html"))));
});
// Alerts: match alerts arrive encrypted with their text; ticket/news alerts may arrive empty, and then the
// text comes from our own data.json. Everything is shown as plain text.
self.addEventListener("push", e => {
  const s = (v, n) => typeof v === "string" ? v.slice(0, n) : "";
  const show = p => {
    p = p && typeof p === "object" ? p : {};
    const link = /^#[a-z]+$/.test(s(p.url, 20)) ? "./" + p.url : "./";
    return self.registration.showNotification(s(p.title, 80) || "Liverpool FC Tracker", {
      body: s(p.body, 200) || "There's a new update in the app.", tag: s(p.tag, 60) || s(p.id, 40) || "lfc", renotify: true, icon: "icon-192.png", badge: "icon-192.png", data: { url: link }
    });
  };
  let p = null; try { p = e.data ? e.data.json() : null; } catch (_) { p = null; }
  e.waitUntil(p ? show(p) : fetch("data.json?alert=" + Date.now(), { cache: "no-store" }).then(r => r.json()).catch(() => null).then(d => show(d && d.push)));
});
self.addEventListener("notificationclick", e => {
  e.notification.close();
  const url = new URL((e.notification.data && e.notification.data.url) || "./", self.registration.scope).href;
  e.waitUntil(self.clients.matchAll({ type: "window", includeUncontrolled: true }).then(cs => {
    const c = cs.find(x => x.url.startsWith(self.registration.scope));
    return c ? c.navigate(url).then(w => (w || c).focus()) : self.clients.openWindow(url);
  }));
});
