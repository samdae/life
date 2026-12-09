/* UI 모음 (/settings/ui): makes the demo parts move. The theme switch here only previews; the saved
   choice is 설정 → 화면 테마. */
(function () {
  "use strict";

  var UI = window.LifeUI;
  if (!UI) return;
  var root = document.documentElement;
  var saved = root.getAttribute("data-theme");

  function demo(name) {
    return document.querySelector('[data-demo="' + name + '"]');
  }
  function on(name, fn) {
    var el = demo(name);
    if (el) el.addEventListener("click", fn);
  }

  /* ---- preview theme ---- */
  var bar = document.querySelector("[data-gallery-theme]");
  if (bar) {
    bar.addEventListener("change", function (event) {
      var value = event.target.value;
      if (value) root.setAttribute("data-theme", value);
      else if (saved) root.setAttribute("data-theme", saved);
      else root.removeAttribute("data-theme");
    });
  }

  /* ---- buttons, chips, tabs ---- */
  on("busy", function (event) {
    var button = event.currentTarget;
    window.Life.busy(button, function () {
      return new Promise(function (resolve) { setTimeout(resolve, 1500); });
    }, "기다리는 중…");
  });
  var chips = demo("chips");
  if (chips) {
    chips.addEventListener("click", function (event) {
      var chip = event.target.closest(".chip");
      if (!chip) return;
      chips.querySelectorAll(".chip").forEach(function (c) { c.setAttribute("aria-pressed", c === chip ? "true" : "false"); });
    });
  }
  var tabs = demo("subtabs");
  if (tabs) {
    tabs.addEventListener("click", function (event) {
      var tab = event.target.closest(".subtab");
      if (!tab) return;
      tabs.querySelectorAll(".subtab").forEach(function (t) {
        t.classList.toggle("is-active", t === tab);
        t.setAttribute("aria-selected", t === tab ? "true" : "false");
      });
    });
  }

  /* ---- numbers ---- */
  document.querySelectorAll("[data-demo-ring]").forEach(function (slot) {
    slot.replaceWith(UI.ring(+slot.getAttribute("data-demo-ring")));
  });
  var bars = demo("bars");
  if (bars) {
    UI.barChart(bars, [
      { label: "예식", value: 1200 }, { label: "스드메", value: 450 }, { label: "혼수", value: 800 },
      { label: "여행", value: 600 }, { label: "예물", value: 300 },
    ], { format: function (v) { return v + "만"; }, label: "항목별 예산" });
  }
  var range = document.getElementById("ui-range");
  var rangeOut = demo("range-out");
  if (range && rangeOut) range.addEventListener("input", function () { rangeOut.textContent = range.value; });

  /* ---- calendar ---- */
  var month = demo("month");
  var monthOut = demo("month-out");
  if (month) {
    var today = UI.today();
    var base = today.slice(0, 8);
    var marks = {};
    marks[base + "03"] = "가봉";
    marks[base + "10"] = "드레스 피팅";
    marks[base + "17"] = "청첩장";
    marks[base + "24"] = "리허설";
    UI.monthView(month, {
      marks: marks,
      onSelect: function (date) {
        monthOut.textContent = UI.formatDate(date) + (marks[date] ? " · " + marks[date] : " · 일정 없음");
      },
    });
  }

  /* ---- layers and pickers ---- */
  var pickOut = demo("pick-out");
  function show(label, value) {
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
    UI.confirm("이대로 진행할까요?", { title: "확인" }).then(function (ok) { show("확인 창", ok ? "확인" : "취소"); });
  });
  on("confirm-danger", function () {
    UI.confirm("이 기록을 지울까요? 되돌릴 수 없어요.", { ok: "지우기", danger: true }).then(function (ok) {
      show("지우기 확인", ok ? "지움" : "취소");
    });
  });
  on("alert", function () {
    UI.alert("알림 권한은 휴대폰 설정에서 바꿀 수 있어요.", { title: "안내" }).then(function () { show("안내 창", "확인"); });
  });
  on("toast", function () {
    UI.toast("저장했어요.");
  });
  on("toast-action", function () {
    UI.toast("기록을 지웠어요.", { action: "되돌리기", onAction: function () { UI.toast("되돌렸어요."); } });
  });
  on("pick-date", function () {
    UI.pickDate({ title: "날짜 고르기", clearable: true }).then(function (v) { show("날짜", v); });
  });
  on("pick-month", function () {
    UI.pickMonth({ title: "달 고르기" }).then(function (v) { show("달", v); });
  });
  on("pick-time", function () {
    UI.pickTime({ title: "시각 고르기", value: "14:00" }).then(function (v) { show("시각", v); });
  });
  on("pick-option", function () {
    UI.pickOption({
      title: "지역",
      options: ["서울", "부산", "대구", "인천", "광주", "대전", "울산", "세종", "경기", "강원", "충북", "충남", "전북", "전남", "경북", "경남", "제주"]
        .map(function (n) { return { value: n, label: n }; }),
    }).then(function (v) { show("목록", v); });
  });
})();
