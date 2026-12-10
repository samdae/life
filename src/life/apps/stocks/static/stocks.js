/* 주식칼럼 티커: stocks_ticker.html (the box for a ticker and the trends asked for) and
   stocks_trend.html (one trend). Suggests stocks as the name is typed, asks whether the stock is the one
   meant (and says that it takes about 3 minutes) before a trend is asked for, deletes a trend, and polls
   while one is being made (life/apps/stocks: routes.py, actions.py, worker.py). docs/impl/35-apps-stocks.md

   Each page is a Life.page made of the parts below. A part finds its elements under root when the page
   is shown; the listeners and timers it adds are taken away when the page leaves, so nothing is kept
   from one showing to the next.

   After Life.refresh() the shell puts what the server changed into the page in place and calls update:
   an element that did not change is the same node, a changed one is a new node. A part that listens on
   elements of its own (the box) starts again when one of them was replaced, and the polling takes up
   the trends the page shows now. Both pages poll the trends they show, so they are not live: the shell
   does not refresh them by itself. */
(function () {
  "use strict";

  var Life = window.Life;
  var TYPING_MS = 220; /* a word is looked up this long after the last key */
  var BLUR_MS = 150; /* the list stays this long after the box loses the focus, so a tap on it lands */
  var POLL_MS = 3000;
  var WAITING = '[data-trend][data-status="queued"], [data-trend][data-status="running"]';

  function label(item) {
    return item.name + " (" + item.code + (item.market ? " · " + item.market : "") + ")";
  }

  async function suggestions(text) {
    try {
      var got = await Life.api("GET", "/api/stocks/suggest?q=" + encodeURIComponent(text));
      return got.items || [];
    } catch (e) {
      return [];
    }
  }

  /* One showing of a part of a page. What the part adds through it is taken away by end().
     mounted.on says whether the page itself is still on screen (a part may start again while it is). */
  function showing(root, mounted) {
    var listeners = [];
    var timeouts = [];
    var intervals = [];
    var leaving = [];
    var self = {
      root: root,
      mounted: mounted,
      alive: true,
      on: function (el, type, fn) {
        el.addEventListener(type, fn);
        listeners.push([el, type, fn]);
      },
      later: function (fn, ms) {
        var id = setTimeout(function () {
          timeouts.splice(timeouts.indexOf(id), 1);
          fn();
        }, ms);
        timeouts.push(id);
        return id;
      },
      cancel: function (id) {
        var at = timeouts.indexOf(id);
        if (at < 0) return;
        timeouts.splice(at, 1);
        clearTimeout(id);
      },
      every: function (fn, ms) {
        var id = setInterval(fn, ms);
        intervals.push(id);
        return id;
      },
      stop: function (id) {
        var at = intervals.indexOf(id);
        if (at < 0) return;
        intervals.splice(at, 1);
        clearInterval(id);
      },
      atEnd: function (fn) {
        leaving.push(fn);
      },
      end: function () {
        self.alive = false;
        listeners.splice(0).forEach(function (l) {
          l[0].removeEventListener(l[1], l[2]);
        });
        timeouts.splice(0).forEach(clearTimeout);
        intervals.splice(0).forEach(clearInterval);
        leaving.splice(0).forEach(function (fn) {
          fn();
        });
      },
    };
    return self;
  }

  /* The box for a ticker: stocks to pick from while a name is typed, then "이 종목이 맞아요?". */
  function trendForm(page) {
    var bound = []; /* the elements this showing listens on and writes to, a form each */
    page.root.querySelectorAll("[data-trend-form]").forEach(function (form) {
      var input = form.querySelector("input[name=query]");
      var list = form.querySelector("[data-suggest]");
      var errorBox = form.querySelector("[data-error]");
      bound.push({ form: form, input: input, list: list, errorBox: errorBox });
      var picked = null; /* {code, name, market} chosen from the list, while the box still shows its name */
      var items = [];
      var active = -1;
      var timer = null;
      var asked = 0;

      function close() {
        list.hidden = true;
        list.textContent = "";
        items = [];
        active = -1;
        input.setAttribute("aria-expanded", "false");
        input.removeAttribute("aria-activedescendant");
      }

      function mark(index) {
        active = index;
        Array.prototype.forEach.call(list.children, function (li, i) {
          li.setAttribute("aria-selected", i === index ? "true" : "false");
          if (i === index) {
            input.setAttribute("aria-activedescendant", li.id);
            li.scrollIntoView({ block: "nearest" });
          }
        });
      }

      function choose(item) {
        picked = item;
        input.value = item.name;
        close();
      }

      function show(found) {
        list.textContent = "";
        items = found;
        active = -1;
        if (!found.length) {
          close();
          return;
        }
        found.forEach(function (item, i) {
          var li = document.createElement("li");
          li.id = "trend-suggest-" + i;
          li.setAttribute("role", "option");
          li.setAttribute("aria-selected", "false");
          var name = document.createElement("span");
          name.className = "stocks-suggest-name";
          name.textContent = item.name;
          var meta = document.createElement("span");
          meta.className = "stocks-suggest-meta";
          meta.textContent = item.code + (item.market ? " · " + item.market : "");
          li.append(name, meta);
          li.addEventListener("mousedown", function (e) {
            e.preventDefault(); /* keep the focus in the box */
          });
          li.addEventListener("click", function () {
            choose(item);
            input.focus();
          });
          list.append(li);
        });
        list.hidden = false;
        input.setAttribute("aria-expanded", "true");
      }

      page.on(input, "input", function () {
        if (picked && input.value.trim() !== picked.name) picked = null;
        page.cancel(timer);
        var text = input.value.trim();
        if (!text) {
          close();
          return;
        }
        timer = page.later(async function () {
          var mine = ++asked;
          var found = await suggestions(text);
          if (!page.alive || mine !== asked || input.value.trim() !== text) return; /* a newer word is on its way */
          show(found);
        }, TYPING_MS);
      });

      page.on(input, "keydown", function (e) {
        if (list.hidden || !items.length) return;
        if (e.key === "ArrowDown") {
          e.preventDefault();
          mark((active + 1) % items.length);
        } else if (e.key === "ArrowUp") {
          e.preventDefault();
          mark(active <= 0 ? items.length - 1 : active - 1);
        } else if (e.key === "Enter" && active >= 0) {
          e.preventDefault();
          choose(items[active]);
        } else if (e.key === "Escape") {
          close();
        }
      });

      page.on(input, "blur", function () {
        page.later(close, BLUR_MS);
      });

      page.atEnd(close); /* an open list would be left without its listeners */

      page.on(form, "submit", async function (event) {
        event.preventDefault();
        page.cancel(timer);
        close();
        var text = input.value.trim();
        Life.showError(errorBox, "");
        if (!text) {
          Life.showError(errorBox, "종목 이름이나 티커를 입력해 주세요.");
          return;
        }
        var stock = picked && picked.name === text ? picked : null;
        if (!stock) {
          var found = await suggestions(text);
          if (!page.alive) return;
          var low = text.toLowerCase();
          stock =
            found.find(function (x) {
              return x.name.toLowerCase() === low || x.code.toLowerCase() === low;
            }) || found[0] || null;
        }
        var wait = "최근 30일 SNS·뉴스와 관련 컬럼을 모아 정리하는 데 3분쯤 걸려요.\n확인을 누르면 시작하고, 취소하면 찾지 않아요.";
        var ok = await Life.confirm(
          stock ? label(stock) + "\n\n" + wait : "‘" + text + "’에 맞는 종목을 찾지 못했어요. 적은 그대로 찾아볼게요.\n\n" + wait,
          { title: stock ? "이 종목이 맞아요?" : "이대로 찾을까요?", ok: "확인", cancel: "취소" }
        );
        if (!ok || !page.alive) return;
        var body = stock ? { query: text, code: stock.code, name: stock.name } : { query: text };
        var button = form.querySelector("button[type=submit]");
        var made = null;
        Life.busy(
          button,
          async function () {
            try {
              made = await Life.api("POST", "/api/stocks/trends", body);
            } catch (e) {
              Life.showError(errorBox, e.message);
            }
          },
          "보내는 중…"
        ).then(function () {
          /* once the button is free again: to the trend, if this page is still the one on screen */
          if (made && page.mounted.on) Life.go(made.url);
        });
      });
    });

    return {
      /* true when the page no longer has the elements this showing listens on: it then starts again */
      stale: function () {
        var forms = page.root.querySelectorAll("[data-trend-form]");
        if (forms.length !== bound.length) return true;
        return bound.some(function (b, i) {
          return (
            forms[i] !== b.form ||
            b.form.querySelector("input[name=query]") !== b.input ||
            b.form.querySelector("[data-suggest]") !== b.list ||
            b.form.querySelector("[data-error]") !== b.errorBox
          );
        });
      },
    };
  }

  /* 찾아본 종목 지우기 (a running one stops before its model call). One listener on root, and the
     elements are looked up at the click: nothing to do when the page was changed in place. */
  function trendDelete(page) {
    var root = page.root;
    page.on(root, "click", async function (event) {
      var button = event.target.closest("[data-trend-delete]");
      if (!button || !root.contains(button)) return;
      var id = button.dataset.trendDelete;
      /* its row in the list, or (on the trend's own page) the trend beside the button */
      var trend = button.closest("[data-trend]") || root.querySelector('[data-trend][data-trend-id="' + id + '"]');
      var running = trend && (trend.dataset.status === "queued" || trend.dataset.status === "running");
      var ok = await Life.confirm(
        "‘" + button.dataset.trendName + "’ 동향을 지울까요? 되돌릴 수 없어요." +
          (running ? "\n아직 정리 중이라 지우면 정리도 멈춰요." : ""),
        { title: "찾아본 종목 지우기", ok: "지우기", cancel: "취소", danger: true }
      );
      if (!ok || !page.alive) return;
      var errorBox = root.querySelector("[data-trend-delete-error]");
      Life.showError(errorBox, "");
      var deleted = false;
      Life.busy(
        button,
        async function () {
          try {
            await Life.api("POST", "/api/stocks/trends/" + encodeURIComponent(id) + "/delete");
            deleted = true;
          } catch (e) {
            Life.showError(errorBox, e.message);
          }
        },
        "지우는 중…"
      ).then(function () {
        /* once the button is free again: from the trend's own page to the list, else the list drawn again */
        if (!deleted || !page.alive) return;
        if (button.dataset.after) Life.go(button.dataset.after);
        else Life.refresh();
      });
    });
  }

  /* While a trend is being made its step is shown, and the page is drawn again when it has ended.
     The trends are looked up under root at every round, so the rows may come and go. */
  function trendProgress(page) {
    var root = page.root;
    var ended = {}; /* trends seen to have ended, until the page shows them as ended */
    var asking = false;
    var poll = null;

    function shownWaiting() {
      return Array.prototype.slice.call(root.querySelectorAll(WAITING));
    }

    function waiting() {
      return shownWaiting().filter(function (el) {
        return !ended[el.dataset.trendId];
      });
    }

    async function round() {
      if (asking) return; /* the last round is still on its way */
      var trends = waiting();
      if (!trends.length) {
        page.stop(poll);
        poll = null;
        return;
      }
      asking = true;
      try {
        for (var i = 0; i < trends.length; i++) {
          var state;
          try {
            state = await Life.api("GET", "/api/stocks/trends/" + encodeURIComponent(trends[i].dataset.trendId));
          } catch (e) {
            continue; /* keep polling; a short network gap should not stop the page */
          }
          if (!page.alive) return;
          if (state.status === "done" || state.status === "error") {
            ended[trends[i].dataset.trendId] = true;
            Life.refresh();
            return;
          }
          var line = trends[i].querySelector("[data-progress]");
          if (line && state.progress) line.textContent = state.progress;
        }
      } finally {
        asking = false;
      }
    }

    function watch() {
      if (poll === null && waiting().length) poll = page.every(round, POLL_MS);
    }

    watch();
    return {
      /* The page shows what the server has now: a trend that ended is no longer shown waiting (and is
         forgotten here, so its number can come again), and one asked for elsewhere may have come in. */
      update: function () {
        var shown = {};
        shownWaiting().forEach(function (el) {
          shown[el.dataset.trendId] = true;
        });
        Object.keys(ended).forEach(function (id) {
          if (!shown[id]) delete ended[id];
        });
        watch();
      },
    };
  }

  /* A page of parts. Each part has a showing of its own, so one can start again without the others.
     A part may return {stale(), update()}: what the page's update asks it (see the top of this file). */
  function pageOf(parts) {
    var root = null;
    var mounted = { on: false };
    var running = [];

    function start(part) {
      var page = showing(root, mounted);
      return { part: part, page: page, kept: part(page) || {} };
    }

    function leave() {
      mounted.on = false;
      running.splice(0).forEach(function (r) {
        r.page.end();
      });
      root = null;
    }

    function mount(main) {
      leave();
      root = main;
      mounted = { on: true };
      running = parts.map(start);
    }

    return {
      live: false, /* the trends shown are polled here (trendProgress) */
      mount: mount,
      unmount: leave,
      update: function (main) {
        if (main !== root) {
          mount(main); /* another <main> altogether */
          return;
        }
        running = running.map(function (r) {
          if (r.kept.stale && r.kept.stale()) {
            r.page.end();
            return start(r.part);
          }
          if (r.kept.update) r.kept.update();
          return r;
        });
      },
    };
  }

  Life.page("stocks_ticker", pageOf([trendForm, trendDelete, trendProgress]));
  Life.page("stocks_trend", pageOf([trendDelete, trendProgress]));
})();
