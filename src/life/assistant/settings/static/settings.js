/* 설정: the sections this domain owns (화면 테마, 알림, AI 모델). Every other section's script comes with the
   domain that brings the section (registry.add_settings_section(..., script=...)).

   The listeners sit on the page (root) and find a card's elements when something in it is pressed,
   so a card the shell drew again in place (Life.refresh, or by itself when the member's data
   changed) needs no binding again. One thing is kept while the page is shown: what the 알림 card
   says about this device, which the server does not know and a card drawn again does not show. */
(function () {
  "use strict";

  var Life = window.Life;

  var page = null;      /* the page's root while 설정 is shown: where the listeners sit */
  var pushState = null; /* this device's pushes: "none", "denied", "on" or "off"; null until known */

  /* ---- 화면 테마: saved for every device; the shell then brings the new look to the page ---- */
  async function chooseTheme(radio) {
    var box = radio.closest("[data-theme-panel]").querySelector("[data-error]");
    Life.showError(box, "");
    try {
      await Life.api("POST", "/api/prefs/theme", { value: radio.value });
    } catch (e) {
      Life.showError(box, e.message);
      return;
    }
    Life.refresh();
  }

  /* ---- 알림 ---- */
  var PUSH_SAYS = {
    none: "이 브라우저에서는 알림을 쓸 수 없어요.",
    denied: "알림이 차단되어 있어요. 브라우저나 기기 설정에서 허용해 주세요.",
    on: "이 기기에서 알림이 켜져 있어요.",
    off: "이 기기에서 알림이 꺼져 있어요.",
  };

  /* Puts what is known about this device into the card as it is now. */
  function showPush() {
    var panel = page && page.querySelector("[data-push-panel]");
    if (!panel || !pushState) return;
    var status = panel.querySelector("[data-push-status]");
    if (status.textContent !== PUSH_SAYS[pushState]) status.textContent = PUSH_SAYS[pushState];
    panel.querySelector("[data-push-on]").hidden = pushState !== "off";
    panel.querySelector("[data-push-off]").hidden = pushState !== "on";
    panel.querySelector("[data-push-test]").hidden = pushState !== "on";
  }

  /* Asks the browser whether this device gets pushes, then shows it. */
  async function readPush() {
    var state;
    if (!Life.push.supported()) {
      state = "none";
    } else if (Notification.permission === "denied") {
      state = "denied";
    } else {
      var subscription = null;
      try {
        subscription = await Life.push.current();
      } catch (e) {
        subscription = null;
      }
      state = subscription && Notification.permission === "granted" ? "on" : "off";
    }
    pushState = state;
    showPush();
  }

  function pushError(message) {
    var panel = page && page.querySelector("[data-push-panel]");
    if (panel) Life.showError(panel.querySelector("[data-error]"), message);
  }

  function turnOn(button) {
    pushError("");
    Life.busy(button, async function () {
      try {
        await Life.push.subscribe();
      } catch (e) {
        pushError(e.message);
      }
      await readPush();
    }, "켜는 중…");
  }

  function turnOff(button) {
    pushError("");
    Life.busy(button, async function () {
      try {
        await Life.push.unsubscribe();
      } catch (e) {
        pushError(e.message);
      }
      await readPush();
    });
  }

  function sendTest(button) {
    pushError("");
    Life.busy(button, async function () {
      try {
        var result = await Life.api("POST", "/api/push/test");
        if (result.sent) Life.toast("테스트 알림을 보냈어요.");
        else if (result.removed) pushError("만료된 구독을 지웠어요. 알림을 다시 켜 주세요.");
        else if (result.failed) pushError("알림을 보내지 못했어요. 잠시 뒤에 다시 시도하세요.");
        else pushError("등록된 기기가 없어요. 알림을 먼저 켜 주세요.");
      } catch (e) {
        pushError(e.message);
      }
      await readPush();
    }, "보내는 중…");
  }

  /* ---- AI 모델 (the admin): a row is saved as soon as something in it changes ---- */
  function modelsError(message) {
    var panel = page && page.querySelector("[data-models-panel]");
    if (panel) Life.showError(panel.querySelector("[data-error]"), message);
  }

  async function saveModels(body) {
    modelsError("");
    try {
      await Life.api("POST", "/api/settings/models", body);
    } catch (e) {
      modelsError(e.message);
      return;
    }
    Life.toast("바꿨어요.");
    Life.refresh(); /* the shares and roles of every row follow */
  }

  function modelRow(row) {
    var body = { provider: row.getAttribute("data-model-provider") };
    var on = row.querySelector("input[name=model_on]");
    var weight = row.querySelector("input[name=model_weight]");
    body.on = on.checked;
    if (weight.value !== "") body.weight = parseInt(weight.value, 10);
    ["high_model", "high_effort", "normal_model", "normal_effort"].forEach(function (name) {
      var field = row.querySelector("[name=" + name + "]");
      if (field) body[name] = field.value;
    });
    return body;
  }

  /* ---- the page ---- */

  function onChange(event) {
    var radio = event.target.closest("input[name=theme]");
    if (radio && radio.closest("[data-theme-panel]")) chooseTheme(radio);
    var row = event.target.closest("[data-model-provider]");
    if (row && row.closest("[data-models-panel]")) saveModels(modelRow(row));
  }

  function onClick(event) {
    var even = event.target.closest("[data-models-even]");
    if (even) {
      saveModels({ even: true });
      return;
    }
    var button = event.target.closest("[data-push-on], [data-push-off], [data-push-test]");
    if (!button) return;
    if (button.matches("[data-push-on]")) turnOn(button);
    else if (button.matches("[data-push-off]")) turnOff(button);
    else sendTest(button);
  }

  function unbind() {
    if (page) {
      page.removeEventListener("change", onChange);
      page.removeEventListener("click", onClick);
    }
    page = null;
  }

  function bind(root) {
    unbind();
    page = root;
    root.addEventListener("change", onChange);
    root.addEventListener("click", onClick);
  }

  Life.page("settings", {
    mount: function (root) {
      pushState = null;
      bind(root);
      if (root.querySelector("[data-push-panel]")) readPush();
    },
    /* Cards were drawn again in place. The listeners are on the page itself; a 알림 card drawn
       again says "상태를 확인하는 중이에요." until it is told what is known. */
    update: function (root) {
      if (root && root !== page) bind(root);
      showPush();
    },
    unmount: function () {
      unbind();
      pushState = null;
    },
  });
})();
