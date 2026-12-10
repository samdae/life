/* Runs first inside an app's frame (life.tools.appkit.screen.compose). The frame is sandboxed: no
   network, no storage, no cookies. Its only way to data is window.life, which asks the page
   around it (static/appframe.js) with postMessage; that page reads and writes life's database. */
(function () {
  "use strict";
  var boot = window.__LIFE_BOOT__ || {};
  try { delete window.__LIFE_BOOT__; } catch (e) { window.__LIFE_BOOT__ = undefined; }
  var host = window.parent;
  var pending = {};
  var seq = 0;

  /* The page's script can start after this frame's (it is deferred, and a phone may still be
     downloading it), and a message sent before it listens is lost. So the frame says hello until
     the page answers, and holds every message until then. */
  var ready = false;
  var held = [];
  function send(message) {
    if (ready) host.postMessage(message, "*"); else held.push(message);
  }
  function hello() { host.postMessage({ life: 1, op: "hello" }, "*"); }
  var helloTimer = setInterval(hello, 100);
  hello();

  function call(op, args) {
    return new Promise(function (resolve, reject) {
      seq += 1;
      pending[seq] = { resolve: resolve, reject: reject };
      send({ life: 1, id: seq, op: op, args: args || {} });
    });
  }

  window.addEventListener("message", function (event) {
    if (event.source !== host) return;
    var m = event.data;
    if (!m || m.life !== 1) return;
    if (m.op === "hello") {
      if (!ready) {
        ready = true;
        clearInterval(helloTimer);
        held.splice(0).forEach(function (message) { host.postMessage(message, "*"); });
      }
      return;
    }
    if (!pending[m.id]) return;
    var p = pending[m.id];
    delete pending[m.id];
    if (m.ok) {
      p.resolve(m.data);
    } else {
      var err = new Error(m.error || "요청을 처리하지 못했어요.");
      err.fromLife = true; /* the page around already showed it */
      p.reject(err);
    }
  });

  function report(message) {
    try {
      send({ life: 1, op: "error", args: { message: String(message || "").slice(0, 300) } });
    } catch (e) { /* nothing more to do */ }
  }
  window.addEventListener("error", function (event) {
    report(event.message || "화면에서 오류가 났어요.");
  });
  window.addEventListener("unhandledrejection", function (event) {
    var reason = event.reason;
    if (reason && reason.fromLife) {
      event.preventDefault();
      return;
    }
    report(reason && reason.message ? reason.message : reason);
  });

  function frozen(value) {
    if (value && typeof value === "object") {
      Object.keys(value).forEach(function (k) { frozen(value[k]); });
      Object.freeze(value);
    }
    return value;
  }

  /* ---- life.form / life.edit: the add-and-edit form of a collection, drawn from the spec, so a
     screen does not write one per app (and every app's form looks and checks the same) ---- */
  var spec = boot.app || {};
  var formSeq = 0;

  function collectionOf(key) {
    var list = spec.collections || [];
    for (var i = 0; i < list.length; i++) if (list[i].key === key) return list[i];
    throw new Error("이 앱에는 '" + key + "' 기록 묶음이 없어요.");
  }

  function node(tag, className, text) {
    var el = document.createElement(tag);
    if (className) el.className = className;
    if (text !== undefined && text !== null) el.textContent = String(text);
    return el;
  }

  function digits(text) { return String(text || "").replace(/[^\d]/g, ""); }
  function commas(n) { return Number(n).toLocaleString("ko-KR"); }

  function input(f, value, id) {
    var el, read;
    var empty = value === undefined || value === null || value === "";
    if (f.type === "longtext") {
      el = node("textarea");
      el.rows = 3;
      el.value = empty ? "" : String(value);
      read = function () { return el.value.trim() || null; };
    } else if (f.type === "money") {
      el = node("input");
      el.type = "text";
      el.inputMode = "numeric";
      el.value = empty ? "" : commas(value);
      el.addEventListener("input", function () { var d = digits(el.value); el.value = d ? commas(d) : ""; });
      read = function () { var d = digits(el.value); return d ? Number(d) : null; };
    } else if (f.type === "number") {
      el = node("input");
      el.type = "text";
      el.inputMode = "decimal";
      el.value = empty ? "" : String(value);
      read = function () {
        var t = el.value.replace(/,/g, "").trim();
        if (!t) return null;
        var n = Number(t);
        if (!isFinite(n)) throw new Error("숫자로 적어 주세요.");
        return n;
      };
    } else if (f.type === "date" || f.type === "time") {
      el = node("input");
      el.type = f.type; /* life's calendar or time sheet (life-ui enhances it) */
      el.value = empty ? "" : String(value);
      read = function () { return el.value || null; };
    } else if (f.type === "bool") {
      el = node("input", "switch");
      el.type = "checkbox";
      el.checked = value === true;
      read = function () { return el.checked; };
    } else if (f.type === "choice" && (f.options || []).length <= 6) {
      el = node("div", "chips");
      el.setAttribute("role", "radiogroup");
      (f.options || []).forEach(function (o) {
        var b = node("button", "chip", o);
        b.type = "button";
        b.setAttribute("aria-pressed", String(o === value));
        b.addEventListener("click", function () {
          var on = b.getAttribute("aria-pressed") === "true";
          if (on && f.required) return;
          el.querySelectorAll(".chip").forEach(function (c) { c.setAttribute("aria-pressed", "false"); });
          if (!on) b.setAttribute("aria-pressed", "true");
        });
        el.appendChild(b);
      });
      read = function () { var on = el.querySelector('.chip[aria-pressed="true"]'); return on ? on.textContent : null; };
    } else if (f.type === "choice") {
      el = node("select");
      el.appendChild(node("option", null, "고르기")).value = "";
      (f.options || []).forEach(function (o) { var opt = node("option", null, o); opt.value = o; el.appendChild(opt); });
      el.value = empty ? "" : String(value);
      read = function () { return el.value || null; };
    } else {
      el = node("input");
      el.type = "text";
      el.value = empty ? "" : String(value);
      read = function () { return el.value.trim() || null; };
    }
    el.id = id;
    return { el: el, read: read };
  }

  /* life.form(collection, values, {fields: [keys]}) -> {el, read(), focus()}. read() gives the values
     (an emptied field as null) or null after marking what is missing or wrong. */
  function form(collection, values, opts) {
    var coll = collectionOf(collection);
    values = values || {};
    opts = opts || {};
    var root = node("form", "lu-record-form");
    root.noValidate = true;
    var fields = [];
    formSeq += 1;
    coll.fields.forEach(function (f) {
      if (opts.fields && opts.fields.indexOf(f.key) < 0) return;
      var id = "lf-" + formSeq + "-" + f.key;
      var box = node("div", "field");
      var unit = f.unit || (f.type === "money" ? "원" : "");
      var label = node("label", "label", f.label + (unit ? " (" + unit + ")" : ""));
      label.htmlFor = id;
      if (f.required) label.appendChild(node("span", "meta-text", " 꼭"));
      var control = input(f, values[f.key], id);
      if (f.type === "choice" && control.el.tagName === "DIV") control.el.setAttribute("aria-labelledby", id + "-l");
      label.id = id + "-l";
      var error = node("p", "error");
      error.hidden = true;
      box.append(label, control.el, error);
      ["input", "change", "click"].forEach(function (type) {
        control.el.addEventListener(type, function () { error.hidden = true; });
      });
      root.appendChild(box);
      fields.push({ f: f, control: control, error: error });
    });
    function read() {
      var out = {};
      var first = null;
      fields.forEach(function (x) {
        x.error.hidden = true;
        var v;
        try {
          v = x.control.read();
        } catch (e) {
          x.error.textContent = e.message;
          x.error.hidden = false;
          first = first || x;
          return;
        }
        if (x.f.required && (v === null || v === "")) {
          x.error.textContent = x.f.label + " 칸을 채워 주세요.";
          x.error.hidden = false;
          first = first || x;
          return;
        }
        out[x.f.key] = v;
      });
      if (first) {
        if (first.control.el.focus) first.control.el.focus();
        return null;
      }
      return out;
    }
    return {
      el: root,
      read: read,
      focus: function () { if (fields[0] && fields[0].control.el.focus) fields[0].control.el.focus(); },
    };
  }

  function strip(values) {
    var out = {};
    Object.keys(values).forEach(function (k) { if (values[k] !== null) out[k] = values[k]; });
    return out;
  }

  /* life.edit(collection, record, {title, values, fields}) -> Promise: the saved record (for a
     single collection: its values), {removed: true, id} after 지우기, or null when closed. Without
     a record it adds one (values: what to start with). Saving and deleting go through life.*; a
     refusal is shown by life and the sheet stays open. */
  async function edit(collection, record, opts) {
    var coll = collectionOf(collection);
    opts = opts || {};
    var UI = window.LifeUI;
    var start = coll.single ? (record || await window.life.get(collection)) : (record ? record.values : opts.values);
    var f = form(collection, start || {}, { fields: opts.fields });
    var working = false;
    return new Promise(function (resolve) {
      var sheet;
      function busy(on) {
        working = on;
        if (sheet && sheet.foot) sheet.foot.querySelectorAll("button").forEach(function (b) { b.disabled = on; });
      }
      async function save() {
        if (working) return;
        var values = f.read();
        if (!values) return;
        busy(true);
        try {
          var saved;
          if (coll.single) saved = await window.life.set(collection, values);
          else if (record) saved = await window.life.update(record.id, values);
          else saved = await window.life.add(collection, strip(values));
          busy(false);
          sheet.close(saved);
        } catch (e) {
          busy(false); /* life already showed why */
        }
      }
      async function remove() {
        if (working) return;
        var ok = await UI.confirm("지운 기록은 되돌릴 수 없어요.", { title: "이 기록을 지울까요?", ok: "지우기", danger: true });
        if (!ok) return;
        busy(true);
        try {
          await window.life.remove(record.id);
          busy(false);
          sheet.close({ removed: true, id: record.id });
        } catch (e) {
          busy(false);
        }
      }
      var actions = [];
      if (record && !coll.single) actions.push({ label: "지우기", kind: "btn-quiet menu-danger", onClick: function () { remove(); return false; } });
      actions.push({ label: "저장", kind: "btn-primary", onClick: function () { save(); return false; } });
      f.el.addEventListener("submit", function (event) { event.preventDefault(); save(); });
      sheet = UI.sheet({
        title: opts.title || coll.label + (record || coll.single ? " 고치기" : " 추가"),
        body: f.el,
        actions: actions,
        onClose: function (value) { resolve(value === undefined ? null : value); },
      });
    });
  }

  window.life = Object.freeze({
    app: frozen(boot.app || {}),
    today: boot.today,
    preview: !!boot.preview,
    list: function (collection) { return call("list", { collection: collection }); },
    add: function (collection, values) { return call("add", { collection: collection, values: values }); },
    update: function (id, changes) { return call("update", { id: id, values: changes }); },
    remove: function (id) { return call("remove", { id: id }); },
    get: function (collection) { return call("get", { collection: collection }); },
    set: function (collection, values) { return call("set", { collection: collection, values: values }); },
    toast: function (text) { send({ life: 1, op: "toast", args: { text: String(text) } }); },
    /* the app's server code (spec actions and jobs) */
    call: function (name, args) { return call("call", { name: String(name), args: args || {} }); },
    jobs: function () { return call("jobs", {}); },
    runJob: function (key) { return call("run_job", { key: String(key) }); },
    form: form,
    edit: edit,
    ui: window.LifeUI || null, /* life's components (life-ui.js), loaded before this bridge */
  });
})();
