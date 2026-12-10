/* life-ui.js: life's moving parts, for life's own pages and for the app screens the model writes
   (life.tools.appkit.screen.compose puts this file inside every app frame, where life.ui is this object).

   LifeUI.sheet / confirm / alert / toast       layers: a bottom sheet, a dialog, a toast with an action
   LifeUI.closeLayers()                          closes every open sheet and dialog; a Promise of all gone
   LifeUI.pickDate / pickMonth / pickTime / pickOption   pickers in a sheet; each returns a Promise of
                                                the chosen value, or null when closed without choosing
   LifeUI.enhance(root)                          date, month, time and select fields get life's picker:
                                                the native field stays (hidden) and keeps its value and
                                                events, so forms and code that read .value keep working.
                                                Runs on load and on anything added later; data-native
                                                on a field (or around it) keeps the browser's own control.
   LifeUI.monthView / barChart / ring            a month calendar with marks, bars, a progress ring
   LifeUI.formatDate / formatMonth / formatTime / dday / today

   Style comes from life-ui.css; this file sets style only through CSSOM (el.style), which CSP allows. */
(function () {
  "use strict";
  if (window.LifeUI) return;

  var doc = document;
  var LifeUI = {};
  var bootToday = (window.__LIFE_BOOT__ && window.__LIFE_BOOT__.today) || null;
  var WEEKDAYS = ["일", "월", "화", "수", "목", "금", "토"];
  var inFrame = (function () {
    try {
      return window.self !== window.top;
    } catch (e) {
      return true;
    }
  })();

  /* ---- small helpers ---- */

  var ICONS = {
    down: '<path d="M6 9l6 6 6-6"/>',
    left: '<path d="M15 6l-6 6 6 6"/>',
    right: '<path d="M9 6l6 6-6 6"/>',
    calendar: '<rect x="3.5" y="5" width="17" height="15" rx="3"/><path d="M3.5 10h17M8 3v4M16 3v4"/>',
    clock: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
    close: '<path d="M6 6l12 12M18 6L6 18"/>',
    check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
    search: '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4 4"/>',
    minus: '<path d="M6 12h12"/>',
    plus: '<path d="M12 6v12M6 12h12"/>',
  };

  function icon(name, size) {
    var s = size || 20;
    var holder = doc.createElement("span");
    holder.innerHTML =
      '<svg viewBox="0 0 24 24" width="' + s + '" height="' + s + '" fill="none" stroke="currentColor" ' +
      'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
      (ICONS[name] || "") + "</svg>";
    return holder.firstChild;
  }

  function h(tag, className, text) {
    var el = doc.createElement(tag);
    if (className) el.className = className;
    if (text !== undefined && text !== null) el.textContent = String(text);
    return el;
  }

  function button(label, className) {
    var b = h("button", className || "btn", label);
    b.type = "button";
    return b;
  }

  var uidCount = 0;
  function uid(prefix) {
    uidCount += 1;
    return (prefix || "lu") + "-" + uidCount;
  }

  function each(list, fn) {
    Array.prototype.forEach.call(list, fn);
  }

  /* ---- dates (ISO strings: 2026-12-08, 2026-12, 15:30) ---- */

  function pad(n) {
    return (n < 10 ? "0" : "") + n;
  }
  function iso(y, m, d) {
    return y + "-" + pad(m) + "-" + pad(d);
  }
  function parseDate(s) {
    var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(s || "");
    return m ? { y: +m[1], m: +m[2], d: +m[3] } : null;
  }
  function parseMonth(s) {
    var m = /^(\d{4})-(\d{2})/.exec(s || "");
    return m ? { y: +m[1], m: +m[2] } : null;
  }
  function parseTime(s) {
    var m = /^(\d{1,2}):(\d{2})/.exec(s || "");
    return m ? { h: +m[1], m: +m[2] } : null;
  }
  function daysIn(y, m) {
    return new Date(y, m, 0).getDate();
  }
  function weekday(y, m, d) {
    return new Date(y, m - 1, d).getDay();
  }
  function dayNumber(s) {
    var p = parseDate(s);
    return p ? Math.round(Date.UTC(p.y, p.m - 1, p.d) / 86400000) : null;
  }
  function fromDayNumber(n) {
    var t = new Date(n * 86400000);
    return iso(t.getUTCFullYear(), t.getUTCMonth() + 1, t.getUTCDate());
  }
  function todayIso() {
    var t = (window.life && window.life.today) || bootToday;
    if (t && parseDate(t)) return String(t).slice(0, 10);
    var now = new Date();
    return iso(now.getFullYear(), now.getMonth() + 1, now.getDate());
  }

  LifeUI.today = todayIso;

  /* "2026년 12월 8일 (화)"; short: true leaves out this year's year */
  LifeUI.formatDate = function (s, opts) {
    var p = parseDate(s);
    if (!p) return s || "";
    var short = opts && opts.short && p.y === parseDate(todayIso()).y;
    return (short ? "" : p.y + "년 ") + p.m + "월 " + p.d + "일 (" + WEEKDAYS[weekday(p.y, p.m, p.d)] + ")";
  };
  LifeUI.formatMonth = function (s) {
    var p = parseMonth(s);
    return p ? p.y + "년 " + p.m + "월" : s || "";
  };
  LifeUI.formatTime = function (s) {
    var t = parseTime(s);
    if (!t) return s || "";
    var hour = t.h % 12 === 0 ? 12 : t.h % 12;
    return (t.h < 12 ? "오전 " : "오후 ") + hour + ":" + pad(t.m);
  };
  LifeUI.daysUntil = function (s) {
    var a = dayNumber(s);
    return a === null ? null : a - dayNumber(todayIso());
  };
  /* {days, label: "오늘" | "내일" | "D-5" | "3일 지남", className: "due-late" | "due-soon" | ""} */
  LifeUI.dday = function (s) {
    var days = LifeUI.daysUntil(s);
    if (days === null) return { days: null, label: "", className: "" };
    var label = days === 0 ? "오늘" : days === 1 ? "내일" : days > 0 ? "D-" + days : -days + "일 지남";
    return { days: days, label: label, className: days < 0 ? "due-late" : days <= 3 ? "due-soon" : "" };
  };

  /* ---- layers: one stack for sheets and dialogs ---- */

  var layers = [];
  var popWaiters = [];
  var leaving = []; /* the closing promises of layers on their way out: closed, their history step not popped yet */

  function focusables(root) {
    return Array.prototype.filter.call(
      root.querySelectorAll("button, [href], input, select, textarea, [tabindex]"),
      function (el) {
        return !el.disabled && el.tabIndex >= 0 && el.offsetParent !== null && !el.classList.contains("lu-native");
      }
    );
  }

  function focusQuietly(el) {
    if (!el || !el.focus) return;
    try {
      el.focus({ preventScroll: true });
    } catch (e) {
      el.focus();
    }
  }

  function openLayer(panel, options) {
    var backdrop = h("div", "lu-backdrop");
    var layer = { panel: panel, backdrop: backdrop, options: options, returnFocus: doc.activeElement, pushed: false };
    backdrop.addEventListener("click", function () {
      dismiss(layer);
    });
    doc.body.append(backdrop, panel);
    doc.documentElement.classList.add("lu-locked");
    layers.push(layer);
    /* the phone's back button closes the layer instead of leaving the page */
    if (!inFrame) {
      try {
        history.pushState({ luLayer: layers.length }, "");
        layer.pushed = true;
      } catch (e) {
        layer.pushed = false;
      }
    }
    void panel.offsetWidth; /* start the slide from the closed position */
    backdrop.classList.add("is-open");
    panel.classList.add("is-open");
    setTimeout(function () {
      focusQuietly(options.initialFocus || focusables(panel)[0] || panel);
    }, 40);
    return layer;
  }

  /* Resolves once the layer is gone (and the history entry it added is popped), so what follows
     (a change event that navigates, say) never races the history step. */
  function closeLayer(layer, fromPop) {
    if (layer.closing) return layer.closing;
    var i = layers.indexOf(layer);
    if (i >= 0) layers.splice(i, 1);
    layer.panel.classList.remove("is-open");
    layer.backdrop.classList.remove("is-open");
    setTimeout(function () {
      layer.panel.remove();
      layer.backdrop.remove();
    }, 320);
    if (!layers.length) doc.documentElement.classList.remove("lu-locked");
    if (layer.returnFocus && doc.contains(layer.returnFocus)) focusQuietly(layer.returnFocus);
    layer.closing = new Promise(function (resolve) {
      if (!layer.pushed || fromPop) {
        resolve();
        return;
      }
      var done = false;
      var finish = function () {
        if (done) return;
        done = true;
        resolve();
      };
      popWaiters.push(finish);
      setTimeout(finish, 600);
      history.back();
    });
    leaving.push(layer.closing);
    layer.closing.then(function () {
      leaving.splice(leaving.indexOf(layer.closing), 1);
    });
    return layer.closing;
  }

  function dismiss(layer, fromPop) {
    if (layer.options.onDismiss) layer.options.onDismiss(fromPop);
    else closeLayer(layer, fromPop);
  }

  /* Closes every open layer, the top one first, as if each had been closed without an answer (a dialog
     answers false, a sheet or a picker null). Returns a Promise that resolves when all are gone and the
     history steps they added are popped; at once when none is open or on its way out. For the shell,
     before it swaps to another page: a history step still to be popped would undo the one it adds. */
  LifeUI.closeLayers = function () {
    if (leaving.length) return Promise.all(leaving.slice()).then(LifeUI.closeLayers);
    var top = layers[layers.length - 1];
    if (!top) return Promise.resolve();
    dismiss(top);
    return (top.closing || closeLayer(top)).then(LifeUI.closeLayers);
  };

  window.addEventListener("popstate", function () {
    if (popWaiters.length) {
      popWaiters.shift()();
      return;
    }
    var top = layers[layers.length - 1];
    if (top && top.pushed) dismiss(top, true);
  });

  doc.addEventListener("keydown", function (event) {
    var top = layers[layers.length - 1];
    if (!top) return;
    if (event.key === "Escape") {
      event.preventDefault();
      dismiss(top);
    } else if (event.key === "Tab") {
      var list = focusables(top.panel);
      if (!list.length) {
        event.preventDefault();
        return;
      }
      var first = list[0];
      var last = list[list.length - 1];
      if (!top.panel.contains(doc.activeElement)) {
        event.preventDefault();
        first.focus();
      } else if (event.shiftKey && doc.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && doc.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }
  });

  /* A bottom sheet. opts: title, body (a node or text), actions [{label, kind, value, onClick(api)}],
     initialFocus, onClose(value). Returns {el, body, foot, close(value), closed: Promise}. An action's
     onClick may return false to keep the sheet open. */
  LifeUI.sheet = function (opts) {
    opts = opts || {};
    var panel = h("div", "lu-sheet");
    panel.setAttribute("role", "dialog");
    panel.setAttribute("aria-modal", "true");
    panel.tabIndex = -1;
    var title = h("h2", "lu-sheet-title", opts.title || "");
    title.id = uid("lu-title");
    panel.setAttribute("aria-labelledby", title.id);
    var closeBtn = button(null, "lu-close");
    closeBtn.setAttribute("aria-label", "닫기");
    closeBtn.append(icon("close", 18));
    var head = h("div", "lu-sheet-head");
    head.append(title, closeBtn);
    var body = h("div", "lu-sheet-body");
    if (opts.body !== undefined && opts.body !== null) {
      body.append(typeof opts.body === "string" ? h("p", null, opts.body) : opts.body);
    }
    panel.append(h("div", "lu-sheet-handle"), head, body);

    var finished = false;
    var resolveClosed;
    var api = {
      el: panel,
      body: body,
      foot: null,
      closed: new Promise(function (resolve) {
        resolveClosed = resolve;
      }),
      close: function (value) {
        finish(value, false);
      },
    };

    if (opts.actions && opts.actions.length) {
      var foot = h("div", "lu-sheet-foot");
      opts.actions.forEach(function (action) {
        var b = button(action.label, "btn " + (action.kind || ""));
        b.addEventListener("click", function () {
          if (action.onClick && action.onClick(api) === false) return;
          finish(action.value, false);
        });
        foot.append(b);
      });
      panel.append(foot);
      api.foot = foot;
    }

    var layer = openLayer(panel, {
      initialFocus: opts.initialFocus,
      onDismiss: function (fromPop) {
        finish(null, fromPop);
      },
    });
    closeBtn.addEventListener("click", function () {
      finish(null, false);
    });

    function finish(value, fromPop) {
      if (finished) return;
      finished = true;
      var result = value === undefined ? null : value;
      closeLayer(layer, fromPop).then(function () {
        if (opts.onClose) opts.onClose(result);
        resolveClosed(result);
      });
    }
    return api;
  };

  /* A dialog in the middle. opts: title, ok ("확인"), cancel ("취소", false for none), danger.
     Resolves true for ok, false otherwise. Use it instead of window.confirm. */
  LifeUI.confirm = function (message, opts) {
    opts = opts || {};
    return new Promise(function (resolve) {
      var panel = h("div", "lu-dialog");
      panel.setAttribute("role", "alertdialog");
      panel.setAttribute("aria-modal", "true");
      panel.tabIndex = -1;
      var text = h("p", "lu-dialog-text", message || "");
      text.id = uid("lu-text");
      panel.setAttribute("aria-describedby", text.id);
      if (opts.title) {
        var title = h("h2", "lu-dialog-title", opts.title);
        title.id = uid("lu-title");
        panel.setAttribute("aria-labelledby", title.id);
        panel.append(title);
      } else {
        panel.setAttribute("aria-labelledby", text.id);
      }
      var actions = h("div", "lu-dialog-actions");
      var cancel = opts.cancel === false ? null : button(opts.cancel || "취소", "btn");
      var ok = button(opts.ok || "확인", opts.danger ? "btn btn-danger" : "btn btn-primary");
      if (cancel) actions.append(cancel);
      actions.append(ok);
      panel.append(text, actions);
      var finished = false;
      var layer = openLayer(panel, {
        initialFocus: opts.danger && cancel ? cancel : ok,
        onDismiss: function (fromPop) {
          done(false, fromPop);
        },
      });
      function done(value, fromPop) {
        if (finished) return;
        finished = true;
        closeLayer(layer, fromPop).then(function () {
          resolve(value);
        });
      }
      ok.addEventListener("click", function () {
        done(true, false);
      });
      if (cancel) {
        cancel.addEventListener("click", function () {
          done(false, false);
        });
      }
    });
  };

  LifeUI.alert = function (message, opts) {
    var o = {};
    for (var k in opts || {}) o[k] = opts[k];
    o.cancel = false;
    return LifeUI.confirm(message, o).then(function () {
      return undefined;
    });
  };

  /* A toast. opts: action (a label), onAction(), duration (ms). Returns {close}. */
  var toastBox = null;
  LifeUI.toast = function (message, opts) {
    opts = opts || {};
    if (!toastBox || !doc.body.contains(toastBox)) {
      toastBox = h("div", "lu-toasts");
      toastBox.setAttribute("role", "status");
      toastBox.setAttribute("aria-live", "polite");
      doc.body.append(toastBox);
    }
    var t = h("div", "lu-toast");
    t.append(h("span", null, message));
    var timer = null;
    function close() {
      if (t.classList.contains("is-leaving")) return;
      clearTimeout(timer);
      t.classList.add("is-leaving");
      setTimeout(function () {
        t.remove();
      }, 220);
    }
    if (opts.action) {
      t.classList.add("has-action");
      var act = button(opts.action, "lu-toast-action");
      act.addEventListener("click", function () {
        close();
        if (opts.onAction) opts.onAction();
      });
      t.append(act);
    }
    while (toastBox.children.length >= 3) toastBox.firstChild.remove();
    toastBox.append(t);
    timer = setTimeout(close, opts.duration || (opts.action ? 6000 : 3500));
    return { close: close };
  };

  /* ---- the month grid (date picker and monthView) ---- */

  /* cfg: selected, min, max, marks {date: anything truthy}, onPick(date), onMove(date) when the
     arrow keys leave the month */
  function calendarGrid(y, m, cfg) {
    var grid = h("div", "lu-cal-grid");
    grid.setAttribute("role", "group");
    grid.setAttribute("aria-label", y + "년 " + m + "월");
    WEEKDAYS.forEach(function (w, i) {
      var c = h("span", "lu-cal-wd" + (i === 0 ? " is-sun" : i === 6 ? " is-sat" : ""), w);
      c.setAttribute("aria-hidden", "true");
      grid.append(c);
    });
    var first = weekday(y, m, 1);
    for (var i = 0; i < first; i++) grid.append(h("span"));
    var today = todayIso();
    var count = daysIn(y, m);
    var focusDate = null;
    var inMonth = function (s) {
      return s && s.slice(0, 7) === iso(y, m, 1).slice(0, 7);
    };
    if (inMonth(cfg.focus)) focusDate = cfg.focus;
    else if (inMonth(cfg.selected)) focusDate = cfg.selected;
    else if (inMonth(today)) focusDate = today;
    else focusDate = iso(y, m, 1);
    var marks = cfg.marks || {};
    for (var d = 1; d <= count; d++) {
      var date = iso(y, m, d);
      var wd = (first + d - 1) % 7;
      var b = button(String(d), "lu-cal-day" + (wd === 0 ? " is-sun" : wd === 6 ? " is-sat" : ""));
      b.dataset.date = date;
      var label = m + "월 " + d + "일 " + WEEKDAYS[wd] + "요일";
      if (date === today) {
        b.classList.add("is-today");
        b.setAttribute("aria-current", "date");
        label += ", 오늘";
      }
      if (date === cfg.selected) {
        b.classList.add("is-selected");
        b.setAttribute("aria-pressed", "true");
      }
      if (marks[date]) {
        b.append(h("span", "lu-mark"));
        label += typeof marks[date] === "string" ? ", " + marks[date] : ", 일정 있음";
      }
      if ((cfg.min && date < cfg.min) || (cfg.max && date > cfg.max)) b.disabled = true;
      b.setAttribute("aria-label", label);
      b.tabIndex = date === focusDate ? 0 : -1;
      grid.append(b);
    }
    grid.addEventListener("click", function (event) {
      var target = event.target.closest(".lu-cal-day");
      if (target && !target.disabled && target.dataset.date && cfg.onPick) cfg.onPick(target.dataset.date);
    });
    grid.addEventListener("keydown", function (event) {
      var current = event.target.closest(".lu-cal-day");
      if (!current || !current.dataset.date) return;
      var step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }[event.key];
      if (!step) return;
      event.preventDefault();
      var next = fromDayNumber(dayNumber(current.dataset.date) + step);
      var nextBtn = grid.querySelector('[data-date="' + next + '"]');
      if (nextBtn) {
        current.tabIndex = -1;
        nextBtn.tabIndex = 0;
        nextBtn.focus();
      } else if (cfg.onMove) {
        cfg.onMove(next);
      }
    });
    return grid;
  }

  function calNav(onPrev, onTitle, onNext) {
    var nav = h("div", "lu-cal-nav");
    var prev = button(null, "lu-cal-arrow");
    prev.append(icon("left", 18));
    var title = button(null, "lu-cal-title");
    var titleText = h("span");
    title.append(titleText, icon("down", 16));
    var next = button(null, "lu-cal-arrow");
    next.append(icon("right", 18));
    prev.addEventListener("click", onPrev);
    next.addEventListener("click", onNext);
    title.addEventListener("click", onTitle);
    nav.append(prev, title, next);
    return { el: nav, prev: prev, next: next, title: title, setTitle: function (t) { titleText.textContent = t; } };
  }

  function yearRange(min, max) {
    var ty = parseDate(todayIso()).y;
    var lo = min ? +String(min).slice(0, 4) : ty - 100;
    var hi = max ? +String(max).slice(0, 4) : ty + 20;
    var out = [];
    for (var y = hi; y >= lo; y--) out.push(y);
    return out;
  }

  function cells(items, columns) {
    var box = h("div", "lu-cells" + (columns === 4 ? " four" : ""));
    items.forEach(function (it) {
      var b = button(it.label, "lu-cell");
      if (it.today) b.classList.add("is-today");
      if (it.selected) {
        b.classList.add("is-selected");
        b.setAttribute("aria-pressed", "true");
      }
      if (it.disabled) b.disabled = true;
      b.addEventListener("click", it.onClick);
      box.append(b);
    });
    return box;
  }

  function scrollToSelected(scroller) {
    requestAnimationFrame(function () {
      var sel = scroller.querySelector(".is-selected") || scroller.querySelector(".is-today");
      if (sel) scroller.scrollTop = sel.offsetTop - scroller.clientHeight / 2 + sel.offsetHeight / 2;
    });
  }

  /* ---- pickers ---- */

  /* opts: value, min, max, title, marks, clearable. Resolves "YYYY-MM-DD", "" (cleared) or null. */
  LifeUI.pickDate = function (opts) {
    opts = opts || {};
    var today = todayIso();
    var min = parseDate(opts.min) ? opts.min.slice(0, 10) : null;
    var max = parseDate(opts.max) ? opts.max.slice(0, 10) : null;
    var selected = parseDate(opts.value) ? opts.value.slice(0, 10) : null;
    var start = parseDate(selected || today);
    var view = { y: start.y, m: start.m, mode: "days" };
    var box = h("div", "lu-month");
    var area = h("div");
    var api = null;
    var nav = calNav(
      function () { move(view.mode === "months" ? -12 : -1); },
      function () {
        view.mode = view.mode === "years" ? "days" : "years";
        render();
      },
      function () { move(view.mode === "months" ? 12 : 1); }
    );
    box.append(nav.el, area);

    function move(months) {
      var n = view.y * 12 + (view.m - 1) + months;
      view.y = Math.floor(n / 12);
      view.m = (n % 12) + 1;
      render();
    }
    function pick(date) {
      api.close(date);
    }
    function render(focusDate) {
      nav.prev.hidden = nav.next.hidden = view.mode === "years";
      nav.prev.setAttribute("aria-label", view.mode === "months" ? "이전 해" : "이전 달");
      nav.next.setAttribute("aria-label", view.mode === "months" ? "다음 해" : "다음 달");
      if (view.mode === "days") {
        nav.setTitle(view.y + "년 " + view.m + "월");
        nav.title.setAttribute("aria-label", view.y + "년 " + view.m + "월, 연도와 달 고르기");
        var grid = calendarGrid(view.y, view.m, {
          selected: selected, min: min, max: max, marks: opts.marks, focus: focusDate, onPick: pick,
          onMove: function (date) {
            var p = parseDate(date);
            view.y = p.y;
            view.m = p.m;
            render(date);
            var b = area.querySelector('[data-date="' + date + '"]');
            if (b) b.focus();
          },
        });
        area.replaceChildren(grid);
      } else if (view.mode === "years") {
        nav.setTitle("연도 선택");
        nav.title.setAttribute("aria-label", "날짜로 돌아가기");
        var ty = parseDate(today).y;
        var years = h("div", "lu-years");
        years.append(cells(yearRange(min, max).map(function (y) {
          return {
            label: y + "년", today: y === ty, selected: y === view.y,
            onClick: function () {
              view.y = y;
              view.mode = "months";
              render();
            },
          };
        }), 4));
        area.replaceChildren(years);
        scrollToSelected(years);
      } else {
        nav.setTitle(view.y + "년");
        nav.title.setAttribute("aria-label", "연도 고르기");
        var tp = parseDate(today);
        var months = [];
        for (var mm = 1; mm <= 12; mm++) {
          (function (m) {
            var key = iso(view.y, m, 1).slice(0, 7);
            months.push({
              label: m + "월", today: view.y === tp.y && m === tp.m, selected: m === view.m,
              disabled: (min && key < min.slice(0, 7)) || (max && key > max.slice(0, 7)),
              onClick: function () {
                view.m = m;
                view.mode = "days";
                render();
              },
            });
          })(mm);
        }
        area.replaceChildren(cells(months, 3));
      }
    }
    render();

    var actions = [];
    if (opts.clearable) actions.push({ label: "지우기", value: "" });
    if ((!min || today >= min) && (!max || today <= max)) actions.push({ label: "오늘", value: today });
    var sel = area.querySelector(".is-selected") || area.querySelector('[tabindex="0"]');
    api = LifeUI.sheet({ title: opts.title || "날짜 선택", body: box, actions: actions, initialFocus: sel });
    return api.closed;
  };

  /* opts: value "YYYY-MM", min, max, title, clearable. Resolves "YYYY-MM", "" or null. */
  LifeUI.pickMonth = function (opts) {
    opts = opts || {};
    var today = todayIso().slice(0, 7);
    var selected = parseMonth(opts.value) ? opts.value.slice(0, 7) : null;
    var min = parseMonth(opts.min) ? opts.min.slice(0, 7) : null;
    var max = parseMonth(opts.max) ? opts.max.slice(0, 7) : null;
    var view = { y: parseMonth(selected || today).y, mode: "months" };
    var box = h("div", "lu-month");
    var area = h("div");
    var api = null;
    var nav = calNav(
      function () { view.y -= 1; render(); },
      function () { view.mode = view.mode === "months" ? "years" : "months"; render(); },
      function () { view.y += 1; render(); }
    );
    box.append(nav.el, area);
    function render() {
      nav.prev.hidden = nav.next.hidden = view.mode === "years";
      nav.prev.setAttribute("aria-label", "이전 해");
      nav.next.setAttribute("aria-label", "다음 해");
      if (view.mode === "years") {
        nav.setTitle("연도 선택");
        var years = h("div", "lu-years");
        var ty = +today.slice(0, 4);
        years.append(cells(yearRange(min, max).map(function (y) {
          return { label: y + "년", today: y === ty, selected: y === view.y, onClick: function () { view.y = y; view.mode = "months"; render(); } };
        }), 4));
        area.replaceChildren(years);
        scrollToSelected(years);
        return;
      }
      nav.setTitle(view.y + "년");
      var items = [];
      for (var m = 1; m <= 12; m++) {
        (function (mm) {
          var key = view.y + "-" + pad(mm);
          items.push({
            label: mm + "월", today: key === today, selected: key === selected,
            disabled: (min && key < min) || (max && key > max),
            onClick: function () { api.close(key); },
          });
        })(m);
      }
      area.replaceChildren(cells(items, 3));
    }
    render();
    var actions = [];
    if (opts.clearable) actions.push({ label: "지우기", value: "" });
    actions.push({ label: "이번 달", value: today });
    api = LifeUI.sheet({ title: opts.title || "월 선택", body: box, actions: actions, initialFocus: area.querySelector(".is-selected") });
    return api.closed;
  };

  /* opts: value "HH:MM", step (seconds, like the input's step), title, clearable.
     Resolves "HH:MM", "" or null. */
  LifeUI.pickTime = function (opts) {
    opts = opts || {};
    var cur = parseTime(opts.value);
    var hour = cur ? cur.h : 9;
    var minute = cur ? cur.m : 0;
    var stepMin = +opts.step >= 60 ? Math.max(1, Math.round(+opts.step / 60)) : 5;
    var minutes = [];
    for (var m = 0; m < 60; m += stepMin) minutes.push(m);
    if (minutes.indexOf(minute) < 0) {
      minutes.push(minute);
      minutes.sort(function (a, b) { return a - b; });
    }
    var hours = [];
    for (var hh = 0; hh < 24; hh++) hours.push(hh);
    var wrap = h("div", "lu-time");
    function column(values, chosen, name, onPick) {
      var col = h("div", "lu-time-col");
      col.setAttribute("role", "listbox");
      col.setAttribute("aria-label", name);
      values.forEach(function (v) {
        var b = button(pad(v), "lu-time-item");
        b.setAttribute("role", "option");
        b.setAttribute("aria-label", v + name);
        if (v === chosen) {
          b.classList.add("is-selected");
          b.setAttribute("aria-selected", "true");
        }
        b.addEventListener("click", function () {
          each(col.children, function (c) {
            c.classList.remove("is-selected");
            c.removeAttribute("aria-selected");
          });
          b.classList.add("is-selected");
          b.setAttribute("aria-selected", "true");
          col.scrollTo({ top: b.offsetTop - col.clientHeight / 2 + b.offsetHeight / 2, behavior: "smooth" });
          onPick(v);
        });
        col.append(b);
      });
      return col;
    }
    var hc = column(hours, hour, "시", function (v) { hour = v; });
    var mc = column(minutes, minute, "분", function (v) { minute = v; });
    wrap.append(hc, h("span", "lu-time-sep", ":"), mc);
    var actions = [];
    if (opts.clearable) actions.push({ label: "지우기", value: "" });
    actions.push({
      label: "확인", kind: "btn-primary",
      onClick: function (api) {
        api.close(pad(hour) + ":" + pad(minute));
        return false;
      },
    });
    var api = LifeUI.sheet({ title: opts.title || "시간 선택", body: wrap, actions: actions, initialFocus: hc.querySelector(".is-selected") });
    scrollToSelected(hc);
    scrollToSelected(mc);
    return api.closed;
  };

  /* opts: options [{value, label, disabled, group}], value (an array when multiple), multiple,
     title, search (true to always show the search box). Resolves the value (or array) or null. */
  LifeUI.pickOption = function (opts) {
    opts = opts || {};
    var options = opts.options || [];
    var multiple = !!opts.multiple;
    var chosen = multiple ? (opts.value || []).map(String) : opts.value === undefined || opts.value === null ? null : String(opts.value);
    var box = h("div");
    var list = h("ul", "lu-options");
    list.setAttribute("role", "listbox");
    if (multiple) list.setAttribute("aria-multiselectable", "true");
    var api = null;
    var searchInput = null;
    if (opts.search || options.length > 8) {
      var search = h("div", "lu-search");
      searchInput = h("input");
      searchInput.type = "search";
      searchInput.placeholder = "찾기";
      searchInput.setAttribute("aria-label", "목록에서 찾기");
      searchInput.setAttribute("data-native", "");
      search.append(icon("search", 18), searchInput);
      box.append(search);
      searchInput.addEventListener("input", function () {
        render(searchInput.value.trim().toLowerCase());
      });
    }
    box.append(list);
    function isChosen(v) {
      return multiple ? chosen.indexOf(v) >= 0 : chosen === v;
    }
    function render(filter) {
      list.replaceChildren();
      var lastGroup = null;
      var shown = 0;
      options.forEach(function (o) {
        var value = String(o.value);
        var label = o.label === undefined ? value : String(o.label);
        if (filter && label.toLowerCase().indexOf(filter) < 0) return;
        if (o.group && o.group !== lastGroup) {
          var g = h("li", "lu-group", o.group);
          g.setAttribute("role", "presentation");
          list.append(g);
        }
        lastGroup = o.group || null;
        var li = h("li");
        li.setAttribute("role", "presentation");
        var b = button(null, "lu-option");
        b.setAttribute("role", "option");
        b.setAttribute("aria-selected", isChosen(value) ? "true" : "false");
        b.disabled = !!o.disabled;
        var check = icon("check", 18);
        check.classList.add("lu-option-check");
        b.append(h("span", "lu-option-text", label), check);
        b.addEventListener("click", function () {
          if (!multiple) {
            api.close(value);
            return;
          }
          var at = chosen.indexOf(value);
          if (at >= 0) chosen.splice(at, 1);
          else chosen.push(value);
          b.setAttribute("aria-selected", at >= 0 ? "false" : "true");
        });
        li.append(b);
        list.append(li);
        shown += 1;
      });
      if (!shown) list.append(h("li", "lu-none", "맞는 항목이 없어요"));
    }
    render("");
    var actions = multiple
      ? [{ label: "완료", kind: "btn-primary", onClick: function (a) { a.close(chosen.slice()); return false; } }]
      : [];
    api = LifeUI.sheet({
      title: opts.title || "선택",
      body: box,
      actions: actions,
      initialFocus: list.querySelector('[aria-selected="true"]') || searchInput || undefined,
    });
    if (!multiple) scrollToSelected(api.body);
    return api.closed;
  };

  /* ---- enhancing native fields ---- */

  var PICKABLE = 'input[type="date"], input[type="month"], input[type="time"], select';

  function labelText(native) {
    if (native.dataset.title) return native.dataset.title;
    var label = native.labels && native.labels[0];
    if (!label) return native.getAttribute("aria-label") || "";
    var copy = label.cloneNode(true);
    each(copy.querySelectorAll(".lu-pick, select, input, textarea, .hint, .error"), function (el) {
      el.remove();
    });
    return copy.textContent.replace(/\s+/g, " ").trim();
  }

  function optionsOf(select) {
    var out = [];
    each(select.children, function (child) {
      if (child.tagName === "OPTGROUP") {
        each(child.children, function (o) {
          if (!o.hidden) out.push({ value: o.value, label: o.text, disabled: o.disabled || child.disabled, group: child.label });
        });
      } else if (child.tagName === "OPTION" && !child.hidden) {
        out.push({ value: child.value, label: child.text, disabled: child.disabled });
      }
    });
    return out;
  }

  function fire(el) {
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
  }

  function enhancePick(native) {
    var kind = native.tagName === "SELECT" ? "select" : native.type;
    native.__lu = true;
    var proto = kind === "select" ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
    var valueDesc = Object.getOwnPropertyDescriptor(proto, "value");

    var btn = button(null, "lu-pick");
    btn.setAttribute("aria-haspopup", "dialog");
    var text = h("span", "lu-pick-text");
    text.id = uid("lu-value");
    btn.append(text, icon(kind === "select" ? "down" : kind === "time" ? "clock" : "calendar", 18));
    native.classList.add("lu-native");
    native.setAttribute("tabindex", "-1");
    native.setAttribute("aria-hidden", "true");
    native.after(btn);

    var labelIds = [];
    each(native.labels || [], function (l) {
      if (!l.id) l.id = uid("lu-label");
      labelIds.push(l.id);
      if (!l.contains(btn)) {
        l.addEventListener("click", function (event) {
          event.preventDefault();
          btn.focus();
          open();
        });
      }
    });
    var wrapped = native.labels && native.labels[0] && native.labels[0].contains(btn);
    if (labelIds.length && !wrapped) btn.setAttribute("aria-labelledby", labelIds.join(" ") + " " + text.id);
    native.addEventListener("focus", function () {
      btn.focus();
    });

    function display() {
      if (kind === "select") {
        if (native.multiple) {
          var picked = Array.prototype.filter.call(native.options, function (o) { return o.selected && o.value !== ""; });
          if (!picked.length) return { text: native.getAttribute("data-placeholder") || "선택", empty: true };
          return { text: picked.map(function (o) { return o.text; }).join(", "), empty: false };
        }
        var o = native.options[native.selectedIndex];
        if (!o) return { text: native.getAttribute("data-placeholder") || "선택", empty: true };
        return { text: o.text, empty: o.value === "" };
      }
      var v = valueDesc.get.call(native);
      if (!v) {
        var ph = native.getAttribute("placeholder") || native.getAttribute("data-placeholder");
        return { text: ph || (kind === "time" ? "시간 선택" : kind === "month" ? "월 선택" : "날짜 선택"), empty: true };
      }
      var shown = kind === "date" ? LifeUI.formatDate(v) : kind === "month" ? LifeUI.formatMonth(v) : LifeUI.formatTime(v);
      return { text: shown, empty: false };
    }
    function sync() {
      var d = display();
      text.textContent = d.text;
      btn.classList.toggle("is-empty", d.empty);
      btn.disabled = native.disabled;
      if (!labelIds.length && native.getAttribute("aria-label")) {
        btn.setAttribute("aria-label", native.getAttribute("aria-label") + ", " + d.text);
      }
    }

    try {
      Object.defineProperty(native, "value", {
        configurable: true,
        get: function () { return valueDesc.get.call(this); },
        set: function (v) { valueDesc.set.call(this, v); sync(); },
      });
      if (kind === "select") {
        var indexDesc = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "selectedIndex");
        Object.defineProperty(native, "selectedIndex", {
          configurable: true,
          get: function () { return indexDesc.get.call(this); },
          set: function (v) { indexDesc.set.call(this, v); sync(); },
        });
      }
    } catch (e) {
      /* the change listener below still keeps the button in step */
    }
    native.showPicker = function () { open(); };
    native.addEventListener("change", sync);
    native.addEventListener("input", sync);
    if (native.form) native.form.addEventListener("reset", function () { setTimeout(sync, 0); });
    new MutationObserver(sync).observe(native, {
      attributes: true,
      attributeFilter: ["disabled", "value", "selected", "label", "min", "max"],
      childList: kind === "select",
      subtree: kind === "select",
      characterData: kind === "select",
    });

    function open() {
      if (native.disabled || native.readOnly) return;
      var title = labelText(native) || undefined;
      var clearable = !native.required;
      var before = kind === "select" && native.multiple
        ? Array.prototype.filter.call(native.options, function (o) { return o.selected; }).map(function (o) { return o.value; })
        : valueDesc.get.call(native);
      var promise;
      if (kind === "date") promise = LifeUI.pickDate({ value: before, min: native.min, max: native.max, title: title, clearable: clearable });
      else if (kind === "month") promise = LifeUI.pickMonth({ value: before, min: native.min, max: native.max, title: title, clearable: clearable });
      else if (kind === "time") promise = LifeUI.pickTime({ value: before, step: native.step, title: title, clearable: clearable });
      else promise = LifeUI.pickOption({ options: optionsOf(native), value: before, multiple: native.multiple, title: title });
      promise.then(function (v) {
        if (v === null || v === undefined) return;
        if (kind === "select" && native.multiple) {
          each(native.options, function (o) { o.selected = v.indexOf(o.value) >= 0; });
          sync();
          if (v.slice().sort().join("\u0000") !== before.slice().sort().join("\u0000")) fire(native);
        } else {
          valueDesc.set.call(native, v);
          sync();
          if (v !== before) fire(native);
        }
        focusQuietly(btn);
      });
    }
    btn.addEventListener("click", open);
    sync();
  }

  function enhanceRange(input) {
    input.__lu = true;
    var desc = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value");
    function fill() {
      var min = input.min === "" ? 0 : +input.min;
      var max = input.max === "" ? 100 : +input.max;
      var v = +desc.get.call(input);
      var pct = max > min ? ((v - min) / (max - min)) * 100 : 0;
      input.style.setProperty("--fill", Math.max(0, Math.min(100, pct)) + "%");
    }
    try {
      Object.defineProperty(input, "value", {
        configurable: true,
        get: function () { return desc.get.call(this); },
        set: function (v) { desc.set.call(this, v); fill(); },
      });
    } catch (e) {
      /* input events still keep the fill */
    }
    input.addEventListener("input", fill);
    input.addEventListener("change", fill);
    fill();
  }

  /* <input type="number" data-stepper>: − and + around the number */
  function enhanceStepper(input) {
    input.__lu = true;
    var wrap = h("div", "lu-stepper");
    var minus = button(null, "icon-btn quiet");
    minus.setAttribute("aria-label", "줄이기");
    minus.append(icon("minus", 18));
    var plus = button(null, "icon-btn quiet");
    plus.setAttribute("aria-label", "늘리기");
    plus.append(icon("plus", 18));
    input.before(wrap);
    wrap.append(minus, input, plus);
    function step(up) {
      if (input.disabled || input.readOnly) return;
      var before = input.value;
      try {
        if (up) input.stepUp();
        else input.stepDown();
      } catch (e) {
        input.value = input.min || "0";
      }
      if (input.value !== before) fire(input);
    }
    minus.addEventListener("click", function () { step(false); });
    plus.addEventListener("click", function () { step(true); });
  }

  function skip(el) {
    return el.__lu || el.closest("[data-native]");
  }

  LifeUI.enhance = function (root) {
    root = root || doc;
    if (root.nodeType !== 1 && root.nodeType !== 9) return;
    var found = [];
    if (root.matches && root.matches(PICKABLE + ', input[type="range"], input[type="number"][data-stepper]')) found.push(root);
    each(root.querySelectorAll(PICKABLE + ', input[type="range"], input[type="number"][data-stepper]'), function (el) {
      found.push(el);
    });
    found.forEach(function (el) {
      if (skip(el)) return;
      if (el.type === "range") enhanceRange(el);
      else if (el.type === "number") enhanceStepper(el);
      else enhancePick(el);
    });
  };

  /* ---- charts and calendars to show things ---- */

  /* data: [{label, value, color}]; opts: max, format(value), height, label (for screen readers) */
  LifeUI.barChart = function (target, data, opts) {
    opts = opts || {};
    data = data || [];
    var max = +opts.max || Math.max.apply(null, data.map(function (d) { return +d.value || 0; }).concat([0])) || 1;
    var format = opts.format || function (v) { return String(v); };
    var box = h("div", "lu-bars");
    box.setAttribute("role", "img");
    box.setAttribute("aria-label", opts.label || data.map(function (d) { return d.label + " " + format(d.value); }).join(", "));
    if (opts.height) box.style.height = opts.height + "px";
    data.forEach(function (d) {
      var col = h("div", "lu-bar");
      col.setAttribute("aria-hidden", "true");
      var track = h("div", "lu-bar-track");
      var fillEl = h("span", "lu-bar-fill");
      fillEl.style.height = Math.max(0, Math.min(100, ((+d.value || 0) / max) * 100)) + "%";
      if (d.color) fillEl.style.background = d.color;
      track.append(fillEl);
      col.append(h("span", "lu-bar-value", format(d.value)), track, h("span", "lu-bar-label", d.label));
      box.append(col);
    });
    if (target) target.replaceChildren(box);
    return box;
  };

  /* A ring for a percentage: returns <span class="ring"> to put anywhere. */
  LifeUI.ring = function (pct, opts) {
    opts = opts || {};
    var p = Math.max(0, Math.min(100, Math.round(+pct || 0)));
    var holder = h("span");
    var len = 144.5;
    holder.innerHTML =
      '<span class="ring" role="img"><svg viewBox="0 0 56 56" aria-hidden="true">' +
      '<circle class="ring-track" cx="28" cy="28" r="23" fill="none" stroke-width="6"/>' +
      '<circle class="ring-fill" cx="28" cy="28" r="23" fill="none" stroke-width="6"' +
      (p ? ' stroke-linecap="round"' : "") +
      ' stroke-dasharray="' + ((p / 100) * len).toFixed(1) + " " + len + '" transform="rotate(-90 28 28)"/>' +
      '</svg><span class="ring-pct"></span></span>';
    var ring = holder.firstChild;
    ring.querySelector(".ring-pct").textContent = opts.text === undefined ? p + "%" : opts.text;
    ring.setAttribute("aria-label", opts.label || p + "%");
    return ring;
  };

  /* A month calendar to show dates. opts: month "YYYY-MM", marks {date: true | "what"}, selected,
     min, max, onSelect(date), onMonth("YYYY-MM"). Returns {el, setMonth, setMarks, select, month()}. */
  LifeUI.monthView = function (target, opts) {
    opts = opts || {};
    var start = parseMonth(opts.month) || parseMonth(opts.selected) || parseMonth(todayIso());
    var state = { y: start.y, m: start.m, selected: opts.selected || null, marks: opts.marks || {} };
    var box = h("div", "lu-month lu-monthview");
    var area = h("div");
    var nav = calNav(
      function () { shift(-1); },
      function () {
        var t = parseMonth(todayIso());
        state.y = t.y;
        state.m = t.m;
        render();
        if (opts.onMonth) opts.onMonth(api.month());
      },
      function () { shift(1); }
    );
    nav.prev.setAttribute("aria-label", "이전 달");
    nav.next.setAttribute("aria-label", "다음 달");
    nav.title.lastChild.remove();
    box.append(nav.el, area);
    function shift(n) {
      var k = state.y * 12 + (state.m - 1) + n;
      state.y = Math.floor(k / 12);
      state.m = (k % 12) + 1;
      render();
      if (opts.onMonth) opts.onMonth(api.month());
    }
    function render(focusDate) {
      nav.setTitle(state.y + "년 " + state.m + "월");
      nav.title.setAttribute("aria-label", state.y + "년 " + state.m + "월, 이번 달로");
      area.replaceChildren(calendarGrid(state.y, state.m, {
        selected: state.selected, marks: state.marks, min: opts.min, max: opts.max, focus: focusDate,
        onPick: function (date) {
          state.selected = date;
          render(date);
          var b = area.querySelector('[data-date="' + date + '"]');
          if (b) b.focus();
          if (opts.onSelect) opts.onSelect(date);
        },
        onMove: function (date) {
          var p = parseDate(date);
          state.y = p.y;
          state.m = p.m;
          render(date);
          var b = area.querySelector('[data-date="' + date + '"]');
          if (b) b.focus();
          if (opts.onMonth) opts.onMonth(api.month());
        },
      }));
    }
    var api = {
      el: box,
      month: function () { return state.y + "-" + pad(state.m); },
      setMonth: function (month) {
        var p = parseMonth(month);
        if (!p) return;
        state.y = p.y;
        state.m = p.m;
        render();
      },
      setMarks: function (marks) {
        state.marks = marks || {};
        render();
      },
      select: function (date) {
        state.selected = date || null;
        var p = parseDate(date);
        if (p) {
          state.y = p.y;
          state.m = p.m;
        }
        render();
      },
    };
    render();
    if (target) target.replaceChildren(box);
    return api;
  };

  LifeUI.icon = icon;

  /* ---- start: enhance what is there, and whatever comes later ---- */

  var pending = [];
  var queued = false;
  function flush() {
    queued = false;
    var nodes = pending;
    pending = [];
    nodes.forEach(function (n) {
      if (n.isConnected) LifeUI.enhance(n);
    });
  }
  function start() {
    LifeUI.enhance(doc);
    new MutationObserver(function (records) {
      records.forEach(function (r) {
        each(r.addedNodes, function (n) {
          if (n.nodeType === 1) pending.push(n);
        });
      });
      if (pending.length && !queued) {
        queued = true;
        Promise.resolve().then(flush);
      }
    }).observe(doc.body || doc.documentElement, { childList: true, subtree: true });
  }
  if (doc.readyState === "loading") doc.addEventListener("DOMContentLoaded", start);
  else start();

  window.LifeUI = LifeUI;
})();
