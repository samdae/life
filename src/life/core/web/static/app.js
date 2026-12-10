/* Shared helpers and behaviour used on every page, and the shell: pages are swapped in without a
   full load, and a page follows the server's data without being loaded again.
   No inline script is allowed (CSP). docs/impl/12-core-web.md */
(function () {
  "use strict";

  var Life = (window.Life = {});
  var motion = window.LifeMotion || {
    here: function () { return { nav: "deep", tab: -1 }; },
    type: function () { return null; },
    served: null,
  };
  var slice = function (list) { return Array.prototype.slice.call(list); };
  function report(e) { if (window.console && console.error) console.error(e); }

  /* ---- pages: a page's script says what to do when its page is on screen ----
       Life.page("questions", {
         mount: function (root) { ... },     // the page is on screen; root is <main id="main">
         unmount: function () { ... },       // it leaves: stop timers, streams, listeners outside root
         update: function (root) { ... },    // optional: the server's changes were put into the page
         live: false,                        // optional: this page keeps itself current
       });
     A page script keeps nothing from one showing to the next: it finds its elements in mount.
     A page may have several parts: each script that names the page is mounted (설정 is drawn from
     the sections of many domains, each with its own script).
     update: when the data changes (Life.refresh, or a change seen by the live stream) the shell
     puts only the server's changes into the page: an element that did not change stays the same
     node, a changed part is new. A script that listens on root (delegation) writes an empty
     update; one that listens on the elements themselves binds the new ones there. A page with a
     part that has no update is drawn anew instead (unmount, a new <main>, mount). */
  var pages = {};
  function mainEl() { return document.getElementById("main"); }
  function pageName() {
    var main = mainEl();
    return main ? main.getAttribute("data-page") : null;
  }
  function partsOn() {
    return (pages[pageName()] || []).filter(function (part) { return part.on; });
  }
  function mountPage() {
    var main = mainEl();
    (pages[pageName()] || []).forEach(function (part) {
      if (part.on) return;
      part.on = true;
      try { if (part.def.mount) part.def.mount(main); } catch (e) { report(e); }
    });
  }
  function unmountPage() {
    Object.keys(pages).forEach(function (name) {
      pages[name].forEach(function (part) {
        if (!part.on) return;
        part.on = false;
        try { if (part.def.unmount) part.def.unmount(); } catch (e) { report(e); }
      });
    });
  }
  Life.page = function (name, def) {
    (pages[name] = pages[name] || []).push({ def: def || {}, on: false });
    if (document.readyState !== "loading") mountPage();
  };
  document.addEventListener("DOMContentLoaded", mountPage);

  /* ---- the shell ---- */
  var shell = {
    /* off on the pages outside the app (login, setup) and in a browser without the means */
    on: document.body.hasAttribute("data-app") && !!(window.fetch && window.DOMParser && window.history && history.pushState),
    seq: 0,                                        /* the newest navigation; an older answer is dropped */
    path: location.pathname + location.search,     /* the page on screen */
    served: motion.served,                         /* the server's <main> it was drawn from */
    bodyClass: document.body.className,            /* the server's, apart from what scripts add */
    ahead: {},                                     /* a page fetched ahead of its click */
    refresh: null,                                 /* the refresh that is running */
    again: false,
  };
  var AHEAD_MS = 5000;
  var NOT_PAGES = /^\/(static|api|files|login|logout|setup|healthz|sw\.js|manifest\.webmanifest|favicon\.ico)(\/|$)/;
  var FILES = /\.(css|js|map|json|txt|csv|xml|pdf|zip|xlsx?|docx?|png|jpe?g|gif|svg|webp|ico|woff2?|webmanifest)$/i;

  function fetchPage(href) {
    return fetch(href, { credentials: "same-origin", headers: { Accept: "text/html" } }).then(function (response) {
      if ((response.headers.get("content-type") || "").indexOf("text/html") !== 0) return null; /* a file */
      return response.text().then(function (text) { return { url: response.url, text: text }; });
    });
  }

  /* The scripts and style sheets a document names: path -> address with its version. */
  function assets(doc) {
    var out = {};
    slice(doc.querySelectorAll('script[src], link[rel="stylesheet"][href]')).forEach(function (el) {
      var address = el.getAttribute("src") || el.getAttribute("href");
      out[address.split("?")[0]] = address;
    });
    return out;
  }
  /* A newer build of a file that is already loaded cannot be swapped in: that page is loaded whole. */
  function sameBuild(doc) {
    var mine = assets(document);
    var theirs = assets(doc);
    return Object.keys(theirs).every(function (path) {
      if (/\.css$/.test(path)) return mine[path] === theirs[path]; /* every page names the same sheets */
      return !mine[path] || mine[path] === theirs[path];           /* a script not here yet is loaded */
    });
  }
  /* The answer as a page this shell can show: {doc, main, url}; null when it must be loaded whole
     (a file, the login, a page outside the app, a newer build). */
  function readPage(got) {
    if (!got) return null;
    var url = new URL(got.url, location.href);
    if (url.origin !== location.origin) return null;
    var doc = new DOMParser().parseFromString(got.text, "text/html");
    var main = doc.getElementById("main");
    if (!main || !doc.body.hasAttribute("data-app") || !sameBuild(doc)) return null;
    return { doc: doc, main: main, url: url };
  }
  /* The page's scripts that are not loaded yet, in their order. They register their page
     (Life.page) and are mounted once the page is on screen. */
  function loadScripts(doc) {
    var have = {};
    slice(document.querySelectorAll("script[src]")).forEach(function (el) { have[el.getAttribute("src")] = true; });
    var chain = Promise.resolve();
    slice(doc.querySelectorAll("script[src]")).forEach(function (el) {
      var src = el.getAttribute("src");
      if (have[src]) return;
      have[src] = true;
      chain = chain.then(function () {
        return new Promise(function (resolve, reject) {
          var script = document.createElement("script");
          script.src = src;
          script.async = false;
          script.onload = resolve;
          script.onerror = reject;
          document.body.appendChild(script);
        });
      });
    });
    return chain;
  }

  /* What stands around <main>: the theme and where the page sits (<html>), the title, the bars. */
  function syncFrame(doc) {
    var html = document.documentElement;
    var theirs = doc.documentElement;
    ["data-theme", "data-nav", "data-tab-index"].forEach(function (name) {
      if (!theirs.hasAttribute(name)) html.removeAttribute(name);
      else if (html.getAttribute(name) !== theirs.getAttribute(name)) html.setAttribute(name, theirs.getAttribute(name));
    });
    if (document.title !== doc.title) document.title = doc.title;
    ['meta[name="theme-color"]', 'meta[name="color-scheme"]'].forEach(function (selector) {
      var old = slice(document.head.querySelectorAll(selector));
      var now = slice(doc.head.querySelectorAll(selector));
      if (old.length === now.length && old.every(function (el, i) { return el.isEqualNode(now[i]); })) return;
      old.forEach(function (el) { el.remove(); });
      now.forEach(function (el) { document.head.appendChild(document.importNode(el, true)); });
    });
    if (doc.body.className !== shell.bodyClass) {
      shell.bodyClass = doc.body.className;
      document.body.className = doc.body.className;
    }
    var bar = document.querySelector("body > nav.tabbar");
    var next = doc.querySelector("body > nav.tabbar");
    if (bar && next) {
      if (!bar.isEqualNode(next)) bar.replaceWith(document.importNode(next, true));
    } else if (bar) {
      bar.remove();
    } else if (next) {
      mainEl().after(document.importNode(next, true));
    }
  }

  /* A screen reader hears which page came, as it would after a full load. */
  var announcer = null;
  function announce(text) {
    if (!announcer) {
      announcer = document.createElement("div");
      announcer.className = "sr-only";
      announcer.setAttribute("role", "status");
      announcer.setAttribute("aria-live", "polite");
      document.body.appendChild(announcer);
    }
    announcer.textContent = text;
  }

  /* Another page on screen: the old one's scripts stop, <main> is the new one, its scripts start. */
  function show(page) {
    unmountPage();
    mainEl().replaceWith(document.importNode(page.main, true));
    syncFrame(page.doc);
    shell.served = page.main;
    shell.path = location.pathname + location.search;
    mountPage();
    announce(document.title);
  }

  function reducedMotion() {
    return !!(window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches);
  }
  /* Run update as a view transition of the given kind (motion.js, style.css "moving between pages"). */
  function transition(update, kind) {
    var ran = false;
    function once() {
      if (ran) return;
      ran = true;
      update();
    }
    if (!document.startViewTransition || reducedMotion()) { once(); return; }
    var moving = null;
    try {
      moving = kind ? document.startViewTransition({ update: once, types: [kind] }) : document.startViewTransition(once);
    } catch (e) {
      /* a browser that knows transitions but not their types */
      try { moving = document.startViewTransition(once); } catch (e2) { once(); }
    }
    /* a transition the browser skips (the page is not in front, another one began) is no error:
       the update ran all the same */
    ["ready", "finished", "updateCallbackDone"].forEach(function (name) {
      if (moving && moving[name] && moving[name].catch) moving[name].catch(function () {});
    });
    setTimeout(once, 500); /* the call was taken and the update never ran */
  }

  var goBar = null;
  function going(on) {
    if (on && !goBar) {
      goBar = document.createElement("div");
      goBar.className = "go-bar";
      goBar.setAttribute("aria-hidden", "true");
      document.body.appendChild(goBar);
      void goBar.offsetWidth;
    }
    if (goBar) goBar.classList.toggle("is-on", !!on);
  }

  function keepScroll() {
    try {
      history.replaceState(Object.assign({}, history.state, { scroll: Math.round(window.scrollY) }), "");
    } catch (e) { /* not allowed here: the page then opens at its top */ }
  }
  function closeLayers() {
    /* an open sheet or dialog (life-ui.js) goes first, with the history step it added */
    return window.LifeUI && window.LifeUI.closeLayers ? window.LifeUI.closeLayers() : Promise.resolve();
  }

  function ahead(href) {
    var hit = shell.ahead[href];
    if (hit && Date.now() - hit.at < AHEAD_MS) return;
    shell.ahead = {}; /* one page ahead at a time */
    shell.ahead[href] = { at: Date.now(), promise: fetchPage(href).catch(function () { return null; }) };
  }
  function pageFor(href) {
    var hit = shell.ahead[href];
    shell.ahead = {};
    if (!hit || Date.now() - hit.at >= AHEAD_MS) return fetchPage(href);
    return hit.promise.then(function (got) { return got || fetchPage(href); });
  }

  /* how: {replace} for Life.go(url, {replace: true}); {pop, scroll} when the member went back or forward. */
  function navigate(url, how) {
    var seq = ++shell.seq;
    var from = motion.here();
    var slow = setTimeout(function () { going(true); }, 200);
    function settle() {
      clearTimeout(slow);
      going(false);
    }
    function whole() {
      settle();
      if (how.pop) location.reload();
      else location.assign(url.href);
      return false;
    }
    if (!how.pop) keepScroll();
    return Promise.all([pageFor(url.href), how.pop ? null : closeLayers()]).then(function (both) {
      if (seq !== shell.seq) return false;
      var page = readPage(both[0]);
      if (!page) return whole();
      return loadScripts(page.doc).then(function () {
        if (seq !== shell.seq) return false;
        settle();
        transition(function () {
          try {
            var address = page.url.pathname + page.url.search + url.hash; /* where the server ended (a redirect counts) */
            if (how.pop) {
              if (page.url.pathname + page.url.search !== location.pathname + location.search) history.replaceState(history.state, "", address);
            } else if (how.replace) {
              history.replaceState({ life: 1 }, "", address);
            } else {
              history.pushState({ life: 1 }, "", address);
            }
            show(page);
            live.quiet = 0;
            var target = url.hash ? document.getElementById(decodeURIComponent(url.hash.slice(1))) : null;
            if (how.pop && how.scroll != null) window.scrollTo(0, how.scroll);
            else if (target) target.scrollIntoView();
            else window.scrollTo(0, 0);
          } catch (e) {
            report(e);
            location.assign(url.href);
          }
        }, motion.type(from, motion.here(page.doc), !!how.pop));
        return true;
      });
    }).catch(function (e) {
      report(e);
      return seq === shell.seq ? whole() : false;
    });
  }

  function swappable(url) {
    return shell.on && /^https?:$/.test(url.protocol) && url.origin === location.origin
      && !NOT_PAGES.test(url.pathname) && !FILES.test(url.pathname);
  }
  /* The page a click or touch on a link asks for, when the shell takes it: a URL, or null (another
     site, a file, a new tab, a jump inside this page, a link marked data-full-load). */
  function linkOf(event) {
    if (!shell.on || event.defaultPrevented || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return null;
    if (event.button !== undefined && event.button !== 0) return null;
    var a = event.target && event.target.closest ? event.target.closest("a[href]") : null;
    if (!a || a.target || a.hasAttribute("download") || a.hasAttribute("data-full-load")) return null;
    var url;
    try { url = new URL(a.href, location.href); } catch (e) { return null; }
    if (!swappable(url)) return null;
    if (url.hash && url.pathname + url.search === location.pathname + location.search) return null;
    return url;
  }

  /* Go to another page of life. Use this, not location.assign(): the page is swapped in. */
  Life.go = function (address, options) {
    var url = new URL(address, location.href);
    if (!swappable(url)) {
      location.assign(url.href);
      return Promise.resolve(false);
    }
    return navigate(url, { replace: !!(options && options.replace) });
  };

  if (shell.on) {
    document.addEventListener("click", function (event) {
      var url = linkOf(event);
      if (!url) return;
      event.preventDefault();
      if (url.pathname + url.search === location.pathname + location.search) {
        /* the page that is on screen (its tab, say): back to its top with what the server has now */
        window.scrollTo({ top: 0, behavior: reducedMotion() ? "auto" : "smooth" });
        Life.refresh();
        return;
      }
      navigate(url, {});
    });
    /* a form that only asks for a page (method="get" with an action: a search) is a link with
       its fields in the address */
    document.addEventListener("submit", function (event) {
      var form = event.target;
      if (event.defaultPrevented || !form || form.tagName !== "FORM" || form.target || form.hasAttribute("data-full-load")) return;
      if ((form.getAttribute("method") || "").toLowerCase() !== "get" || !form.hasAttribute("action")) return;
      var url;
      try { url = new URL(form.getAttribute("action"), location.href); } catch (e) { return; }
      if (!swappable(url)) return;
      event.preventDefault();
      var query = new URLSearchParams(new FormData(form));
      if (event.submitter && event.submitter.name) query.append(event.submitter.name, event.submitter.value);
      url.search = query.toString();
      if (url.pathname + url.search === location.pathname + location.search) Life.refresh();
      else navigate(url, {});
    });
    /* a press on a link fetches its page a moment before the click asks for it */
    document.addEventListener("pointerdown", function (event) {
      var url = linkOf(event);
      if (url && url.pathname + url.search !== location.pathname + location.search) ahead(url.href);
    }, { passive: true });

    var scrollTimer = null;
    window.addEventListener("scroll", function () {
      clearTimeout(scrollTimer);
      scrollTimer = setTimeout(function () {
        if (location.pathname + location.search === shell.path) keepScroll();
      }, 200);
    }, { passive: true });
    window.addEventListener("popstate", function (event) {
      if (location.pathname + location.search === shell.path) return; /* a jump inside the page, or a sheet's own step (life-ui.js) */
      clearTimeout(scrollTimer);
      navigate(new URL(location.href), { pop: true, scroll: event.state && event.state.scroll ? event.state.scroll : 0 });
    });
    /* scroll positions are ours: a page comes back where it was left (also after a full load) */
    try {
      history.scrollRestoration = "manual";
      var entry = window.performance && performance.getEntriesByType ? performance.getEntriesByType("navigation")[0] : null;
      if (entry && entry.type !== "navigate" && history.state && history.state.scroll) window.scrollTo(0, history.state.scroll);
    } catch (e) { /* the browser keeps its own */ }
  }

  /* ---- the server's changes, put into the page in place ----
     `was` is the server's tree the page was drawn from, `now` the server's tree of this moment,
     `live` the page's own elements, which its scripts and the member may have changed since (an
     open panel, typed text, a picker the kit drew). Where the server's two trees say the same,
     live is left alone; where they differ, only that is changed. Children are followed by id or
     one of KEYS (give the rows of a list data-key), the rest by what they are and their order. */
  var KEYS = ["data-key", "data-coming", "data-app-key", "data-item-id", "data-question", "data-turn", "data-id"];
  function keyOf(node) {
    if (node.nodeType !== 1) return null;
    if (node.id) return "#" + node.id;
    for (var i = 0; i < KEYS.length; i++) {
      var value = node.getAttribute(KEYS[i]);
      if (value) return KEYS[i] + "=" + value;
    }
    return null;
  }
  function sameKind(a, b) {
    return a.nodeType === b.nodeType && (a.nodeType !== 1 || a.tagName === b.tagName);
  }
  /* What the member sees of a form control is its property, which stops following the attribute
     once the control was touched. */
  function setProperty(el, name, on) {
    if ((name === "checked" || name === "selected") && name in el) el[name] = on;
    else if (name === "value" && /^(INPUT|OPTION)$/.test(el.tagName) && el !== document.activeElement) el.value = on ? el.getAttribute("value") : "";
  }
  function patch(live, was, now) {
    if (was.isEqualNode(now)) return;
    if (live.nodeType !== 1) {
      live.nodeValue = now.nodeValue;
      return;
    }
    var i;
    var attr;
    for (i = 0; i < now.attributes.length; i++) {
      attr = now.attributes[i];
      if (was.getAttribute(attr.name) === attr.value) continue;
      live.setAttribute(attr.name, attr.value);
      setProperty(live, attr.name, true);
    }
    for (i = was.attributes.length - 1; i >= 0; i--) {
      attr = was.attributes[i];
      if (now.hasAttribute(attr.name)) continue;
      live.removeAttribute(attr.name);
      setProperty(live, attr.name, false);
    }
    patchChildren(live, was, now);
  }
  function patchChildren(live, was, now) {
    var liveKids = slice(live.childNodes);
    var wasKids = slice(was.childNodes);
    var nowKids = slice(now.childNodes);
    var i;
    var j;
    if (liveKids.length !== wasKids.length
        || !liveKids.every(function (node, k) { return sameKind(node, wasKids[k]) && keyOf(node) === keyOf(wasKids[k]); })) {
      /* the page changed this part itself (added, removed or moved something): take the server's as it is */
      live.replaceChildren.apply(live, nowKids.map(function (node) { return document.importNode(node, true); }));
      return;
    }
    var match = [];   /* for each of now's children: the one of was it continues, or -1 */
    var used = [];
    var byKey = {};
    var key;
    for (i = 0; i < wasKids.length; i++) {
      key = keyOf(wasKids[i]);
      if (key) byKey[key] = i;
      used.push(false);
    }
    for (j = 0; j < nowKids.length; j++) {
      key = keyOf(nowKids[j]);
      i = key && byKey[key] !== undefined ? byKey[key] : -1;
      if (i >= 0 && !used[i] && sameKind(wasKids[i], nowKids[j])) {
        match.push(i);
        used[i] = true;
      } else {
        match.push(-1);
      }
    }
    var from = 0;
    for (j = 0; j < nowKids.length; j++) {
      if (match[j] >= 0 || keyOf(nowKids[j])) continue;
      var found = -1;
      for (i = from; i < wasKids.length && i < from + 16; i++) { /* the same as before, a little further on */
        if (!used[i] && !keyOf(wasKids[i]) && wasKids[i].isEqualNode(nowKids[j])) { found = i; break; }
      }
      for (i = from; found < 0 && i < wasKids.length; i++) {      /* or the next one, changed where it stands */
        if (used[i] || keyOf(wasKids[i])) continue;
        if (sameKind(wasKids[i], nowKids[j])) found = i;
        break;
      }
      if (found >= 0) {
        match[j] = found;
        used[found] = true;
        from = found + 1;
      }
    }
    for (i = 0; i < wasKids.length; i++) {
      if (!used[i]) live.removeChild(liveKids[i]);
    }
    var at = live.firstChild; /* where the next of now's children belongs */
    for (j = 0; j < nowKids.length; j++) {
      var node;
      if (match[j] >= 0) {
        node = liveKids[match[j]];
        patch(node, wasKids[match[j]], nowKids[j]);
      } else {
        node = document.importNode(nowKids[j], true);
      }
      if (node === at) at = at.nextSibling;
      else live.insertBefore(node, at);
    }
  }
  Life.patch = patch;

  /* The page again with what the server says now: in place when every part of the page can take
     it (update), drawn anew otherwise. True when something changed. */
  function redraw(page) {
    var main = mainEl();
    syncFrame(page.doc);
    if (shell.served && shell.served.isEqualNode(page.main)) {
      shell.served = page.main;
      return false;
    }
    var parts = partsOn();
    if (shell.served && parts.every(function (part) { return typeof part.def.update === "function"; })) {
      patch(main, shell.served, page.main);
      shell.served = page.main;
      parts.forEach(function (part) {
        try { part.def.update(main); } catch (e) { report(e); }
      });
      return true;
    }
    var top = window.scrollY;
    unmountPage();
    main.replaceWith(document.importNode(page.main, true));
    shell.served = page.main;
    mountPage();
    window.scrollTo(0, top);
    return true;
  }

  /* Show the page again with what the server has now (after saving something). Use this, not
     location.reload(): only what changed is drawn, and scroll and focus stay. Resolves to true
     when something changed. */
  Life.refresh = function () {
    if (!shell.on) {
      location.reload();
      return Promise.resolve(true);
    }
    live.quiet = 0; /* the member did something: what follows is theirs, not noise */
    return refreshNow();
  };
  function refreshNow() {
    if (shell.refresh) {
      shell.again = true; /* one more when this one is done: something changed meanwhile */
      return shell.refresh;
    }
    var seq = shell.seq;
    var name = pageName();
    shell.refresh = fetchPage(location.pathname + location.search).then(function (got) {
      if (seq !== shell.seq) return false; /* the member went elsewhere */
      var page = readPage(got);
      if (!page || page.main.getAttribute("data-page") !== name || page.url.pathname !== location.pathname) {
        location.reload(); /* logged out, a newer build, another page at this address */
        return false;
      }
      return loadScripts(page.doc).then(function () {
        return seq === shell.seq ? redraw(page) : false;
      });
    }).catch(function (e) {
      report(e);
      return false; /* the server is away for a moment: the page stays as it is */
    }).then(function (changed) {
      shell.refresh = null;
      if (shell.again) {
        shell.again = false;
        return refreshNow().then(function (more) { return changed || more; });
      }
      return changed;
    });
    return shell.refresh;
  }

  /* ---- live: the page follows the data ----
     The server tells an open page that the member's data changed (GET /api/events, life.core.web.live:
     it watches the databases, so a change by the chat's worker or the nightly run counts too) and
     the page is refreshed, unless the member is in the middle of something or the page keeps
     itself current (live: false). Away from the screen nothing is held open; coming back, the
     page is brought up to date once. */
  var live = { source: null, timer: null, quiet: 0, last: 0, away: 0, heard: false };
  function settled() {
    if (document.documentElement.classList.contains("lu-locked")) return false; /* a sheet or dialog is open */
    var el = document.activeElement;
    var main = mainEl();
    if (el && main && main.contains(el)) {
      if (el.isContentEditable || el.tagName === "TEXTAREA" || el.tagName === "SELECT") return false;
      if (el.tagName === "INPUT" && !/^(checkbox|radio|button|submit|range)$/.test(el.type)) return false;
    }
    return !document.querySelector("#main .is-busy, #main .is-editing"); /* saving, or moving things about */
  }
  function followsData() {
    return partsOn().every(function (part) { return part.def.live !== false; });
  }
  function changed(soon) {
    if (live.timer) return;
    var wait = soon ? 0 : Math.max(300, live.last + live.quiet - Date.now());
    live.timer = setTimeout(function attempt() {
      live.timer = null;
      if (document.hidden || !followsData()) return; /* coming back, or the next page, brings it */
      if (!settled()) {
        live.timer = setTimeout(attempt, 1500);
        return;
      }
      live.last = Date.now();
      refreshNow().then(function (different) {
        /* a change that changed nothing here (another page's data): ask less often for a while */
        live.quiet = different ? 0 : Math.min(Math.max(live.quiet * 2, 2000), 60000);
      });
    }, wait);
  }
  function listen() {
    if (live.source || document.hidden) return;
    live.source = new EventSource("/api/events");
    live.source.addEventListener("hello", function () {
      if (live.heard) changed(true); /* the stream came back (the server restarted): what was missed */
      live.heard = true;
    });
    live.source.addEventListener("change", function () { changed(false); });
  }
  if (shell.on && window.EventSource) {
    listen();
    document.addEventListener("visibilitychange", function () {
      if (document.hidden) {
        live.away = Date.now();
        if (live.source) live.source.close();
        live.source = null;
        live.heard = false;
        return;
      }
      listen();
      if (Date.now() - live.away > 3000) {
        live.quiet = 0;
        changed(true);
      }
    });
    window.addEventListener("pageshow", function (event) {
      if (event.persisted) changed(true); /* shown again from the browser's own keep */
    });
  }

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
    var again = false;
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
        again = true;
      }
    }).then(function () {
      if (again) Life.refresh(); /* once the button is itself again: the page then says what the server says */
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
        return true;
      } catch (e) {
        Life.showError(errorBox, e.message);
        return false;
      }
    }).then(function (saved) {
      if (saved) Life.refresh();
    });
  });
})();
