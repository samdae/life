/* 주식칼럼 티커: suggest stocks as the name is typed, confirm the stock (and that it takes about
   3 minutes) before a trend is asked for, then poll while it is being made (life/apps/stocks/trend.py). */
(function () {
  "use strict";

  function label(item) {
    return item.name + " (" + item.code + (item.market ? " · " + item.market : "") + ")";
  }

  async function suggestions(text) {
    try {
      var got = await window.Life.api("GET", "/api/stocks/suggest?q=" + encodeURIComponent(text));
      return got.items || [];
    } catch (e) {
      return [];
    }
  }

  document.querySelectorAll("[data-trend-form]").forEach(function (form) {
    var input = form.querySelector("input[name=query]");
    var list = form.querySelector("[data-suggest]");
    var errorBox = form.querySelector("[data-error]");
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

    input.addEventListener("input", function () {
      if (picked && input.value.trim() !== picked.name) picked = null;
      clearTimeout(timer);
      var text = input.value.trim();
      if (!text) {
        close();
        return;
      }
      timer = setTimeout(async function () {
        var mine = ++asked;
        var found = await suggestions(text);
        if (mine !== asked || input.value.trim() !== text) return; /* a newer word is on its way */
        show(found);
      }, 220);
    });

    input.addEventListener("keydown", function (e) {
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

    input.addEventListener("blur", function () {
      setTimeout(close, 150);
    });

    form.addEventListener("submit", async function (event) {
      event.preventDefault();
      clearTimeout(timer);
      close();
      var text = input.value.trim();
      window.Life.showError(errorBox, "");
      if (!text) {
        window.Life.showError(errorBox, "종목 이름이나 티커를 입력해 주세요.");
        return;
      }
      var stock = picked && picked.name === text ? picked : null;
      if (!stock) {
        var found = await suggestions(text);
        var low = text.toLowerCase();
        stock =
          found.find(function (x) {
            return x.name.toLowerCase() === low || x.code.toLowerCase() === low;
          }) || found[0] || null;
      }
      var wait = "최근 30일 SNS·뉴스와 관련 컬럼을 모아 정리하는 데 3분쯤 걸려요.\n확인을 누르면 시작하고, 취소하면 찾지 않아요.";
      var ok = await window.LifeUI.confirm(
        stock ? label(stock) + "\n\n" + wait : "‘" + text + "’에 맞는 종목을 찾지 못했어요. 적은 그대로 찾아볼게요.\n\n" + wait,
        { title: stock ? "이 종목이 맞아요?" : "이대로 찾을까요?", ok: "확인", cancel: "취소" }
      );
      if (!ok) return;
      var body = stock ? { query: text, code: stock.code, name: stock.name } : { query: text };
      var button = form.querySelector("button[type=submit]");
      window.Life.busy(
        button,
        async function () {
          try {
            var made = await window.Life.api("POST", "/api/stocks/trends", body);
            location.assign(made.url);
          } catch (e) {
            window.Life.showError(errorBox, e.message);
          }
        },
        "보내는 중…"
      );
    });
  });

  /* 찾아본 종목 지우기 (a running one stops before its model call) */
  document.querySelectorAll("[data-trend-delete]").forEach(function (button) {
    button.addEventListener("click", async function () {
      var row = button.closest("[data-trend]");
      var running = row && (row.dataset.status === "queued" || row.dataset.status === "running");
      if (!running) {
        var page = document.querySelector('[data-trend][data-trend-id="' + button.dataset.trendDelete + '"]');
        running = page && (page.dataset.status === "queued" || page.dataset.status === "running");
      }
      var ok = await window.LifeUI.confirm(
        "‘" + button.dataset.trendName + "’ 동향을 지울까요? 되돌릴 수 없어요." +
          (running ? "\n아직 정리 중이라 지우면 정리도 멈춰요." : ""),
        { title: "찾아본 종목 지우기", ok: "지우기", cancel: "취소", danger: true }
      );
      if (!ok) return;
      var errorBox = document.querySelector("[data-trend-delete-error]");
      window.Life.showError(errorBox, "");
      window.Life.busy(
        button,
        async function () {
          try {
            await window.Life.api("POST", "/api/stocks/trends/" + encodeURIComponent(button.dataset.trendDelete) + "/delete");
          } catch (e) {
            window.Life.showError(errorBox, e.message);
            return;
          }
          if (button.dataset.after) location.assign(button.dataset.after);
          else location.reload();
        },
        "지우는 중…"
      );
    });
  });

  var waiting = Array.prototype.slice.call(
    document.querySelectorAll('[data-trend][data-status="queued"], [data-trend][data-status="running"]')
  );
  if (!waiting.length) return;
  var poll = setInterval(async function () {
    for (var i = 0; i < waiting.length; i++) {
      try {
        var state = await window.Life.api("GET", "/api/stocks/trends/" + encodeURIComponent(waiting[i].dataset.trendId));
        if (state.status === "done" || state.status === "error") {
          clearInterval(poll);
          location.reload();
          return;
        }
        var line = waiting[i].querySelector("[data-progress]");
        if (line && state.progress) line.textContent = state.progress;
      } catch (e) {
        /* keep polling; a short network gap should not stop the page */
      }
    }
  }, 3000);
})();
