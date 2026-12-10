/* 설정: the sections this domain owns (화면 테마, 알림). Every other section's script comes with the
   domain that brings the section (registry.add_settings_section(..., script=...)). */
(function () {
  "use strict";

  var Life = window.Life;

  /* ---- theme: applied here at once, saved for every device ---- */
  var EDGE_TOP = { light: "#f4eeec", dark: "#17141f" }; /* --edge-top in life-ui.css */
  function applyTheme(value) {
    var root = document.documentElement;
    if (value === "light" || value === "dark") root.setAttribute("data-theme", value);
    else root.removeAttribute("data-theme");
    var scheme = document.querySelector('meta[name="color-scheme"]');
    if (scheme) scheme.setAttribute("content", value === "system" ? "light dark" : value);
    document.querySelectorAll('meta[name="theme-color"]').forEach(function (m) { m.remove(); });
    var modes = value === "system" ? ["light", "dark"] : [value];
    modes.forEach(function (mode) {
      var meta = document.createElement("meta");
      meta.name = "theme-color";
      meta.content = EDGE_TOP[mode];
      if (value === "system") meta.media = "(prefers-color-scheme: " + mode + ")";
      document.head.append(meta);
    });
  }

  function mountTheme(root) {
    var themePanel = root.querySelector("[data-theme-panel]");
    if (!themePanel) return;
    themePanel.addEventListener("change", async function (event) {
      var radio = event.target.closest("input[name=theme]");
      if (!radio) return;
      var themeError = themePanel.querySelector("[data-error]");
      Life.showError(themeError, "");
      applyTheme(radio.value);
      try {
        await Life.api("POST", "/api/prefs/theme", { value: radio.value });
      } catch (e) {
        Life.showError(themeError, e.message);
      }
    });
  }

  /* ---- push ---- */
  function mountPush(root) {
    var panel = root.querySelector("[data-push-panel]");
    if (!panel) return;
    var status = panel.querySelector("[data-push-status]");
    var on = panel.querySelector("[data-push-on]");
    var off = panel.querySelector("[data-push-off]");
    var test = panel.querySelector("[data-push-test]");
    var errorBox = panel.querySelector("[data-error]");

    var render = async function () {
      if (!Life.push.supported()) {
        status.textContent = "이 브라우저에서는 알림을 쓸 수 없어요.";
        on.hidden = off.hidden = test.hidden = true;
        return;
      }
      if (Notification.permission === "denied") {
        status.textContent = "알림이 차단되어 있어요. 브라우저나 기기 설정에서 허용해 주세요.";
        on.hidden = off.hidden = test.hidden = true;
        return;
      }
      var subscription = null;
      try {
        subscription = await Life.push.current();
      } catch (e) {
        subscription = null;
      }
      var enabled = !!subscription && Notification.permission === "granted";
      status.textContent = enabled ? "이 기기에서 알림이 켜져 있어요." : "이 기기에서 알림이 꺼져 있어요.";
      on.hidden = enabled;
      off.hidden = !enabled;
      test.hidden = !enabled;
    };

    on.addEventListener("click", function () {
      Life.showError(errorBox, "");
      Life.busy(on, async function () {
        try {
          await Life.push.subscribe();
        } catch (e) {
          Life.showError(errorBox, e.message);
        }
        await render();
      }, "켜는 중…");
    });
    off.addEventListener("click", function () {
      Life.showError(errorBox, "");
      Life.busy(off, async function () {
        try {
          await Life.push.unsubscribe();
        } catch (e) {
          Life.showError(errorBox, e.message);
        }
        await render();
      });
    });
    test.addEventListener("click", function () {
      Life.showError(errorBox, "");
      Life.busy(test, async function () {
        try {
          var result = await Life.api("POST", "/api/push/test");
          if (result.sent) Life.toast("테스트 알림을 보냈어요.");
          else if (result.removed) Life.showError(errorBox, "만료된 구독을 지웠어요. 알림을 다시 켜 주세요.");
          else if (result.failed) Life.showError(errorBox, "알림을 보내지 못했어요. 잠시 뒤에 다시 시도하세요.");
          else Life.showError(errorBox, "등록된 기기가 없어요. 알림을 먼저 켜 주세요.");
        } catch (e) {
          Life.showError(errorBox, e.message);
        }
        await render();
      }, "보내는 중…");
    });
    render();
  }

  Life.page("settings", {
    mount: function (root) {
      mountTheme(root);
      mountPush(root);
    },
  });
})();
