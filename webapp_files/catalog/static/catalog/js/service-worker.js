const CACHE_NAME = "bikeway-v1";

const OFFLINE_URL = "/";

self.addEventListener("install", event => {
  event.waitUntil(
    caches.open(CACHE_NAME).then(cache => cache.add(OFFLINE_URL))
  );
  self.skipWaiting();
});

self.addEventListener("activate", event => {
  event.waitUntil(
    caches.keys().then(keys =>
      Promise.all(
        keys
          .filter(key => key !== CACHE_NAME)
          .map(key => caches.delete(key))
      )
    ).then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", event => {
  if (event.request.method !== "GET") return;

  event.respondWith(
    fetch(event.request)
      .catch(() => caches.match(event.request))
      .catch(() => caches.match(OFFLINE_URL))
  );
});

// --- Push notifications (claim S80, see catalog/push.py) -----------------
// The browser wakes this worker when the server sends a push, even if the
// app is closed. The message is JSON: {title, body, url, tag}.
self.addEventListener("push", event => {
  let message = {};
  try {
    message = event.data ? event.data.json() : {};
  } catch (error) {
    message = { body: event.data ? event.data.text() : "" };
  }

  event.waitUntil(
    self.registration.showNotification(message.title || "BikeWay", {
      body: message.body || "",
      icon: "/static/catalog/icons/icon-192.png",
      badge: "/static/catalog/icons/icon-192.png",
      // Same tag = the new notification replaces the old one.
      tag: message.tag || "bikeway",
      data: { url: message.url || "/" },
    })
  );
});

// Tapping the notification opens its page, reusing an open app window
// when there is one.
self.addEventListener("notificationclick", event => {
  event.notification.close();
  const url = new URL(event.notification.data?.url || "/", self.location.origin).href;

  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then(windows => {
      for (const client of windows) {
        if (new URL(client.url).origin === self.location.origin && "focus" in client) {
          return client.focus().then(focused => focused.navigate(url));
        }
      }
      return self.clients.openWindow(url);
    })
  );
});