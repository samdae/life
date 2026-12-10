/* 물어보기: send a question, wait while an answer is being made, put a follow-up question in the box.
   Everything one showing holds is inside show(root): its listeners sit on root and the rows are
   looked up when they are needed, so the page can be redrawn in place under it (update). */
(function () {
  "use strict";

  var Life = window.Life;
  var POLL_MS = 2000;
  var REDRAW_MS = 10000; /* how long a redraw that was asked for is waited for before asking again */

  /* One showing of the page: {leave, update}. */
  function show(root) {
    var timer = null;
    var gone = false; /* the page has left: an answer still on its way changes nothing */
    var askedAt = 0; /* when this showing asked for the page to be drawn again; 0 once it was */

    function redraw() {
      if (gone) return;
      askedAt = Date.now();
      Life.refresh();
    }

    function onSubmit(event) {
      var form = event.target;
      if (!form.matches("[data-ask-form]")) return;
      event.preventDefault();
      var box = form.querySelector("textarea");
      var text = box.value.trim();
      var errorBox = form.querySelector("[data-error]");
      Life.showError(errorBox, "");
      if (!text) {
        Life.showError(errorBox, "질문을 입력해 주세요.");
        return;
      }
      var body = { question: text };
      if (form.dataset.itemId) body.item_id = Number(form.dataset.itemId);
      Life.busy(form.querySelector("button[type=submit]"), async function () {
        try {
          await Life.api("POST", "/api/ask", body);
          return true;
        } catch (e) {
          Life.showError(errorBox, e.message);
          return false;
        }
      }, "보내는 중…").then(function (sent) {
        if (!sent || gone) return;
        if (location.pathname === "/ask") {
          box.value = ""; /* the box stays on the page when it is redrawn in place */
          redraw();
        } else {
          Life.go("/ask");
        }
      });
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

    /* ---- wait for the answers being made ---- */
    function waiting() {
      return root.querySelectorAll('[data-ask][data-status="queued"], [data-ask][data-status="running"]');
    }
    function stopPolling() {
      if (timer) clearInterval(timer);
      timer = null;
    }
    async function look() {
      var asks = waiting();
      if (!asks.length) {
        stopPolling(); /* update starts it again when a question waits */
        return;
      }
      if (Date.now() - askedAt < REDRAW_MS) return; /* the page is being drawn again */
      for (var i = 0; i < asks.length; i++) {
        try {
          var ask = await Life.api("GET", "/api/ask/" + encodeURIComponent(asks[i].dataset.askId));
          if (gone) return;
          if (ask.status === "done" || ask.status === "error") {
            redraw(); /* if the page does not come (the network), the look after REDRAW_MS asks once more */
            return;
          }
        } catch (e) {
          /* keep polling; a short network gap should not stop the page */
        }
      }
    }
    function poll() {
      if (!timer && !gone && waiting().length) timer = setInterval(look, POLL_MS);
    }

    /* 인용 보기 in the chat opens the page at one question */
    var aimed = /^#ask-\d+$/.test(location.hash) ? root.querySelector(location.hash) : null;
    if (aimed) aimed.scrollIntoView({ block: "start" });
    poll();

    return {
      /* the page was redrawn in place (Life.refresh): a question just asked waits now */
      update: function () {
        askedAt = 0;
        poll();
      },
      leave: function () {
        gone = true;
        stopPolling();
        root.removeEventListener("submit", onSubmit);
        root.removeEventListener("click", onClick);
      },
    };
  }

  var shown = null; /* the showing on screen; nothing else is kept from one showing to the next */
  Life.page("ask", {
    live: false, /* the page polls its own answers: it is not refreshed underneath */
    mount: function (root) {
      shown = show(root);
    },
    update: function () {
      if (shown) shown.update();
    },
    unmount: function () {
      if (shown) shown.leave();
      shown = null;
    },
  });
})();
