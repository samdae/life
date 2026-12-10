/* The page around an app frame: answers the frame's window.life calls (life/tools/appkit/frame_bridge.js).
   On an app page the answers come from life's database through the API; in a chat preview they
   come from memory (seeded with the proposed starter records, values checked by the server) so
   nothing is stored. Only messages from an attached frame's own window are answered.

   A page part with frames calls, from its own mount, update and unmount (Life.page):
   LifeFrame.mount(root)    mount and update: attach every app frame ([data-app-frame]) and chat preview
                            ([data-preview-frame]) under root that is not attached yet, and listen for
                            their messages. A frame that is still the same element is left as it is, with
                            what it shows and what it is answered from; only an app frame whose
                            data-version changed (another screen or spec behind the same address) is
                            loaded again.
   LifeFrame.unmount()      unmount: stop listening.
   LifeFrame.attach(frame, backend, onError)    answer one frame from a backend (replaces an earlier one)
   LifeFrame.serverBackend(appId), LifeFrame.memoryBackend(turnId, seed, collections)

   Nothing here looks for frames when the script loads. What a frame is answered from is kept with the
   frame element and goes when the frame does. The bridge has no message that tells a frame its records
   changed elsewhere: a screen reads them again the next time it calls life.list. */
(function () {
  "use strict";

  var Life = window.Life;
  var OPS = ["list", "add", "update", "remove", "get", "set", "call", "jobs", "run_job"];
  var bridges = new WeakMap(); /* frame element -> {backend, onError, version} */
  var listening = false;

  function listen() {
    if (!listening) window.addEventListener("message", onMessage);
    listening = true;
  }

  function attach(frame, backend, onError) {
    bridges.set(frame, { backend: backend, onError: onError, version: frame.dataset.version || "" });
    listen();
  }

  function unmount() {
    window.removeEventListener("message", onMessage);
    listening = false;
  }

  function frameOf(source) {
    var frames = document.querySelectorAll("iframe");
    for (var i = 0; i < frames.length; i++) {
      if (frames[i].contentWindow === source && bridges.has(frames[i])) return frames[i];
    }
    return null;
  }

  async function onMessage(event) {
    var m = event.data;
    if (!m || m.life !== 1 || !event.source) return;
    var frame = frameOf(event.source);
    if (!frame) return;
    var bridge = bridges.get(frame);
    var args = m.args || {};
    if (m.op === "hello") { /* the frame holds its calls until this answer (frame_bridge.js) */
      frame.contentWindow.postMessage({ life: 1, op: "hello" }, "*");
      return;
    }
    if (m.op === "error") {
      if (bridge.onError) bridge.onError(String(args.message || ""));
      return;
    }
    if (m.op === "toast") {
      Life.toast(String(args.text || "").slice(0, 200));
      return;
    }
    var reply = { life: 1, id: m.id };
    try {
      if (OPS.indexOf(m.op) < 0) throw new Error("알 수 없는 요청이에요.");
      reply.data = await bridge.backend[m.op](args);
      reply.ok = true;
    } catch (err) {
      reply.ok = false;
      reply.error = (err && err.message) || "요청을 처리하지 못했어요.";
      Life.toast(reply.error);
    }
    if (frame.contentWindow) frame.contentWindow.postMessage(reply, "*"); /* the frame may have left meanwhile */
  }

  function serverBackend(appId) {
    var base = "/api/apps/" + encodeURIComponent(appId);
    function coll(args) { return encodeURIComponent(String(args.collection || "")); }
    return {
      list: async function (args) {
        return (await Life.api("GET", base + "/records?collection=" + coll(args))).records;
      },
      add: async function (args) {
        return (await Life.api("POST", base + "/records", { collection: args.collection, values: args.values })).record;
      },
      update: async function (args) {
        return (await Life.api("POST", base + "/records/" + encodeURIComponent(args.id),
                               { values: args.values, merge: true })).record;
      },
      remove: async function (args) {
        await Life.api("POST", base + "/records/" + encodeURIComponent(args.id) + "/delete");
        return true;
      },
      get: async function (args) {
        return (await Life.api("GET", base + "/single/" + coll(args))).values;
      },
      set: async function (args) {
        return (await Life.api("POST", base + "/single/" + coll(args), { values: args.values })).record.values;
      },
      call: async function (args) {
        return (await Life.api("POST", base + "/call/" + encodeURIComponent(String(args.name || "")),
                               { args: args.args || {} })).result;
      },
      jobs: async function () {
        return (await Life.api("GET", base + "/jobs")).jobs;
      },
      run_job: async function (args) {
        var r = await Life.api("POST", base + "/jobs/" + encodeURIComponent(String(args.key || "")) + "/run");
        if (!r.ok) throw new Error(r.error || "실행하지 못했어요.");
        return r.result;
      },
    };
  }

  function clone(value) { return JSON.parse(JSON.stringify(value)); }

  function memoryBackend(turnId, seed, collections) {
    var rows = [];
    function known(collection) {
      if (collections.indexOf(collection) < 0) throw new Error("이 앱에는 '" + collection + "' 기록 묶음이 없어요.");
    }
    var nextId = 1;
    var now = new Date().toISOString();
    (seed || []).forEach(function (s) {
      rows.push({ id: nextId++, collection: s.collection, values: s.values, created_at: now, updated_at: now });
    });
    async function check(collection, values) {
      var r = await Life.api("POST", "/api/chat/" + encodeURIComponent(turnId) + "/check",
                             { collection: collection, values: values || {} });
      return r.values;
    }
    function find(id) {
      for (var i = 0; i < rows.length; i++) if (rows[i].id === Number(id)) return rows[i];
      throw new Error("그 기록을 찾을 수 없어요.");
    }
    function single(collection) {
      for (var i = rows.length - 1; i >= 0; i--) if (rows[i].collection === collection) return rows[i];
      return null;
    }
    function merged(old, changes) {
      var out = clone(old || {});
      Object.keys(changes || {}).forEach(function (k) {
        if (changes[k] === null) delete out[k]; else out[k] = changes[k];
      });
      return out;
    }
    return {
      list: async function (args) {
        known(args.collection);
        return clone(rows.filter(function (r) { return r.collection === args.collection; }).reverse());
      },
      add: async function (args) {
        var values = await check(args.collection, args.values);
        var stamp = new Date().toISOString();
        var row = { id: nextId++, collection: args.collection, values: values, created_at: stamp, updated_at: stamp };
        rows.push(row);
        return clone(row);
      },
      update: async function (args) {
        var row = find(args.id);
        row.values = await check(row.collection, merged(row.values, args.values));
        row.updated_at = new Date().toISOString();
        return clone(row);
      },
      remove: async function (args) {
        var row = find(args.id);
        rows.splice(rows.indexOf(row), 1);
        return true;
      },
      get: async function (args) {
        known(args.collection);
        var row = single(args.collection);
        return row ? clone(row.values) : {};
      },
      set: async function (args) {
        var row = single(args.collection);
        var values = await check(args.collection, merged(row ? row.values : {}, args.values));
        if (row) {
          row.values = values;
        } else {
          rows.push({ id: nextId++, collection: args.collection, values: values, created_at: now, updated_at: now });
        }
        return clone(values);
      },
      /* the app's server code in a preview: a test run (records in memory on the server, no pushes) */
      call: async function (args) {
        var r = await Life.api("POST", "/api/chat/" + encodeURIComponent(turnId) + "/call/" +
                               encodeURIComponent(String(args.name || "")), { args: args.args || {} });
        Life.toast("미리보기라 시험으로 돌렸어요.");
        return r.result;
      },
      jobs: async function () { return []; },
      run_job: async function (args) {
        var r = await Life.api("POST", "/api/chat/" + encodeURIComponent(turnId) + "/call/" +
                               encodeURIComponent(String(args.key || "")), { args: {} });
        Life.toast("미리보기라 시험으로 돌렸어요.");
        return r.result;
      },
    };
  }

  /* ---- an app page: the frame is answered from the server; an error of the screen shows in the banner ---- */
  /* The banner says what went wrong in the screen now shown. Its 채팅으로 고치기 link takes the first error
     of that screen with it; the address it had before is kept in data-base. */
  function showFrameError(root, message) {
    var banner = root.querySelector("[data-frame-error]");
    if (!banner) return;
    banner.querySelector("[data-frame-error-text]").textContent = message || "알 수 없는 오류";
    var fix = banner.querySelector("[data-fix-link]");
    if (fix && !fix.dataset.base) {
      fix.dataset.base = fix.getAttribute("href");
      fix.href = fix.dataset.base + encodeURIComponent("화면 오류 \"" + (message || "").slice(0, 120) + "\" 고쳐줘");
    }
    banner.hidden = false;
  }

  /* Another screen comes: what the banner said was about the one before. */
  function clearFrameError(root) {
    var banner = root.querySelector("[data-frame-error]");
    if (!banner) return;
    banner.hidden = true;
    var fix = banner.querySelector("[data-fix-link]");
    if (fix && fix.dataset.base) {
      fix.href = fix.dataset.base;
      delete fix.dataset.base;
    }
  }

  function mountAppFrame(root, frame) {
    var bridge = bridges.get(frame);
    var version = frame.dataset.version || "";
    if (bridge && bridge.version === version) return; /* the same frame with the same screen: left as it is */
    clearFrameError(root);
    if (bridge) { /* the same element, another screen behind its address: load it again */
      bridge.version = version;
      frame.src = frame.getAttribute("src");
      return;
    }
    attach(frame, serverBackend(frame.dataset.appId), function (message) { showFrameError(root, message); });
  }

  /* ---- a chat preview of a proposed app: answered from memory, starting from its seed ---- */
  function mountPreview(root, frame) {
    var seed = [];
    var holder = frame.dataset.seedId ? root.querySelector("#" + CSS.escape(frame.dataset.seedId)) : null;
    try { seed = JSON.parse(holder ? holder.textContent : "[]"); } catch (e) { seed = []; }
    var collections = (frame.dataset.collections || "").split(",").filter(Boolean);
    attach(frame, memoryBackend(frame.dataset.turnId, seed, collections), function (message) {
      var box = frame.parentElement ? frame.parentElement.querySelector("[data-preview-error]") : null;
      Life.showError(box, "미리보기에서 오류가 났어요: " + message);
    });
  }

  function mount(root) {
    root = root || document;
    root.querySelectorAll("[data-app-frame]").forEach(function (frame) { mountAppFrame(root, frame); });
    root.querySelectorAll("[data-preview-frame]").forEach(function (frame) {
      if (!bridges.has(frame)) mountPreview(root, frame);
    });
    if (root.querySelector("[data-app-frame], [data-preview-frame]")) listen(); /* also after an unmount */
  }

  window.LifeFrame = {
    attach: attach, serverBackend: serverBackend, memoryBackend: memoryBackend, mount: mount, unmount: unmount,
  };

  /* The chat's previews: this part looks after them, so the chat's own script need not. It may call the
     same three functions as well: a frame is attached once and the listener is one. */
  Life.page("chat", { mount: mount, update: mount, unmount: unmount });
})();
