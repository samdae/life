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
    var id = card.dataset.questionId;
    var errorBox = card.querySelector(":scope > [data-error]");
    Life.showError(errorBox, "");

    if (dismiss) {
      Life.busy(button, async function () {
        try {
          await Life.api("POST", "/api/questions/" + encodeURIComponent(id) + "/dismiss");
          Life.refresh();
        } catch (e) {
          Life.showError(errorBox, e.message);
        }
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
    Life.busy(
      button,
      async function () {
        try {
          await Life.api("POST", "/api/questions/" + encodeURIComponent(id) + "/answer", { value: value });
          Life.toast("저장했어요.");
          if (!page) return; /* the page left while the answer was being saved */
          refreshing = setTimeout(function () {
            Life.refresh();
          }, 500);
        } catch (e) {
          Life.showError(errorBox, e.message);
        }
      },
      "저장 중…"
    );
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
  });
})();
