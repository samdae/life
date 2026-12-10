/* Settings page: push subscription and manual runs. */
(function () {
  "use strict";

  var Life = window.Life;

  /* ---- first screen ---- */
  var homePanel = document.querySelector("[data-home-panel]");
  if (homePanel) {
    homePanel.addEventListener("change", async function (event) {
      var radio = event.target.closest("input[name=home_screen]");
      if (!radio) return;
      var homeError = homePanel.querySelector("[data-error]");
      Life.showError(homeError, "");
      try {
        await Life.api("POST", "/api/prefs/home", { value: radio.value });
        Life.toast(radio.value === "briefing" ? "이제 브리핑이 먼저 열려요." : "이제 홈이 먼저 열려요.");
      } catch (e) {
        Life.showError(homeError, e.message);
      }
    });
  }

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
  var themePanel = document.querySelector("[data-theme-panel]");
  if (themePanel) {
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

  /* ---- 비서: how often and what it brings ---- */
  var nudgePanel = document.querySelector("[data-nudge-panel]");
  if (nudgePanel) {
    nudgePanel.addEventListener("change", async function (event) {
      var input = event.target.closest("input[name=nudge_level], input[name=nudge_kind]");
      if (!input) return;
      var box = nudgePanel.querySelector("[data-error]");
      Life.showError(box, "");
      var body = input.name === "nudge_level" ? { level: input.value } : {
        kinds: Array.prototype.map.call(nudgePanel.querySelectorAll("input[name=nudge_kind]:checked"),
          function (c) { return c.value; })
      };
      try {
        await Life.api("POST", "/api/prefs/nudge", body);
        Life.toast(input.name === "nudge_level" && input.value === "off" ? "비서가 먼저 말 걸지 않을게요." : "바꿨어요.");
      } catch (e) {
        Life.showError(box, e.message);
      }
    });
  }

  /* ---- push ---- */
  var panel = document.querySelector("[data-push-panel]");
  if (panel) {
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

  /* ---- family: invite, cancel, remove (the admin) ---- */
  var familyPanel = document.querySelector("[data-family-panel]");
  if (familyPanel) {
    var familyError = familyPanel.querySelector("[data-error]");
    var inviteForm = familyPanel.querySelector("[data-invite-form]");
    var inviteResult = familyPanel.querySelector("[data-invite-result]");
    if (inviteForm) {
      inviteForm.addEventListener("submit", function (event) {
        event.preventDefault();
        Life.showError(familyError, "");
        var button = inviteForm.querySelector("button[type=submit]");
        var name = inviteForm.querySelector("input[name=name]").value.trim();
        Life.busy(button, async function () {
          try {
            var result = await Life.api("POST", "/api/family/invites", { name: name });
            inviteResult.querySelector("[data-invite-url]").value = result.url;
            inviteResult.hidden = false;
            inviteForm.reset();
            Life.toast("초대 링크를 만들었어요.");
          } catch (e) {
            Life.showError(familyError, e.message);
          }
        }, "만드는 중…");
      });
      inviteResult.querySelector("[data-invite-copy]").addEventListener("click", async function () {
        var field = inviteResult.querySelector("[data-invite-url]");
        try {
          await navigator.clipboard.writeText(field.value);
          Life.toast("복사했어요.");
        } catch (e) {
          field.select();
          Life.toast("길게 눌러 복사해 주세요.");
        }
      });
    }
    familyPanel.addEventListener("click", async function (event) {
      var cancel = event.target.closest("[data-invite-cancel]");
      var remove = event.target.closest("[data-member-remove]");
      if (!cancel && !remove) return;
      Life.showError(familyError, "");
      if (cancel) {
        Life.busy(cancel, async function () {
          try {
            await Life.api("POST", "/api/family/invites/" + cancel.dataset.inviteCancel + "/cancel");
            location.reload();
          } catch (e) {
            Life.showError(familyError, e.message);
          }
        });
        return;
      }
      var ok = await Life.confirm(remove.dataset.name + "을(를) 가족에서 뺄까요? 로그인과 알림이 끊기고, 그 사람의 기록은 남아요.",
                                  { ok: "빼기", danger: true });
      if (!ok) return;
      Life.busy(remove, async function () {
        try {
          await Life.api("POST", "/api/family/members/" + remove.dataset.memberRemove + "/remove");
          location.reload();
        } catch (e) {
          Life.showError(familyError, e.message);
        }
      });
    });
  }

  /* ---- account: my name, my password ---- */
  var accountPanel = document.querySelector("[data-account-panel]");
  if (accountPanel) {
    var accountError = accountPanel.querySelector("[data-error]");
    var nameForm = accountPanel.querySelector("[data-name-form]");
    nameForm.addEventListener("submit", function (event) {
      event.preventDefault();
      Life.showError(accountError, "");
      var button = nameForm.querySelector("button[type=submit]");
      Life.busy(button, async function () {
        try {
          await Life.api("POST", "/api/family/me/name", { name: nameForm.querySelector("input[name=name]").value });
          location.reload();
        } catch (e) {
          Life.showError(accountError, e.message);
        }
      });
    });
    var passwordForm = accountPanel.querySelector("[data-password-form]");
    passwordForm.addEventListener("submit", function (event) {
      event.preventDefault();
      Life.showError(accountError, "");
      var get = function (n) { return passwordForm.querySelector("input[name=" + n + "]").value; };
      if (get("password") !== get("password2")) {
        Life.showError(accountError, "두 번 적은 새 비밀번호가 달라요.");
        return;
      }
      var button = passwordForm.querySelector("button[type=submit]");
      Life.busy(button, async function () {
        try {
          await Life.api("POST", "/api/family/me/password", { current: get("current"), password: get("password") });
          passwordForm.reset();
          Life.toast("비밀번호를 바꿨어요.");
        } catch (e) {
          Life.showError(accountError, e.message);
        }
      }, "바꾸는 중…");
    });
  }

  /* ---- deleted apps: back to the archive, or gone for good once the name is typed ---- */
  document.querySelectorAll("[data-app-restore]").forEach(function (button) {
    button.addEventListener("click", function () {
      var panel = button.closest("[data-app-panel]");
      var errorBox = panel.querySelector("[data-error]");
      Life.showError(errorBox, "");
      Life.busy(button, async function () {
        try {
          await Life.api("POST", "/api/apps/" + encodeURIComponent(panel.dataset.appId) + "/restore");
        } catch (e) {
          Life.showError(errorBox, e.message);
          return;
        }
        location.reload();
      }, "되살리는 중…");
    });
  });
  document.querySelectorAll("[data-app-purge]").forEach(function (form) {
    var input = form.querySelector("[data-delete-name]");
    var button = form.querySelector("button[type=submit]");
    var errorBox = form.closest("[data-app-panel]").querySelector("[data-error]");
    input.addEventListener("input", function () {
      button.disabled = input.value.trim() !== form.dataset.appName;
    });
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      if (input.value.trim() !== form.dataset.appName) return;
      Life.showError(errorBox, "");
      Life.busy(button, async function () {
        try {
          await Life.api("POST", "/api/apps/" + encodeURIComponent(form.dataset.appId) + "/purge",
                         { name: input.value.trim() });
        } catch (e) {
          Life.showError(errorBox, e.message);
          return;
        }
        location.reload();
      }, "지우는 중…");
    });
  });
})();
