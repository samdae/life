/* The chat page, the cards under a reply: the questions asked before an app is made, the 기획서
   (만들기), and the proposals of a turn with their ticks (적용; 만들기 취소 for a proposed app). A
   part of the page "chat" (chat.js is the conversation). Nothing is kept between showings: the
   listeners sit on root and come off when the page leaves. */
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

    /* ---- 기획서 card: 만들기 starts a turn that makes the app ---- */
    function buildPlan(button) {
      var card = button.closest(".plan-card");
      var errorBox = card && card.querySelector("[data-error]");
      Life.busy(button, async function () {
        try {
          await Life.api("POST", turnUrl(button.dataset.turnId, "/plan/build"));
        } catch (e) {
          if (errorBox) Life.showError(errorBox, e.message);
          return;
        }
        refreshAtEnd();
      }, "시작하는 중…");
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
      Life.busy(button, async function () {
        try {
          await Life.api("POST", turnUrl(card.dataset.turnId, "/discard"));
        } catch (e) {
          Life.showError(errorBox, e.message);
          return;
        }
        refreshAtEnd();
      }, "취소하는 중…");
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
      var button = card.querySelector("button[type=submit]");
      Life.busy(button, async function () {
        try {
          var result = await Life.api("POST", turnUrl(card.dataset.turnId, "/apply"), body);
          if (result.app_id && body.build) {
            go("/apps/" + encodeURIComponent(result.app_id) + (card.hasAttribute("data-needs-accounts") ? "#accounts" : ""));
            return;
          }
          if (result.finished) {
            go("/apps/" + encodeURIComponent(result.finished));
            return;
          }
        } catch (e) {
          Life.showError(errorBox, e.message);
          return;
        }
        refreshAtEnd(); /* the turn then says, for each action card, whether it was done */
      }, body.build ? "만드는 중…" : "적용하는 중…");
    }

    /* ---- answer the questions asked before an app is made ---- */
    function clarify(card) {
      var errorBox = card.querySelector("[data-error]");
      Life.showError(errorBox, "");
      Life.busy(card.querySelector("button[type=submit]"), async function () {
        try {
          await Life.api("POST", "/api/chat", { message: clarifyText(card) });
        } catch (e) {
          Life.showError(errorBox, e.message);
          return;
        }
        refreshAtEnd();
      }, "보내는 중…");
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
    mount: function (root) {
      leave = show(root);
    },
    unmount: function () {
      if (leave) leave();
      leave = null;
    },
  });
})();
