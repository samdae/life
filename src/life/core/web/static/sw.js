/* Service worker: web push only. It caches nothing, so no personal data is stored by it.
   The notice carries life's icon, and a white-on-clear badge, which Android draws as the
   small icon in the status bar (a coloured badge shows as the browser's own shape). */
"use strict";

var ICON = "/static/icons/icon-192.png";
var BADGE = "/static/icons/badge-96.png";

self.addEventListener("install", function () {
  self.skipWaiting();
});

self.addEventListener("activate", function (event) {
  event.waitUntil(self.clients.claim());
});

self.addEventListener("push", function (event) {
  var payload = {};
  try {
    payload = event.data ? event.data.json() : {};
  } catch (e) {
    payload = { body: event.data ? event.data.text() : "" };
  }
  var title = typeof payload.title === "string" && payload.title ? payload.title : "life";
  var body = typeof payload.body === "string" ? payload.body : "";
  var url = typeof payload.url === "string" && payload.url.charAt(0) === "/" ? payload.url : "/";
  var options = { body: body, icon: ICON, badge: BADGE, data: { url: url }, lang: "ko" };
  if (typeof payload.tag === "string" && payload.tag) {
    options.tag = payload.tag; /* a newer briefing replaces the older notice */
    options.renotify = true;
  }
  /* quiet_on: a notice about the chat is not shown while the chat is open in front */
  var quietOn = typeof payload.quiet_on === "string" ? payload.quiet_on : "";
  event.waitUntil(
    (quietOn ? self.clients.matchAll({ type: "window" }) : Promise.resolve([])).then(function (windows) {
      for (var i = 0; i < windows.length; i++) {
        var w = windows[i];
        if (w.focused && w.visibilityState === "visible" && new URL(w.url).pathname === quietOn) return null;
      }
      return self.registration.showNotification(title, options);
    })
  );
});

self.addEventListener("notificationclick", function (event) {
  event.notification.close();
  var data = event.notification.data || {};
  var target = new URL(data.url || "/", self.location.origin).href;
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then(function (windows) {
      for (var i = 0; i < windows.length; i++) {
        var client = windows[i];
        if (client.url.indexOf(self.location.origin) === 0 && "focus" in client) {
          return client.focus().then(function (focused) {
            if (focused && "navigate" in focused) return focused.navigate(target);
            return focused;
          });
        }
      }
      return self.clients.openWindow(target);
    })
  );
});
