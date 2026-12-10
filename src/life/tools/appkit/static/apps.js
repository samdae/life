/* An app's pages.
   Life.page("app"): the basic screen (app.html). Its forms save, change and delete records, a profile
     link puts a total into the profile, an archived app is brought back or deleted.
   Life.page("app_screen"): the app's own screen in a frame (app_screen.html); appframe.js answers it.
   Both have the app bar's menu (_appbar.html): 보관하기, 되돌리기, 날짜 알림, 같이 쓰기, 자동 작업 · 계정,
   완전히 지우기.

   Every listener is on the page's root and finds its element when something happens, so a page that
   is refreshed in place needs nothing done (update), and nothing is kept from one showing to the next. */
(function () {
  "use strict";

  var Life = window.Life;
  var PANEL_BUTTONS = "[data-record-delete],[data-app-status],[data-app-undo],[data-app-link],[data-app-remind]," +
                      "[data-app-share],[data-app-code],[data-purge-open]";

  function apiOf(el) {
    return "/api/apps/" + encodeURIComponent(el.closest("[data-app-id]").dataset.appId);
  }

  /* One request of a button: busy while it runs, a refusal shown in the box. Resolves true when it worked,
     once the button is itself again: what follows (the page again, another page) comes after that. */
  function send(button, errorBox, url, body, busyLabel) {
    Life.showError(errorBox, "");
    return Life.busy(button, async function () {
      try {
        await Life.api("POST", url, body);
        return true;
      } catch (e) {
        Life.showError(errorBox, e.message);
        return false;
      }
    }, busyLabel);
  }

  function readField(el) {
    var type = el.dataset.type;
    if (type === "bool") {
      var picked = el.querySelector("input[type=radio]:checked");
      return picked ? picked.value === "true" : null;
    }
    var input = el.querySelector("input, select, textarea");
    var raw = input ? input.value.trim() : "";
    if (!raw) return null;
    if (type === "number" || type === "money") {
      var n = Number(raw.replace(/,/g, ""));
      return isNaN(n) ? raw : n;
    }
    return raw;
  }

  /* ---- the basic screen: one form per collection (add, edit, or the one record of a single) ---- */
  async function saveRecord(form) {
    var single = form.hasAttribute("data-single");
    var values = {};
    form.querySelectorAll("[data-rec-field]").forEach(function (el) {
      var v = readField(el);
      if (v !== null || single) values[el.dataset.key] = v; /* a single sends null to empty a field */
    });
    var appId = encodeURIComponent(form.dataset.appId);
    var collection = form.dataset.collection;
    var url = "/api/apps/" + appId + "/records";
    var body = { collection: collection, values: values };
    if (single) {
      url = "/api/apps/" + appId + "/single/" + encodeURIComponent(collection);
      body = { values: values };
    } else if (form.dataset.recordId) {
      url += "/" + encodeURIComponent(form.dataset.recordId);
      body = { values: values };
    }
    var button = form.querySelector("button[type=submit]");
    if (await send(button, form.querySelector("[data-error]"), url, body, "저장하는 중…")) {
      Life.go("/apps/" + appId + "?view=basic");
    }
  }

  /* ---- an archived app: delete it (its records stay for the chat; settings can restore or purge) ---- */
  async function deleteApp(button) {
    if (!(await Life.confirm("이 앱을 지울까요? 기록은 남아서 채팅에서 찾을 수 있고, 설정 > 지운 앱에서 되살릴 수 있어요.",
                             { ok: "지우기", danger: true }))) return;
    var box = button.closest("[data-app-delete]");
    if (await send(button, box.querySelector("[data-error]"), apiOf(box) + "/delete", undefined, "지우는 중…")) {
      Life.go("/apps");
    }
  }

  /* ---- a panel ([data-app-panel]: the menu, a notice, a list of records): one call, then the page again ---- */
  async function panelCall(panel, button, url, body, confirmText, confirmOpts) {
    if (confirmText && !(await Life.confirm(confirmText, confirmOpts))) return;
    if (!(await send(button, panel.querySelector("[data-error]"), url, body))) return;
    if (panel.tagName === "DETAILS") panel.open = false; /* the menu: done, so it closes */
    Life.refresh();
  }

  function panelClick(panel, button) {
    var base = apiOf(button);
    if (button.hasAttribute("data-record-delete")) {
      panelCall(panel, button, base + "/records/" + encodeURIComponent(button.dataset.recordDelete) + "/delete",
                undefined, "이 기록을 지울까요? 되돌릴 수 없어요.", { ok: "지우기", danger: true });
    } else if (button.hasAttribute("data-app-status")) {
      var status = button.dataset.appStatus;
      panelCall(panel, button, base + "/status", { status: status },
                status === "archived" ? "이 앱을 보관할까요? 기록은 그대로 남고 설정에서 되살릴 수 있어요." : null);
    } else if (button.hasAttribute("data-app-undo")) {
      panelCall(panel, button, base + "/undo", undefined, "바로 전 설계로 되돌릴까요?");
    } else if (button.hasAttribute("data-app-remind")) {
      panelCall(panel, button, base + "/remind", { on: button.dataset.appRemind === "true" }, null);
    } else if (button.hasAttribute("data-app-share")) {
      var share = button.dataset.appShare === "true";
      panelCall(panel, button, base + "/share", { shared: share },
                share ? "가족 모두가 이 앱과 기록을 보고 쓸 수 있게 할까요?"
                      : "나만 보게 할까요? 가족이 적은 기록도 그대로 남지만 가족에게는 앱이 안 보여요.");
    } else if (button.hasAttribute("data-app-link")) {
      panelCall(panel, button, base + "/links/" + encodeURIComponent(button.dataset.appLink), undefined, null);
    } else if (button.hasAttribute("data-app-code")) {
      panel.open = false; /* the menu closes under the sheet */
      openCodeSheet(encodeURIComponent(panel.dataset.appId), button.dataset.appName)
        .catch(function (e) { Life.toast(e.message || "불러오지 못했어요."); });
    } else {
      panel.open = false;
      openPurgeSheet(panel);
    }
  }

  /* ---- 자동 작업 · 계정: the app's jobs (last run, run now) and the member's accounts ---- */
  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined && text !== null) n.textContent = text;
    return n;
  }
  function ago(iso) {
    if (!iso) return "";
    var s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
    if (s < 60) return "방금";
    if (s < 3600) return Math.floor(s / 60) + "분 전";
    if (s < 86400) return Math.floor(s / 3600) + "시간 전";
    return Math.floor(s / 86400) + "일 전";
  }
  var ACCOUNT_LABELS = { id: "아이디", password: "비밀번호", email: "이메일", token: "토큰", phone: "전화번호" };

  /* An account was saved or deleted: the sheet closes (and its step back in the history is done), then
     the page is shown again. A page opened for its accounts (/apps/<id>#accounts) gets the sheet back
     instead, with what is saved now. */
  function accountsChanged(sheet, appId, name) {
    sheet.close(true);
    sheet.closed.then(function () {
      if (location.hash === "#accounts") openCodeSheet(appId, name).catch(function () {});
      else Life.refresh();
    });
  }

  function accountForm(appId, account, after) {
    var body = el("div", "stack");
    var inputs = {};
    account.fields.forEach(function (f) {
      var label = el("label", "label", ACCOUNT_LABELS[f] || f);
      var input = el("input");
      input.type = f === "password" ? "password" : "text";
      input.autocomplete = f === "password" ? "current-password" : "username";
      input.id = "acc-" + account.key + "-" + f;
      label.htmlFor = input.id;
      inputs[f] = input;
      body.append(label, input);
    });
    body.append(el("p", "hint", "이 값은 life 서버에만 저장되고, 화면·채팅·AI에는 보이지 않아요."));
    var error = el("p", "error");
    error.hidden = true;
    body.append(error);
    LifeUI.sheet({
      title: account.label, body: body,
      actions: [{ label: "취소" }, { label: "저장", kind: "btn-primary", onClick: function (sheet) {
        var values = {};
        Object.keys(inputs).forEach(function (k) { values[k] = inputs[k].value; });
        Life.api("POST", "/api/apps/" + appId + "/accounts/" + encodeURIComponent(account.key), { values: values })
          .then(function () {
            sheet.close(true);
            Life.toast("계정을 저장했어요.");
            if (after) sheet.closed.then(after);
          })
          .catch(function (e) { error.hidden = false; error.textContent = e.message; });
        return false;
      } }],
    });
  }

  async function openCodeSheet(appId, name) {
    var jobs = (await Life.api("GET", "/api/apps/" + appId + "/jobs")).jobs;
    var accounts = (await Life.api("GET", "/api/apps/" + appId + "/accounts")).accounts;
    var body = el("div", "stack code-sheet");
    var sheet;
    if (jobs.length) {
      body.append(el("h3", "label", "자동 작업"));
      var list = el("ul", "list-plain");
      jobs.forEach(function (job) {
        var li = el("li", "code-row");
        var text = el("div", "code-row-text");
        text.append(el("strong", null, job.label));
        var meta = job.every_label + (job.when ? " · " + job.when : "");
        if (job.last && job.last.finished_at) {
          meta += " · " + ago(job.last.finished_at) + (job.last.ok ? " 성공" : " 실패");
        } else if (job.last) {
          meta += " · 도는 중";
        } else {
          meta += " · 아직 안 돌았어요";
        }
        text.append(el("span", "meta-text", meta));
        if (job.stopped) text.append(el("span", "error-text", "세 번 이어서 실패해 멈췄어요: " + (job.last.error || "")));
        else if (job.last && job.last.ok === false) text.append(el("span", "error-text", job.last.error || ""));
        var run = el("button", "btn btn-sm", "지금 실행");
        run.type = "button";
        run.addEventListener("click", function () {
          Life.busy(run, async function () {
            var r = await Life.api("POST", "/api/apps/" + appId + "/jobs/" + encodeURIComponent(job.key) + "/run");
            Life.toast(r.ok ? "실행했어요." : "실패했어요: " + (r.error || ""));
          }, "실행하는 중…").catch(function (e) { Life.toast(e.message || "실행하지 못했어요."); }); /* refused: running already, not in use */
        });
        li.append(text, run);
        if (job.stopped || (job.last && job.last.ok === false)) {
          var fix = el("a", "btn btn-sm btn-quiet", "고치기");
          fix.href = "/chat?say=" + encodeURIComponent(name + " 앱 자동 작업 '" + job.label + "' 고쳐줘. 오류: " +
            ((job.last && job.last.error) || ""));
          li.append(fix);
        }
        list.append(li);
      });
      body.append(list);
    }
    if (accounts.length) {
      body.append(el("h3", "label", "계정"));
      var alist = el("ul", "list-plain");
      accounts.forEach(function (account) {
        var li = el("li", "code-row");
        var text = el("div", "code-row-text");
        text.append(el("strong", null, account.label), el("span", "meta-text", account.filled ? "넣었어요" : "아직 없어요"));
        var put = el("button", "btn btn-sm" + (account.filled ? "" : " btn-primary"), account.filled ? "바꾸기" : "넣기");
        put.type = "button";
        put.addEventListener("click", function () {
          accountForm(appId, account, function () { accountsChanged(sheet, appId, name); });
        });
        li.append(text, put);
        if (account.filled) {
          var del = el("button", "btn btn-sm btn-quiet", "지우기");
          del.type = "button";
          del.addEventListener("click", async function () {
            if (!(await LifeUI.confirm("저장한 계정 값을 지울까요?", { ok: "지우기", danger: true }))) return;
            try {
              await Life.api("POST", "/api/apps/" + appId + "/accounts/" + encodeURIComponent(account.key) + "/delete");
            } catch (e) {
              Life.toast(e.message || "지우지 못했어요.");
              return;
            }
            accountsChanged(sheet, appId, name);
          });
          li.append(del);
        }
        alist.append(li);
      });
      body.append(alist);
    }
    if (!jobs.length && !accounts.length) body.append(el("p", null, "이 앱은 화면에서 부르는 기능만 있어요."));
    sheet = LifeUI.sheet({ title: "자동 작업 · 계정", body: body });
  }

  /* ---- 완전히 지우기 (the one who made the app): its name is typed, then the app, its records, its code
     and the saved accounts go for good. The words of the sheet wait in the menu's <template>. ---- */
  function openPurgeSheet(panel) {
    var template = panel.querySelector("template[data-purge-sheet]");
    var name = template.dataset.appName;
    var form = template.content.firstElementChild.cloneNode(true);
    var input = form.querySelector("[data-delete-name]");
    var sheet = LifeUI.sheet({
      title: "완전히 지우기", body: form, initialFocus: input,
      actions: [{ label: "취소" },
                { label: "완전히 지우기", kind: "btn-danger", onClick: function () { purge(); return false; } }],
    });
    var confirm = sheet.foot.querySelector(".btn-danger");
    confirm.disabled = true;
    input.addEventListener("input", function () { confirm.disabled = input.value.trim() !== name; });
    form.addEventListener("submit", function (event) { event.preventDefault(); purge(); });

    async function purge() {
      if (confirm.disabled || input.value.trim() !== name) return;
      var url = apiOf(panel) + "/purge";
      var typed = { name: input.value.trim() };
      if (!(await send(confirm, form.querySelector("[data-error]"), url, typed, "지우는 중…"))) return;
      sheet.close(true);
      await sheet.closed;
      Life.toast("‘" + name + "’ 앱을 완전히 지웠어요.");
      Life.go("/apps");
    }
  }

  /* ---- both pages: one click listener and one submit listener on the root ---- */
  function mount(root) {
    root.addEventListener("click", function (event) {
      var button = event.target.closest(PANEL_BUTTONS);
      var panel = button ? button.closest("[data-app-panel]") : null;
      if (panel) {
        panelClick(panel, button);
        return;
      }
      var remove = event.target.closest("[data-app-delete-button]");
      if (remove) deleteApp(remove);
    });
    root.addEventListener("submit", function (event) {
      var form = event.target.closest("[data-record-form]");
      if (!form) return;
      event.preventDefault();
      saveRecord(form);
    });
    /* a new app with accounts to fill: the sheet opens by itself (/apps/<id>#accounts) */
    var codeButton = root.querySelector("[data-app-code]");
    if (codeButton && location.hash === "#accounts") {
      var menu = codeButton.closest("[data-app-panel]");
      openCodeSheet(encodeURIComponent(menu.dataset.appId), codeButton.dataset.appName).catch(function () {});
    }
  }

  Life.page("app", { mount: mount, update: function () {} });

  /* The frame's window.life calls are answered by appframe.js, loaded before this file. A refresh keeps
     the frame as it is; it is loaded again only when the app's screen or spec changed (data-version). */
  Life.page("app_screen", {
    mount: function (root) {
      mount(root);
      window.LifeFrame.mount(root);
    },
    update: function (root) { window.LifeFrame.mount(root); },
    unmount: function () { window.LifeFrame.unmount(); },
  });
})();
