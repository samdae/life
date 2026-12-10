/* Shared helpers and behaviour used on every page. No inline script is allowed (CSP). */
(function () {
  "use strict";

  var Life = (window.Life = {});

  /* ---- pages: a page's script says what to do when its page is on screen ----
       Life.page("questions", { mount: function (root) { ... }, unmount: function () { ... } });
     The shell calls mount(root) when <main id="main" data-page="questions"> is shown (root is that
     element) and unmount() before the page leaves. A page script therefore keeps nothing from one
     showing to the next: it finds its elements in mount, and unmount stops its timers and streams.
     A page may have several parts: each script that names the page is mounted (설정 is drawn from
     the sections of many domains, each with its own script).
     Today a page is shown by a full load, so mount runs once; the page-swapping shell
     (docs/impl/12-core-web.md) calls the same two functions without a load. */
  var pages = {};
  function mountPage() {
    var main = document.getElementById("main");
    var name = main ? main.getAttribute("data-page") : null;
    (pages[name] || []).forEach(function (part) {
      if (part.on) return;
      part.on = true;
      if (part.def.mount) part.def.mount(main);
    });
  }
  Life.page = function (name, def) {
    (pages[name] = pages[name] || []).push({ def: def || {}, on: false });
    if (document.readyState !== "loading") mountPage();
  };
  document.addEventListener("DOMContentLoaded", mountPage);

  /* Show the page again with what the server has now (after saving something). Use this, not
     location.reload(): the shell will redraw only what changed, keeping scroll and focus. */
  Life.refresh = function () {
    location.reload();
  };
  /* Go to another page of life. Use this, not location.assign(): the shell will swap the page in. */
  Life.go = function (url) {
    location.assign(url);
  };
  /* Run an action by its key (life.core.actions): the same thing the chat does for the member. */
  Life.act = function (key, args, typed) {
    return Life.api("POST", "/api/actions/" + encodeURIComponent(key), { args: args || {}, typed: typed });
  };

  /* ---- fetch wrapper: always sends X-Life, turns failures into readable messages ---- */
  Life.api = async function (method, url, body) {
    var options = {
      method: method,
      headers: { "X-Life": "1", Accept: "application/json" },
      credentials: "same-origin",
    };
    if (body instanceof FormData) {
      options.body = body; /* the browser sets the multipart boundary */
    } else if (body !== undefined) {
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(body);
    }
    var response;
    try {
      response = await fetch(url, options);
    } catch (e) {
      throw new Error("서버에 연결하지 못했어요. 잠시 뒤에 다시 시도하세요.");
    }
    if (response.status === 401) {
      location.href = "/login?next=" + encodeURIComponent(location.pathname + location.search);
      throw new Error("로그인이 필요해요.");
    }
    var data = null;
    try {
      data = await response.json();
    } catch (e) {
      data = null;
    }
    if (!response.ok) {
      var err = new Error((data && data.error) || "요청을 처리하지 못했어요.");
      err.data = data;
      err.status = response.status;
      throw err;
    }
    return data;
  };

  /* ---- busy state on a button while a request runs ---- */
  /* The button's own nodes come back afterwards, so an icon button keeps its svg. */
  Life.busy = async function (button, work, busyLabel) {
    var original = Array.prototype.slice.call(button.childNodes);
    button.disabled = true;
    button.classList.add("is-busy");
    button.setAttribute("aria-busy", "true");
    if (busyLabel) button.textContent = busyLabel;
    try {
      return await work();
    } finally {
      button.disabled = false;
      button.classList.remove("is-busy");
      button.removeAttribute("aria-busy");
      button.replaceChildren.apply(button, original);
    }
  };

  /* ---- messages ---- */
  Life.showError = function (box, message) {
    if (!box) return;
    box.textContent = message;
    box.hidden = !message;
  };

  Life.errorBox = function (el) {
    var scope = el.closest("[data-entry],[data-state-panel],[data-pending-banner],[data-question],[data-push-panel],form,section,article");
    return scope ? scope.querySelector("[data-error]") : null;
  };

  /* life-ui.js (loaded first) draws toasts, dialogs and pickers */
  Life.toast = function (message, opts) {
    return window.LifeUI ? window.LifeUI.toast(message, opts) : null;
  };
  Life.confirm = function (message, opts) {
    return window.LifeUI ? window.LifeUI.confirm(message, opts) : Promise.resolve(window.confirm(message));
  };

  /* ---- 다가오는 일 → ✓: hide the row (home, briefing), with 되돌리기 ---- */
  function fold(row, open, done) {
    var height = row.scrollHeight;
    var frames = [{ height: height + "px", opacity: 1 }, { height: "0px", opacity: 0 }];
    if (open) frames.reverse();
    if (!row.animate || matchMedia("(prefers-reduced-motion: reduce)").matches) { if (done) done(); return; }
    row.animate(frames, { duration: 240, easing: "cubic-bezier(0.2, 0.8, 0.2, 1)" }).onfinish = done || null;
  }
  document.addEventListener("click", async function (event) {
    var btn = event.target.closest("[data-coming-seen]");
    if (!btn) return;
    var row = btn.closest("[data-coming]");
    var body = { key: row.getAttribute("data-coming"), date: row.getAttribute("data-date") };
    var parent = row.parentNode;
    var next = row.nextSibling;
    btn.disabled = true;
    try {
      await Life.api("POST", "/api/coming/seen", body);
    } catch (e) {
      btn.disabled = false;
      Life.toast(e.message || "숨기지 못했어요.");
      return;
    }
    fold(row, false, function () { row.remove(); });
    Life.toast("다가오는 일에서 숨겼어요.", {
      action: "되돌리기",
      onAction: async function () {
        try {
          await Life.api("POST", "/api/coming/seen", Object.assign({ undo: true }, body));
        } catch (e) {
          Life.toast(e.message || "되돌리지 못했어요.");
          return;
        }
        parent.insertBefore(row, next && next.parentNode === parent ? next : null);
        btn.disabled = false;
        fold(row, true);
      },
    });
  });

  /* ---- push helpers (used by settings.js and the silent re-subscribe below) ---- */
  function keyToBytes(base64url) {
    var padding = "=".repeat((4 - (base64url.length % 4)) % 4);
    var raw = atob((base64url + padding).replace(/-/g, "+").replace(/_/g, "/"));
    var bytes = new Uint8Array(raw.length);
    for (var i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
    return bytes;
  }

  Life.push = {
    supported: function () {
      return "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
    },
    current: async function () {
      var reg = await navigator.serviceWorker.ready;
      return reg.pushManager.getSubscription();
    },
    subscribe: async function () {
      var permission = await Notification.requestPermission();
      if (permission !== "granted") {
        throw new Error("알림 권한이 꺼져 있어요. 브라우저나 기기 설정에서 허용해 주세요.");
      }
      var reg = await navigator.serviceWorker.ready;
      var keyData = await Life.api("GET", "/api/push/key");
      var subscription = await reg.pushManager.getSubscription();
      if (!subscription) {
        var options = { userVisibleOnly: true, applicationServerKey: keyToBytes(keyData.key) };
        try {
          subscription = await reg.pushManager.subscribe(options);
        } catch (e) {
          if (e && e.name === "InvalidStateError") {
            var stale = await reg.pushManager.getSubscription();
            if (stale) await stale.unsubscribe();
            subscription = await reg.pushManager.subscribe(options);
          } else {
            throw e;
          }
        }
      }
      await Life.api("POST", "/api/push/subscribe", subscription.toJSON());
      localStorage.removeItem("life.push.off");
      return subscription;
    },
    unsubscribe: async function () {
      var subscription = await Life.push.current();
      if (subscription) {
        var endpoint = subscription.endpoint;
        await subscription.unsubscribe();
        await Life.api("POST", "/api/push/unsubscribe", { endpoint: endpoint });
      }
      localStorage.setItem("life.push.off", "1");
    },
  };

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(function () {});
    /* Subscriptions can expire: when permission is already granted, quietly renew on each visit. */
    if (document.body.hasAttribute("data-app") && Life.push.supported()
        && Notification.permission === "granted" && !localStorage.getItem("life.push.off")) {
      Life.push.subscribe().catch(function () {});
    }
  }

  /* ---- item state buttons (briefing cards and the item page) ---- */
  var STATE_NOTES = {
    done: "처리했다고 표시했어요.",
    yearly: "올해 한 것으로 표시했어요. 내년 이맘때 다시 보여드려요.",
    using: "내 혜택으로 옮겼어요. 앱 서랍의 '내 혜택'에서 볼 수 있어요.",
    ended: "끝난 것으로 표시했어요.",
    ignored: "관심 없음으로 표시했어요. 이 항목은 브리핑에서 빠져요.",
    later: "7일 뒤에 다시 보여드려요.",
  };

  function showHandled(card, state, itemId, noteKey, noteText) {
    card.replaceChildren();
    var note = document.createElement("p");
    note.className = "card-why";
    note.textContent = noteText || STATE_NOTES[noteKey || state] || "처리했어요.";
    var undo = document.createElement("button");
    undo.type = "button";
    undo.className = "btn btn-quiet";
    undo.textContent = "되돌리기";
    undo.dataset.setState = "clear";
    card.dataset.itemId = itemId;
    var error = document.createElement("p");
    error.className = "error";
    error.setAttribute("role", "alert");
    error.dataset.error = "";
    error.hidden = true;
    card.append(note, undo, error);
  }

  document.addEventListener("click", function (event) {
    var button = event.target.closest("[data-set-state]");
    if (!button) return;
    var holder = button.closest("[data-item-id]");
    if (!holder) return;
    var itemId = holder.dataset.itemId;
    var choice = button.dataset.setState;
    var state = choice === "clear" ? null : choice;
    var body = { state: state };
    var noteKey = null;
    if (state === "later") body.snooze_days = 7;
    if (button.dataset.againDays) {
      body.again_days = parseInt(button.dataset.againDays, 10);
      noteKey = "yearly";
    }
    if (button.dataset.note) noteKey = button.dataset.note;
    /* The button's own words (확인했다고, 했다고 ...) when arrange.use_action gives them. */
    var noteText = button.dataset.doneNote || null;
    if (state === "using" && button.dataset.untilFrom) {
      var input = document.getElementById(button.dataset.untilFrom);
      body.until = input && input.value ? input.value : null;
    }
    var errorBox = Life.errorBox(button);
    Life.showError(errorBox, "");
    Life.busy(button, async function () {
      try {
        await Life.api("POST", "/api/items/" + encodeURIComponent(itemId) + "/state", body);
      } catch (e) {
        Life.showError(errorBox, e.message);
        return;
      }
      if (holder.hasAttribute("data-entry") && state !== null) {
        showHandled(holder, state, itemId, noteKey, noteText);
      } else {
        location.reload();
      }
    });
  });

  /* ---- "이런 종류는 참고로만" on the item page and settings ---- */
  document.addEventListener("click", function (event) {
    var button = event.target.closest("[data-kind-hide]");
    if (!button) return;
    var errorBox = Life.errorBox(button);
    Life.showError(errorBox, "");
    Life.busy(button, async function () {
      try {
        await Life.api("POST", "/api/kinds/" + encodeURIComponent(button.dataset.kindHide),
                       { hidden: button.dataset.hidden === "1" });
        location.reload();
      } catch (e) {
        Life.showError(errorBox, e.message);
      }
    });
  });
})();
