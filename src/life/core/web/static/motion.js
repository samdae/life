/* Which way the page moves (style.css "moving between pages"), and the page as the server sent it.
   Loaded in <head> without defer: pagereveal fires before the first paint, so the listener must be
   there before it. Each page says where it sits on <html>: data-nav "tab" (one of the tab bar's
   pages) or "deep", and data-tab-index.
   A page comes in one of two ways and moves the same in both: by a full load (the browser's own
   transition between documents: pagereveal below sets its type) or swapped in by the shell
   (app.js asks LifeMotion.type and starts the transition itself). */
(function () {
  "use strict";
  var KEY = "life-nav-from";

  /* where a document sits: {nav: "tab" | "deep", tab: index or -1} */
  function here(doc) {
    var d = (doc || document).documentElement;
    return { nav: d.getAttribute("data-nav") || "deep", tab: Number(d.getAttribute("data-tab-index") || -1) };
  }

  /* "tab-next" | "tab-prev" | "push" | "back" | null (the plain fade) */
  function type(from, now, traverse) {
    if (!from) return null;
    if (from.nav === "tab" && now.nav === "tab" && from.tab >= 0 && now.tab >= 0 && from.tab !== now.tab) {
      return now.tab > from.tab ? "tab-next" : "tab-prev";
    }
    if (from.nav === "tab" && now.nav === "deep") return "push";
    if (from.nav === "deep" && now.nav === "tab") return "back";
    return traverse ? "back" : null;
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
    var traverse = window.navigation && navigation.activation && navigation.activation.navigationType === "traverse";
    var kind = type(from, here(), traverse);
    if (kind) vt.types.add(kind);
  });

  var motion = (window.LifeMotion = { here: here, type: type, served: null });

  /* The page's <main> as the server sent it, kept before any script changes it (readyState turns
     "interactive" when parsing ends, before the deferred scripts run). The shell compares the
     server's next answer with this one and changes only what the server changed (app.js, patch). */
  document.addEventListener("readystatechange", function () {
    if (document.readyState !== "interactive" || motion.served) return;
    var main = document.getElementById("main");
    if (main) motion.served = main.cloneNode(true);
  });
})();
