/* 설정 > 가족 (invite, cancel, remove: the admin) and 설정 > 계정 (my name, my password).

   The listeners sit on the page (root) and find a card's elements when something in it is pressed,
   so a card the shell drew again in place (Life.refresh, or by itself when the family's data
   changed) needs no binding again. One thing is kept while the page is shown: the invitation link
   just made, which no later answer of the server holds. */
(function () {
  "use strict";

  var Life = window.Life;

  var page = null;   /* the page's root while 설정 is shown: where the listeners sit */
  var madeLink = ""; /* the invitation link just made; shown until the page is left */

  /* The card's own error line, found when there is something to say. */
  function fail(inside, message) {
    var panel = inside.closest("[data-family-panel], [data-account-panel]");
    if (panel) Life.showError(panel.querySelector("[data-error]"), message);
  }

  /* One request with its button busy; when it went through, the page is shown again with what the
     server has now. That is asked for once the button is itself again, never while it is busy. */
  function sendThenRefresh(button, request, busyLabel) {
    var ok = false;
    Life.busy(button, async function () {
      try {
        await request();
        ok = true;
      } catch (e) {
        fail(button, e.message);
      }
    }, busyLabel).then(function () {
      if (ok) Life.refresh();
    });
  }

  /* ---- 가족: a new invitation and its link ---- */

  /* Puts the link just made (or nothing) into the card as it is now. While a link is up the box is
     marked is-editing: the shell does not draw the page again by itself, which could take the link
     away, and it cannot be made a second time. */
  function showLink() {
    var box = page && page.querySelector("[data-invite-result]");
    if (!box) return;
    var field = box.querySelector("[data-invite-url]");
    if (field.value !== madeLink) field.value = madeLink;
    box.hidden = !madeLink;
    box.classList.toggle("is-editing", !!madeLink);
  }

  function invite(form) {
    var name = form.querySelector("input[name=name]").value.trim();
    fail(form, "");
    Life.busy(form.querySelector("button[type=submit]"), async function () {
      try {
        var result = await Life.api("POST", "/api/family/invites", { name: name });
        madeLink = result.url;
        showLink(); /* before the button is free again: nothing is drawn again in between */
        form.reset();
        Life.toast("초대 링크를 만들었어요.");
      } catch (e) {
        fail(form, e.message);
      }
    }, "만드는 중…");
  }

  async function copyLink(button) {
    var field = button.closest("[data-invite-result]").querySelector("[data-invite-url]");
    try {
      await navigator.clipboard.writeText(field.value);
      Life.toast("복사했어요.");
    } catch (e) {
      field.select();
      Life.toast("길게 눌러 복사해 주세요.");
    }
  }

  /* ---- 가족: taking an invitation back, taking a member out ---- */

  function cancelInvite(button) {
    fail(button, "");
    sendThenRefresh(button, function () {
      return Life.api("POST", "/api/family/invites/" + button.dataset.inviteCancel + "/cancel");
    });
  }

  async function removeMember(button) {
    fail(button, "");
    var ok = await Life.confirm(button.dataset.name + "을(를) 가족에서 뺄까요? 로그인과 알림이 끊기고, 그 사람의 기록은 남아요.",
                                { ok: "빼기", danger: true });
    if (!ok) return;
    sendThenRefresh(button, function () {
      return Life.api("POST", "/api/family/members/" + button.dataset.memberRemove + "/remove");
    });
  }

  /* ---- 계정: my name, my password ---- */

  function rename(form) {
    fail(form, "");
    sendThenRefresh(form.querySelector("button[type=submit]"), function () {
      return Life.api("POST", "/api/family/me/name", { name: form.querySelector("input[name=name]").value });
    });
  }

  function changePassword(form) {
    var get = function (n) { return form.querySelector("input[name=" + n + "]").value; };
    fail(form, "");
    if (get("password") !== get("password2")) {
      fail(form, "두 번 적은 새 비밀번호가 달라요.");
      return;
    }
    Life.busy(form.querySelector("button[type=submit]"), async function () {
      try {
        await Life.api("POST", "/api/family/me/password", { current: get("current"), password: get("password") });
        form.reset();
        Life.toast("비밀번호를 바꿨어요.");
      } catch (e) {
        fail(form, e.message);
      }
    }, "바꾸는 중…");
  }

  /* ---- the page ---- */

  function onSubmit(event) {
    var form = event.target;
    var work = form.matches("[data-invite-form]") ? invite
      : form.matches("[data-name-form]") ? rename
      : form.matches("[data-password-form]") ? changePassword
      : null;
    if (!work) return; /* another card's form, or 로그아웃: sent as it is */
    event.preventDefault();
    work(form);
  }

  function onClick(event) {
    var copy = event.target.closest("[data-invite-copy]");
    var cancel = event.target.closest("[data-invite-cancel]");
    var remove = event.target.closest("[data-member-remove]");
    if (copy) copyLink(copy);
    else if (cancel) cancelInvite(cancel);
    else if (remove) removeMember(remove);
  }

  function unbind() {
    if (page) {
      page.removeEventListener("submit", onSubmit);
      page.removeEventListener("click", onClick);
    }
    page = null;
  }

  function bind(root) {
    unbind();
    page = root;
    root.addEventListener("submit", onSubmit);
    root.addEventListener("click", onClick);
  }

  Life.page("settings", {
    mount: function (root) {
      madeLink = "";
      bind(root);
    },
    /* Cards were drawn again in place. The listeners are on the page itself; a card drawn again
       comes without the link, so it is put back. */
    update: function (root) {
      if (root && root !== page) bind(root);
      showLink();
    },
    unmount: function () {
      unbind();
      madeLink = "";
    },
  });
})();
