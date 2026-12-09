/* The home's app grid (home.html [data-app-grid]): press and hold an app and the apps wiggle; drag
   one and the others slide out of its way; 완료, a tap outside or Esc stops. The order is saved per
   member (/api/prefs/app-order). Keyboard: in that mode the arrow keys move the focused app. */
(function () {
  "use strict";
  var grid = document.querySelector("[data-app-grid]");
  if (!grid) return;
  var bar = document.querySelector("[data-grid-done]");
  var HOLD_MS = 450;
  var editing = false;
  var press = null;
  var drag = null;
  var saved = keys().join(",");

  function icons() { return Array.prototype.slice.call(grid.querySelectorAll("[data-app-key]")); }
  function keys() { return icons().map(function (a) { return a.getAttribute("data-app-key"); }); }

  async function save() {
    var now = keys();
    if (now.join(",") === saved) return;
    try {
      await Life.api("POST", "/api/prefs/app-order", { order: now });
      saved = now.join(",");
    } catch (e) {
      Life.toast("앱 순서를 저장하지 못했어요.");
    }
  }

  function enter() {
    if (editing) return;
    editing = true;
    grid.classList.add("is-editing");
    icons().forEach(function (a) { a.style.animationDelay = (-Math.random() * 0.26).toFixed(2) + "s"; });
    if (bar) bar.hidden = false;
    if (navigator.vibrate) navigator.vibrate(12);
  }

  function leave() {
    if (!editing) return;
    editing = false;
    grid.classList.remove("is-editing");
    icons().forEach(function (a) { a.style.animationDelay = ""; });
    if (bar) bar.hidden = true;
    save();
  }

  /* Moves the dragged app in the DOM; the others slide from where they were (FLIP on `translate`,
     which leaves the wiggle on `transform` alone). */
  function move(icon, mutate) {
    var others = icons().filter(function (a) { return a !== icon; });
    var before = others.map(function (a) { return a.getBoundingClientRect(); });
    mutate();
    others.forEach(function (a, i) {
      a.style.transition = "none";
      a.style.translate = "0px 0px";
      var after = a.getBoundingClientRect();
      var dx = before[i].left - after.left;
      var dy = before[i].top - after.top;
      if (!dx && !dy) return;
      a.style.translate = dx + "px " + dy + "px";
      void a.offsetWidth;
      a.style.transition = "translate 0.28s cubic-bezier(0.2, 0.8, 0.2, 1)";
      a.style.translate = "0px 0px";
    });
  }

  function follow(x, y) {
    var icon = drag.icon;
    var box = grid.getBoundingClientRect();
    icon.style.translate = (x - drag.grabX - box.left - icon.offsetLeft) + "px " + (y - drag.grabY - box.top - icon.offsetTop) + "px";
  }

  function over(x, y) {
    var box = grid.getBoundingClientRect();
    var list = icons();
    for (var i = 0; i < list.length; i++) {
      var a = list[i];
      if (a === drag.icon) continue;
      var left = box.left + a.offsetLeft;
      var top = box.top + a.offsetTop;
      if (x >= left && x <= left + a.offsetWidth && y >= top && y <= top + a.offsetHeight) return a;
    }
    return null;
  }

  function startDrag(x, y) {
    var icon = press.icon;
    var box = grid.getBoundingClientRect();
    drag = { icon: icon, grabX: press.x - (box.left + icon.offsetLeft), grabY: press.y - (box.top + icon.offsetTop) };
    icon.classList.remove("is-dropping");
    icon.style.transition = "none";
    icon.classList.add("is-dragging");
    follow(x, y);
  }

  function endDrag() {
    if (!drag) return;
    var icon = drag.icon;
    drag = null;
    icon.classList.add("is-dropping");
    icon.style.transition = "";
    icon.style.translate = "0px 0px";
    icon.classList.remove("is-dragging");
    setTimeout(function () { icon.classList.remove("is-dropping"); icon.style.translate = ""; }, 260);
    save();
  }

  grid.addEventListener("pointerdown", function (e) {
    var icon = e.target.closest("[data-app-key]");
    if (!icon || (e.pointerType === "mouse" && e.button !== 0)) return;
    press = { icon: icon, x: e.clientX, y: e.clientY, timer: null };
    if (!editing) {
      press.timer = setTimeout(function () {
        if (press) { press.held = true; enter(); }
      }, HOLD_MS);
    }
  });

  window.addEventListener("pointermove", function (e) {
    if (!press) return;
    var moved = Math.hypot(e.clientX - press.x, e.clientY - press.y);
    if (!editing) {
      if (moved > 8) { clearTimeout(press.timer); press = null; } /* a scroll, not a hold */
      return;
    }
    if (!drag && moved > 4) startDrag(e.clientX, e.clientY);
    if (!drag) return;
    e.preventDefault();
    follow(e.clientX, e.clientY);
    var target = over(e.clientX, e.clientY);
    if (target) {
      var list = icons();
      var before = list.indexOf(drag.icon) > list.indexOf(target);
      move(drag.icon, function () { if (before) target.before(drag.icon); else target.after(drag.icon); });
      follow(e.clientX, e.clientY);
    }
  }, { passive: false });

  /* once the apps wiggle, a finger drag moves the app instead of scrolling the page */
  document.addEventListener("touchmove", function (e) {
    if (editing && press) e.preventDefault();
  }, { passive: false });

  function release() {
    if (!press) return;
    clearTimeout(press.timer);
    press = null;
    endDrag();
  }
  window.addEventListener("pointerup", release);
  window.addEventListener("pointercancel", release);

  /* while wiggling, a tap does not open the app; a tap elsewhere stops */
  grid.addEventListener("click", function (e) {
    if (!editing) return;
    e.preventDefault();
    if (!e.target.closest("[data-app-key]")) leave();
  }, true);
  grid.addEventListener("contextmenu", function (e) {
    if (e.target.closest("[data-app-key]")) e.preventDefault();
  });
  document.addEventListener("click", function (e) {
    if (editing && !grid.contains(e.target) && !(bar && bar.contains(e.target))) leave();
  });
  if (bar) bar.querySelector("[data-grid-finish]").addEventListener("click", leave);

  document.addEventListener("keydown", function (e) {
    if (!editing) return;
    if (e.key === "Escape") { leave(); return; }
    var icon = document.activeElement && document.activeElement.closest && document.activeElement.closest("[data-app-key]");
    if (!icon || (e.key !== "ArrowLeft" && e.key !== "ArrowRight")) return;
    e.preventDefault();
    var list = icons();
    var i = list.indexOf(icon) + (e.key === "ArrowRight" ? 1 : -1);
    if (i < 0 || i >= list.length) return;
    move(icon, function () { if (e.key === "ArrowRight") list[i].after(icon); else list[i].before(icon); });
    icon.focus();
    save();
  });
})();
