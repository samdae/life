/* Question cards: answer or skip. */
(function () {
  "use strict";

  document.addEventListener("click", function (event) {
    var answer = event.target.closest("[data-answer]");
    var dismiss = event.target.closest("[data-dismiss]");
    var button = answer || dismiss;
    if (!button) return;
    var card = button.closest("[data-question]");
    var id = card.dataset.questionId;
    var errorBox = card.querySelector(":scope > [data-error]");
    window.Life.showError(errorBox, "");

    if (dismiss) {
      window.Life.busy(button, async function () {
        try {
          await window.Life.api("POST", "/api/questions/" + encodeURIComponent(id) + "/dismiss");
          location.reload();
        } catch (e) {
          window.Life.showError(errorBox, e.message);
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
      window.Life.showError(errorBox, "값을 입력해 주세요. 모르면 건너뛰기를 누르세요.");
      return;
    }
    window.Life.busy(
      button,
      async function () {
        try {
          await window.Life.api("POST", "/api/questions/" + encodeURIComponent(id) + "/answer", { value: value });
          window.Life.toast("저장했어요.");
          setTimeout(function () {
            location.reload();
          }, 500);
        } catch (e) {
          window.Life.showError(errorBox, e.message);
        }
      },
      "저장 중…"
    );
  });
})();
