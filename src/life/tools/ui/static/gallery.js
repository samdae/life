/* UI 모음 (/settings/ui, ui.html): makes the demo parts move. The theme switch here only previews; the
   saved choice is 설정 → 화면 테마. docs/impl/20-tools-ui.md

   A Life.page: the demos are found under root when the page is shown, and when it leaves the listeners
   and timers are taken away and the theme the page came with is put back. A sheet, dialog or toast a
   demo opened belongs to the kit and closes as everywhere else.

   Nothing on the page is the member's data, and what it shows is what the member did to the samples,
   so it is not live (the shell does not refresh it by itself). When the page is changed in place all
   the same (Life.refresh), update starts the showing again if an element it listens on, writes to or
   drew is no longer on the page. */
(function () {
  "use strict";

  var Life = window.Life;
  var UI = window.LifeUI;
  if (!UI) return;

  /* Returns what takes this showing away again. Its root is the page it was made for, and its intact()
     says whether that page still has every element the showing listens on, writes to or drew. */
  function show(root) {
    var html = document.documentElement;
    var saved = html.getAttribute("data-theme");
    var alive = true;
    var undo = [];
    var held = [];

    function demo(name) {
      return root.querySelector('[data-demo="' + name + '"]');
    }
    function hold(el) {
      if (el) held.push(el);
      return el;
    }
    function listen(el, type, fn) {
      if (!el) return;
      el.addEventListener(type, fn);
      hold(el);
      undo.push(function () {
        el.removeEventListener(type, fn);
      });
    }
    function on(name, fn) {
      listen(demo(name), "click", fn);
    }

    /* ---- preview theme ---- */
    function theme(value) {
      if (value) html.setAttribute("data-theme", value);
      else if (saved) html.setAttribute("data-theme", saved);
      else html.removeAttribute("data-theme");
    }
    var bar = root.querySelector("[data-gallery-theme]");
    listen(bar, "change", function (event) {
      theme(event.target.value);
    });
    undo.push(function () {
      theme(""); /* a preview ends with the page */
      var now = bar && bar.querySelector('input[name="preview_theme"][value=""]');
      if (now) now.checked = true;
    });

    /* ---- buttons, chips, tabs ---- */
    var waits = [];
    function wait(ms) {
      /* over after ms, or at once when the page leaves */
      return new Promise(function (resolve) {
        var entry = { timer: setTimeout(over, ms), over: over };
        function over() {
          var at = waits.indexOf(entry);
          if (at < 0) return;
          waits.splice(at, 1);
          clearTimeout(entry.timer);
          resolve();
        }
        waits.push(entry);
      });
    }
    undo.push(function () {
      waits.slice().forEach(function (entry) {
        entry.over();
      });
    });
    on("busy", function (event) {
      var button = event.currentTarget;
      Life.busy(button, function () {
        return wait(1500);
      }, "기다리는 중…");
    });
    var chips = demo("chips");
    listen(chips, "click", function (event) {
      var chip = event.target.closest(".chip");
      if (!chip) return;
      chips.querySelectorAll(".chip").forEach(function (c) { c.setAttribute("aria-pressed", c === chip ? "true" : "false"); });
    });
    var tabs = demo("subtabs");
    listen(tabs, "click", function (event) {
      var tab = event.target.closest(".subtab");
      if (!tab) return;
      tabs.querySelectorAll(".subtab").forEach(function (t) {
        t.classList.toggle("is-active", t === tab);
        t.setAttribute("aria-selected", t === tab ? "true" : "false");
      });
    });

    /* ---- numbers ---- */
    root.querySelectorAll("[data-demo-ring]").forEach(function (slot) {
      slot.replaceWith(hold(UI.ring(+slot.getAttribute("data-demo-ring"))));
    });
    var bars = demo("bars");
    if (bars) {
      hold(UI.barChart(bars, [
        { label: "예식", value: 1200 }, { label: "스드메", value: 450 }, { label: "혼수", value: 800 },
        { label: "여행", value: 600 }, { label: "예물", value: 300 },
      ], { format: function (v) { return v + "만"; }, label: "항목별 예산" }));
    }
    var range = root.querySelector("#ui-range");
    var rangeOut = hold(demo("range-out"));
    if (rangeOut) listen(range, "input", function () { rangeOut.textContent = range.value; });

    /* ---- calendar ---- */
    var month = demo("month");
    var monthOut = hold(demo("month-out"));
    if (month) {
      var today = UI.today();
      var base = today.slice(0, 8);
      var marks = {};
      marks[base + "03"] = "가봉";
      marks[base + "10"] = "드레스 피팅";
      marks[base + "17"] = "청첩장";
      marks[base + "24"] = "리허설";
      hold(UI.monthView(month, {
        marks: marks,
        onSelect: function (date) {
          monthOut.textContent = UI.formatDate(date) + (marks[date] ? " · " + marks[date] : " · 일정 없음");
        },
      }).el);
    }

    /* ---- layers and pickers ---- */
    var pickOut = hold(demo("pick-out"));
    function picked(label, value) {
      if (!alive) return; /* answered after the page left */
      pickOut.textContent = value === null ? label + ": 닫았어요" : label + ": " + (value === "" ? "(지움)" : value);
    }
    on("sheet", function () {
      var form = document.createElement("form");
      form.innerHTML =
        '<div class="field"><label class="label" for="sheet-title">할 일</label><input type="text" id="sheet-title" required placeholder="예: 청첩장 주문"></div>' +
        '<div class="field"><label class="label" for="sheet-date">날짜</label><input type="date" id="sheet-date"></div>' +
        '<div class="field"><label class="label" for="sheet-kind">분류</label><select id="sheet-kind"><option>예식</option><option>스드메</option><option>혼수</option></select></div>' +
        '<label class="set-row"><span class="set-row-text"><span class="set-row-main">알림 받기</span></span><input type="checkbox" class="switch" checked></label>' +
        '<p class="error" role="alert" hidden></p>';
      form.addEventListener("submit", function (event) { event.preventDefault(); });
      var sheet = UI.sheet({
        title: "할 일 넣기",
        body: form,
        actions: [
          { label: "취소" },
          {
            label: "저장", kind: "btn-primary",
            onClick: function (s) {
              var title = form.querySelector("#sheet-title");
              var error = form.querySelector(".error");
              if (!title.value.trim()) {
                error.textContent = "할 일을 적어 주세요.";
                error.hidden = false;
                title.focus();
                return false;
              }
              s.close(title.value.trim());
              return false;
            },
          },
        ],
      });
      sheet.closed.then(function (value) {
        if (value) UI.toast("‘" + value + "’ 넣었어요. (미리보기라 저장은 안 돼요)");
      });
    });
    on("confirm", function () {
      UI.confirm("이대로 진행할까요?", { title: "확인" }).then(function (ok) { picked("확인 창", ok ? "확인" : "취소"); });
    });
    on("confirm-danger", function () {
      UI.confirm("이 기록을 지울까요? 되돌릴 수 없어요.", { ok: "지우기", danger: true }).then(function (ok) {
        picked("지우기 확인", ok ? "지움" : "취소");
      });
    });
    on("alert", function () {
      UI.alert("알림 권한은 휴대폰 설정에서 바꿀 수 있어요.", { title: "안내" }).then(function () { picked("안내 창", "확인"); });
    });
    on("close-layers", function () {
      /* a dialog over a sheet, closed together as the shell closes what is open before it shows another page */
      UI.sheet({ title: "아래 시트", body: "조금 뒤에 위의 창과 함께 닫혀요." });
      UI.alert("두 창이 곧 함께 닫혀요.", { title: "위 창" });
      wait(1500).then(function () {
        return UI.closeLayers();
      }).then(function () {
        picked("겹친 창", "함께 닫았어요");
      });
    });
    on("toast", function () {
      UI.toast("저장했어요.");
    });
    on("toast-action", function () {
      UI.toast("기록을 지웠어요.", { action: "되돌리기", onAction: function () { UI.toast("되돌렸어요."); } });
    });
    on("pick-date", function () {
      UI.pickDate({ title: "날짜 고르기", clearable: true }).then(function (v) { picked("날짜", v); });
    });
    on("pick-month", function () {
      UI.pickMonth({ title: "달 고르기" }).then(function (v) { picked("달", v); });
    });
    on("pick-time", function () {
      UI.pickTime({ title: "시각 고르기", value: "14:00" }).then(function (v) { picked("시각", v); });
    });
    on("pick-option", function () {
      UI.pickOption({
        title: "지역",
        options: ["서울", "부산", "대구", "인천", "광주", "대전", "울산", "세종", "경기", "강원", "충북", "충남", "전북", "전남", "경북", "경남", "제주"]
          .map(function (n) { return { value: n, label: n }; }),
      }).then(function (v) { picked("목록", v); });
    });

    function end() {
      alive = false;
      undo.splice(0).forEach(function (stop) {
        stop();
      });
    }
    end.root = root;
    end.intact = function () {
      /* a ring's place without its ring is a sample the server sent again */
      return !root.querySelector("[data-demo-ring]") && held.every(function (el) {
        return root.contains(el);
      });
    };
    return end;
  }

  var leave = null;
  Life.page("ui", {
    live: false,
    mount: function (root) {
      if (leave) leave();
      leave = show(root);
    },
    unmount: function () {
      if (leave) leave();
      leave = null;
    },
    update: function (root) {
      if (leave && leave.root === root && leave.intact()) return;
      if (leave) leave();
      leave = show(root);
    },
  });
})();
