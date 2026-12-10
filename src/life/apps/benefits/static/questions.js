/* The questions page (/questions): answer a judging question or skip it. */
(function () {
  "use strict";

  var Life = window.Life;
  var page = null; /* the page while it is on screen */
  var refreshing = null; /* the wait between "저장했어요." and showing the page again */

  function onClick(event) {
    var answer = event.target.closest("[data-answer]");
    var dismiss = event.target.closest("[data-dismiss]");
    var button = answer || dismiss;
    if (!button) return;
    var card = button.closest("[data-question]");
    if (!card) return;
    var url = "/api/questions/" + encodeURIComponent(card.dataset.questionId);
    var errorBox = card.querySelector(":scope > [data-error]");
    Life.showError(errorBox, "");

    /* The work for Life.busy: true when the request went through, false after saying why not.
       The page is shown again only once busy is over, not in here: busy puts the button's own
       label back when the work returns. */
    function post(path, body) {
      return async function () {
        try {
          await Life.api("POST", url + path, body);
          return true;
        } catch (e) {
          Life.showError(errorBox, e.message);
          return false;
        }
      };
    }

    if (dismiss) {
      Life.busy(button, post("/dismiss")).then(function (ok) {
        if (ok && page) Life.refresh();
      });
      return;
    }

    var field = card.querySelector("[data-field]");
    var value = window.LifeFields.read(field);
    var fieldError = card.querySelector("[data-error-for]");
    if (fieldError) {
      fieldError.hidden = true;
      fieldError.textContent = "";
    }
    if (value === null) {
      Life.showError(errorBox, "값을 입력해 주세요. 모르면 건너뛰기를 누르세요.");
      return;
    }
    Life.busy(button, post("/answer", { value: value }), "저장 중…").then(function (ok) {
      if (!ok) return;
      Life.toast("저장했어요.");
      if (!page) return; /* the page left while the answer was being saved */
      clearTimeout(refreshing);
      refreshing = setTimeout(function () {
        refreshing = null;
        Life.refresh();
      }, 500);
    });
  }

  Life.page("questions", {
    mount: function (root) {
      page = root;
      page.addEventListener("click", onClick);
    },
    unmount: function () {
      clearTimeout(refreshing);
      page.removeEventListener("click", onClick);
      page = refreshing = null;
    },
    /* The one listener is on the page itself and cards are looked up at each click, so a page
       refreshed in place needs nothing done. */
    update: function () {},
  });
})();
