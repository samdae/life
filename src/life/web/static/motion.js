/* Which way the page moves (style.css "moving between pages"). Loaded in <head> without defer:
   pagereveal fires before the first paint, so the listener must be there before it. Each page says
   where it sits on <html>: data-nav "tab" (one of the tab bar's pages) or "deep", and data-tab-index. */
(function () {
  "use strict";
  var KEY = "life-nav-from";
  function here() {
    var d = document.documentElement;
    return { nav: d.getAttribute("data-nav") || "deep", tab: Number(d.getAttribute("data-tab-index") || -1) };
  }
  function remember() {
    try { sessionStorage.setItem(KEY, JSON.stringify(here())); } catch (e) { /* private mode */ }
  }
  window.addEventListener("pageswap", remember);
  window.addEventListener("pagehide", remember);
  window.addEventListener("pagereveal", function (event) {
    var vt = event.viewTransition;
    if (!vt || !vt.types) return;
    var from = null;
    try { from = JSON.parse(sessionStorage.getItem(KEY) || "null"); } catch (e) { from = null; }
    if (!from) return;
    var now = here();
    var traverse = window.navigation && navigation.activation && navigation.activation.navigationType === "traverse";
    var type = null;
    if (from.nav === "tab" && now.nav === "tab" && from.tab >= 0 && now.tab >= 0 && from.tab !== now.tab) {
      type = now.tab > from.tab ? "tab-next" : "tab-prev";
    } else if (from.nav === "tab" && now.nav === "deep") {
      type = "push";
    } else if (from.nav === "deep" && now.nav === "tab") {
      type = "back";
    } else if (traverse) {
      type = "back";
    }
    if (type) vt.types.add(type);
  });
})();
