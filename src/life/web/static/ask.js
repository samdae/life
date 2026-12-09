/* Ask: submit a question, poll while an answer is being made, fill follow-up questions. */
(function () {
  "use strict";

  document.querySelectorAll("[data-ask-form]").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      var text = form.querySelector("textarea").value.trim();
      var errorBox = form.querySelector("[data-error]");
      window.Life.showError(errorBox, "");
      if (!text) {
        window.Life.showError(errorBox, "질문을 입력해 주세요.");
        return;
      }
      var body = { question: text };
      if (form.dataset.itemId) body.item_id = Number(form.dataset.itemId);
      var button = form.querySelector("button[type=submit]");
      window.Life.busy(
        button,
        async function () {
          try {
            await window.Life.api("POST", "/api/ask", body);
          } catch (e) {
            window.Life.showError(errorBox, e.message);
            return;
          }
          if (location.pathname === "/ask") {
            location.reload();
          } else {
            location.assign("/ask");
          }
        },
        "보내는 중…"
      );
    });
  });

  document.addEventListener("click", function (event) {
    var chip = event.target.closest("[data-followup]");
    if (!chip) return;
    var box = document.querySelector("[data-ask-form] textarea");
    if (!box) return;
    box.value = chip.dataset.followup;
    box.focus();
    box.scrollIntoView({ block: "center" });
  });

  var waiting = Array.prototype.slice.call(
    document.querySelectorAll('[data-ask][data-status="queued"], [data-ask][data-status="running"]')
  );
  if (waiting.length) {
    var timer = setInterval(async function () {
      for (var i = 0; i < waiting.length; i++) {
        try {
          var ask = await window.Life.api("GET", "/api/ask/" + encodeURIComponent(waiting[i].dataset.askId));
          if (ask.status === "done" || ask.status === "error") {
            clearInterval(timer);
            location.reload();
            return;
          }
        } catch (e) {
          /* keep polling; a short network gap should not stop the page */
        }
      }
    }, 2000);
  }
})();
