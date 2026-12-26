// Runs in the background of the browser, also when our page is closed.
const FALLBACK = { title: "Tomorrow's air in Pakistan", body: "Open to see the new forecast.", url: "/", lang: "en" };

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));

async function newest() {
  try {
    const saved = await (await caches.open("settings")).match("/alert-settings");
    const { city, lang } = await saved.json();
    const r = await fetch(`/api/alert?city=${encodeURIComponent(city)}&lang=${lang}`, { cache: "no-store" });
    if (r.ok) return await r.json();
  } catch (e) { /* no internet right now: show the short message */ }
  return FALLBACK;
}

self.addEventListener("push", e => e.waitUntil(newest().then(m =>
  self.registration.showNotification(m.title, {
    body: m.body, lang: m.lang, dir: m.lang === "ur" ? "rtl" : "ltr",
    icon: "/icon-192.png", tag: "smog", renotify: true, data: m.url }))));

self.addEventListener("notificationclick", e => {
  e.notification.close();
  e.waitUntil(self.clients.openWindow(e.notification.data || "/"));
});
