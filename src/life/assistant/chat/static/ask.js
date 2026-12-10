/* 물어보기: send a question, wait while an answer is being made, put a follow-up question in the box.
   Everything one showing holds is inside show(root); what it returns ends it. */
(function () {
  "use strict";

  var Life = window.Life;
  var POLL_MS = 2000;

  function show(root) {
    var timer = null;
    var gone = false; /* the page has left: an answer still on its way changes nothing */

    function onSubmit(event) {
      var form = event.target;
      if (!form.matches("[data-ask-form]")) return;
      event.preventDefault();
      var text = form.querySelector("textarea").value.trim();
      var errorBox = form.querySelector("[data-error]");
      Life.showError(errorBox, "");
      if (!text) {
        Life.showError(errorBox, "질문을 입력해 주세요.");
        return;
      }
      var body = { question: text };
      if (form.dataset.itemId) body.item_id = Number(form.dataset.itemId);
      var button = form.querySelector("button[type=submit]");
      Life.busy(
        button,
        async function () {
          try {
            await Life.api("POST", "/api/ask", body);
          } catch (e) {
            Life.showError(errorBox, e.message);
            return;
          }
          if (gone) return;
          if (location.pathname === "/ask") {
            Life.refresh();
          } else {
            Life.go("/ask");
          }
        },
        "보내는 중…"
      );
    }

    function onClick(event) {
      var chip = event.target.closest("[data-followup]");
      if (!chip) return;
      var box = root.querySelector("[data-ask-form] textarea");
      if (!box) return;
      box.value = chip.dataset.followup;
      box.focus();
      box.scrollIntoView({ block: "center" });
    }

    root.addEventListener("submit", onSubmit);
    root.addEventListener("click", onClick);

    function waiting() {
      return root.querySelectorAll('[data-ask][data-status="queued"], [data-ask][data-status="running"]');
    }
    if (waiting().length) {
      timer = setInterval(async function () {
        var asks = waiting();
        for (var i = 0; i < asks.length; i++) {
          try {
            var ask = await Life.api("GET", "/api/ask/" + encodeURIComponent(asks[i].dataset.askId));
            if (gone) return;
            if (ask.status === "done" || ask.status === "error") {
              clearInterval(timer);
              timer = null;
              Life.refresh();
              return;
            }
          } catch (e) {
            /* keep polling; a short network gap should not stop the page */
          }
        }
      }, POLL_MS);
    }

    return function () {
      gone = true;
      if (timer) clearInterval(timer);
      timer = null;
      root.removeEventListener("submit", onSubmit);
      root.removeEventListener("click", onClick);
    };
  }

  var leave = null; /* ends the showing on screen; nothing else is kept from one showing to the next */
  Life.page("ask", {
    mount: function (root) {
      leave = show(root);
    },
    unmount: function () {
      if (leave) leave();
      leave = null;
    },
  });
})();
