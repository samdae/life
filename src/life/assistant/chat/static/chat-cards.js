/* The chat page, the cards under a reply: the questions asked before an app is made, the 기획서
   (만들기), and the proposals of a turn with their ticks (적용; 만들기 취소 for a proposed app). A
   part of the page "chat" (chat.js is the conversation). Nothing is kept between showings: the
   listeners sit on root and come off when the page leaves; a card is looked up when it is used, so
   the page can be redrawn in place under them. */
(function () {
  "use strict";

  var Life = window.Life;

  /* What a card's ticks ask for: the body of POST /api/chat/<turn>/apply. `unnamed` is the box of a
     ticked action that wants its name typed, when the name is not there. */
  function ticked(card) {
    var body = { fields: [], questions: [], records: [], actions: [], build: card.hasAttribute("data-build"),
                 seed: false, finish: false };
    var unnamed = null;
    card.querySelectorAll("input[type=checkbox]:checked").forEach(function (box) {
      var kind = box.dataset.kind;
      if (kind === "field") body.fields.push(box.value);
      else if (kind === "question") body.questions.push(Number(box.value));
      else if (kind === "record") body.records.push(Number(box.value));
      else if (kind === "seed") body.seed = true;
      else if (kind === "finish") body.finish = true;
      else if (kind === "action") { /* an action card (life.core.actions) by its place in the reply */
        var pick = { index: Number(box.value) };
        var typed = card.querySelector('[data-action-typed="' + box.value + '"]');
        if (typed) {
          pick.typed = typed.value.trim();
          if (pick.typed !== typed.dataset.typeName) unnamed = unnamed || typed;
        }
        body.actions.push(pick);
      }
    });
    var sharedBox = card.querySelector("input[data-kind=shared]");
    if (sharedBox) body.shared = sharedBox.checked;
    return { body: body, unnamed: unnamed };
  }

  /* The questions asked before an app is made go back as one message: the request, then a line
     for each answer. */
  function clarifyText(card) {
    var lines = [card.dataset.request];
    card.querySelectorAll("[data-q]").forEach(function (q) {
      var answers = [];
      if (q.dataset.kind === "text") {
        var box = q.querySelector("[data-q-text]");
        if (box && box.value.trim()) answers.push(box.value.trim());
      } else {
        q.querySelectorAll("input:checked").forEach(function (option) { answers.push(option.value); });
      }
      lines.push("- " + q.dataset.text + " " + (answers.length ? answers.join(", ") : "(넘김)"));
    });
    var extra = card.querySelector("[data-extra]");
    if (extra && extra.value.trim()) lines.push("- 더 바라는 것: " + extra.value.trim());
    return lines.join("\n").slice(0, 2000);
  }

  /* One showing of the page. Returns what ends it. */
  function show(root) {
    var gone = false; /* the page has left: an answer still on its way changes nothing */

    function turnUrl(id, what) { return "/api/chat/" + encodeURIComponent(id) + what; }
    function refreshAtEnd() {
      if (!gone) window.LifeChat.refreshAtEnd();
    }
    function go(url) {
      if (!gone) Life.go(url);
    }
    /* One request behind a button. Resolves what the server answered, or null after showing why
       not; what follows (drawing the page again, another page) is the caller's, once the button
       is no longer busy. */
    function post(button, busyLabel, errorBox, url, body) {
      return Life.busy(button, async function () {
        try {
          return (await Life.api("POST", url, body)) || {};
        } catch (e) {
          if (errorBox) Life.showError(errorBox, e.message);
          return null;
        }
      }, busyLabel);
    }

    /* ---- 기획서 card: 만들기 starts a turn that makes the app ---- */
    function buildPlan(button) {
      var card = button.closest(".plan-card");
      post(button, "시작하는 중…", card && card.querySelector("[data-error]"),
        turnUrl(button.dataset.turnId, "/plan/build")).then(function (started) {
        if (started) refreshAtEnd();
      });
    }

    /* ---- 만들기 취소: drop the proposed app and its preview ---- */
    async function discard(button) {
      var card = button.closest("[data-apply]");
      var what = button.dataset.change ? "고치기" : "만들기";
      if (!(await window.LifeUI.confirm("미리보기도 지워져요. 다시 만들려면 채팅으로 다시 말하면 돼요.",
          { title: (button.dataset.name || "앱") + " " + what + "를 취소할까요?", ok: what + " 취소",
            cancel: "그대로 두기", danger: true }))) return;
      var errorBox = card.querySelector("[data-error]");
      Life.showError(errorBox, "");
      var dropped = await post(button, "취소하는 중…", errorBox, turnUrl(card.dataset.turnId, "/discard"));
      if (dropped) refreshAtEnd();
    }

    /* ---- what an action said for this one time (an invitation link) ----
       The server keeps none of it, so it is shown now, each in a sheet with 복사, before the page
       goes on. A path of life is shown as a whole address. */
    function copy(field) {
      var said = function () { Life.toast("복사했어요."); };
      var byHand = function () {
        field.select();
        Life.toast("길게 눌러 복사해 주세요.");
      };
      if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(field.value).then(said, byHand);
      else byHand();
    }
    function showOnce(rows) {
      var chain = Promise.resolve();
      rows.forEach(function (row) {
        if (!row.ok || !row.once) return;
        chain = chain.then(function () {
          var body = document.createElement("div");
          var note = document.createElement("p");
          note.textContent = "지금 한 번만 보여 드려요. 닫으면 다시 볼 수 없으니 복사해 두세요.";
          var field = document.createElement("input");
          field.type = "text";
          field.readOnly = true;
          field.value = row.once.charAt(0) === "/" ? location.origin + row.once : row.once;
          field.setAttribute("aria-label", row.label);
          body.append(note, field);
          return window.LifeUI.sheet({
            title: row.label,
            body: body,
            actions: [
              { label: "닫기" },
              { label: "복사", kind: "btn-primary", onClick: function () { copy(field); return false; } },
            ],
          }).closed;
        });
      });
      return chain;
    }

    /* ---- apply the ticked proposals of a turn ---- */
    function applyCard(card) {
      var chosen = ticked(card);
      var body = chosen.body;
      var errorBox = card.querySelector("[data-error]");
      Life.showError(errorBox, "");
      if (chosen.unnamed) { /* counted only when the name matches; the server checks it again */
        Life.showError(errorBox, "'" + chosen.unnamed.dataset.typeName + "'을(를) 그대로 적어야 할 수 있어요. 하지 않으려면 표시를 꺼 주세요.");
        chosen.unnamed.focus();
        return;
      }
      post(card.querySelector("button[type=submit]"), body.build ? "만드는 중…" : "적용하는 중…", errorBox,
        turnUrl(card.dataset.turnId, "/apply"), body).then(function (result) {
        if (!result) return;
        showOnce(result.actions || []).then(function () {
          if (result.app_id && body.build) {
            go("/apps/" + encodeURIComponent(result.app_id) + (card.hasAttribute("data-needs-accounts") ? "#accounts" : ""));
          } else if (result.finished) {
            go("/apps/" + encodeURIComponent(result.finished));
          } else {
            refreshAtEnd(); /* the turn then says, for each action card, whether it was done */
          }
        });
      });
    }

    /* ---- answer the questions asked before an app is made ---- */
    function clarify(card) {
      var errorBox = card.querySelector("[data-error]");
      Life.showError(errorBox, "");
      post(card.querySelector("button[type=submit]"), "보내는 중…", errorBox, "/api/chat",
        { message: clarifyText(card) }).then(function (sent) {
        if (sent) refreshAtEnd();
      });
    }

    function onSubmit(event) {
      var card = event.target;
      var work = card.matches("[data-apply]") ? applyCard : card.matches("[data-clarify]") ? clarify : null;
      if (!work) return;
      event.preventDefault();
      work(card);
    }
    function onClick(event) {
      var build = event.target.closest("[data-plan-build]");
      var drop = event.target.closest("[data-discard]");
      if (build) buildPlan(build);
      else if (drop) discard(drop);
    }
    root.addEventListener("submit", onSubmit);
    root.addEventListener("click", onClick);

    return function () {
      gone = true;
      root.removeEventListener("submit", onSubmit);
      root.removeEventListener("click", onClick);
    };
  }

  var leave = null; /* ends the showing on screen; nothing else is kept from one showing to the next */
  Life.page("chat", {
    live: false, /* as chat.js says: the page polls its own turns */
    mount: function (root) {
      leave = show(root);
    },
    update: function () {
      /* nothing is held: the listeners are on root, and a card is looked up when it is used */
    },
    unmount: function () {
      if (leave) leave();
      leave = null;
    },
  });
})();
