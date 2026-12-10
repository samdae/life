/* 설정 > 가족 (invite, cancel, remove: the admin) and 설정 > 내 계정 (my name, my password). */
(function () {
  "use strict";

  var Life = window.Life;

  function mountFamily(root) {
    var familyPanel = root.querySelector("[data-family-panel]");
    if (!familyPanel) return;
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
            Life.refresh();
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
          Life.refresh();
        } catch (e) {
          Life.showError(familyError, e.message);
        }
      });
    });
  }

  function mountAccount(root) {
    var accountPanel = root.querySelector("[data-account-panel]");
    if (!accountPanel) return;
    var accountError = accountPanel.querySelector("[data-error]");
    var nameForm = accountPanel.querySelector("[data-name-form]");
    nameForm.addEventListener("submit", function (event) {
      event.preventDefault();
      Life.showError(accountError, "");
      var button = nameForm.querySelector("button[type=submit]");
      Life.busy(button, async function () {
        try {
          await Life.api("POST", "/api/family/me/name", { name: nameForm.querySelector("input[name=name]").value });
          Life.refresh();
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

  Life.page("settings", {
    mount: function (root) {
      mountFamily(root);
      mountAccount(root);
    },
  });
})();
