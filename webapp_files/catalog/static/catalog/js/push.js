// Push notifications (claim S80, see catalog/push.py).
//
// Two jobs, each switched on by an element in the page:
// - #push-toggle (profile page): turn notifications on or off for this
//   browser. It asks for permission only when the rider taps the button,
//   which browsers (especially iPhones) require.
// - #ride-end (map page): when the map fires "bikeway:route-ended", tell
//   the server so it can ask for feedback a few minutes later.

function csrfToken() {
  const meta = document.querySelector('meta[name="csrf-token"]');
  return meta ? meta.content : "";
}

// --- "End route" -> record the ride ---------------------------------------

const rideEnd = document.getElementById("ride-end");
if (rideEnd) {
  document.addEventListener("bikeway:route-ended", event => {
    const routeId = Number(event.detail?.routeId);
    if (!Number.isInteger(routeId) || routeId <= 0) return;

    // The template gives the URL for route 0; swap in the real id.
    const url = rideEnd.dataset.urlTemplate.replace("/0/", `/${routeId}/`);
    const body = new FormData();
    body.append("csrfmiddlewaretoken", csrfToken());

    // sendBeacon still delivers if the rider closes the app right away.
    if (!navigator.sendBeacon || !navigator.sendBeacon(url, body)) {
      fetch(url, { method: "POST", body, credentials: "same-origin", keepalive: true })
        .catch(() => {});
    }
  });
}

// --- Profile: turn notifications on / off --------------------------------

const toggle = document.getElementById("push-toggle");
if (toggle) {
  const status = document.getElementById("push-status");
  const subscribeUrl = toggle.dataset.subscribeUrl;
  const publicKey = toggle.dataset.vapidPublicKey;

  const supported =
    "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;

  // The VAPID key is base64url text; subscribe() wants the raw bytes.
  function keyBytes(base64url) {
    const base64 = (base64url + "=".repeat((4 - (base64url.length % 4)) % 4))
      .replace(/-/g, "+")
      .replace(/_/g, "/");
    return Uint8Array.from(atob(base64), c => c.charCodeAt(0));
  }

  function sendSubscription(method, subscription) {
    return fetch(subscribeUrl, {
      method,
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken() },
      body: JSON.stringify(subscription.toJSON()),
    }).then(response => {
      if (!response.ok) throw new Error(`Server said ${response.status}`);
    });
  }

  function show(isOn, message) {
    toggle.hidden = false;
    toggle.disabled = false;
    toggle.setAttribute("aria-pressed", String(isOn));
    toggle.textContent = isOn ? gettext("Turn off notifications") : gettext("Turn on notifications");
    toggle.classList.toggle("pf-btn--primary", !isOn);
    toggle.classList.toggle("pf-btn--outline", isOn);
    status.textContent =
      message ||
      (isOn
        ? gettext("Notifications are on for this device.")
        : gettext("Get a reminder to rate your ride, and a nudge if you haven't ridden in a while."));
  }

  async function currentSubscription() {
    const registration = await navigator.serviceWorker.ready;
    return registration.pushManager.getSubscription();
  }

  async function turnOn() {
    const permission = await Notification.requestPermission();
    if (permission !== "granted") {
      show(false, gettext("Notifications are blocked. Allow them for this site in your browser settings, then try again."));
      return;
    }
    const registration = await navigator.serviceWorker.ready;
    const subscription = await registration.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: keyBytes(publicKey),
    });
    await sendSubscription("POST", subscription);
    show(true);
  }

  async function turnOff() {
    const subscription = await currentSubscription();
    if (subscription) {
      // Tell the server first (it needs the endpoint), then the browser.
      await sendSubscription("DELETE", subscription).catch(() => {});
      await subscription.unsubscribe();
    }
    show(false);
  }

  async function init() {
    if (!supported) {
      const isIos = /iPhone|iPad|iPod/.test(navigator.userAgent);
      status.textContent = isIos
        ? gettext("On iPhone, add BikeWay to your Home Screen (Share, then Add to Home Screen) and open it from there to turn on notifications.")
        : gettext("This browser can't show notifications.");
      return;
    }
    if (Notification.permission === "denied") {
      show(false, gettext("Notifications are blocked. Allow them for this site in your browser settings."));
      return;
    }
    const subscription = await currentSubscription();
    if (subscription) {
      // Re-send in case the server forgot it (e.g. another account logged
      // in on this browser in between).
      await sendSubscription("POST", subscription).catch(() => {});
    }
    show(Boolean(subscription));
  }

  toggle.addEventListener("click", async () => {
    const isOn = toggle.getAttribute("aria-pressed") === "true";
    toggle.disabled = true;
    try {
      await (isOn ? turnOff() : turnOn());
    } catch (error) {
      show(isOn, gettext("Something went wrong. Please try again."));
    }
  });

  init().catch(() => {
    status.textContent = gettext("Notifications couldn't be set up in this browser.");
  });
}
