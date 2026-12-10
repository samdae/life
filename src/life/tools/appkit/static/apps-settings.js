/* 설정 > 지운 앱: back to the archive, or gone for good once the app's name is typed. */
(function () {
  "use strict";

  var Life = window.Life;

  Life.page("settings", {
    mount: function (root) {
      root.querySelectorAll("[data-app-restore]").forEach(function (button) {
        button.addEventListener("click", function () {
          var panel = button.closest("[data-app-panel]");
          var errorBox = panel.querySelector("[data-error]");
          Life.showError(errorBox, "");
          Life.busy(button, async function () {
            try {
              await Life.api("POST", "/api/apps/" + encodeURIComponent(panel.dataset.appId) + "/restore");
            } catch (e) {
              Life.showError(errorBox, e.message);
              return;
            }
            Life.refresh();
          }, "되살리는 중…");
        });
      });
      root.querySelectorAll("[data-app-purge]").forEach(function (form) {
        var input = form.querySelector("[data-delete-name]");
        var button = form.querySelector("button[type=submit]");
        var errorBox = form.closest("[data-app-panel]").querySelector("[data-error]");
        input.addEventListener("input", function () {
          button.disabled = input.value.trim() !== form.dataset.appName;
        });
        form.addEventListener("submit", function (event) {
          event.preventDefault();
          if (input.value.trim() !== form.dataset.appName) return;
          Life.showError(errorBox, "");
          Life.busy(button, async function () {
            try {
              await Life.api("POST", "/api/apps/" + encodeURIComponent(form.dataset.appId) + "/purge",
                             { name: input.value.trim() });
            } catch (e) {
              Life.showError(errorBox, e.message);
              return;
            }
            Life.refresh();
          }, "지우는 중…");
        });
      });
    },
  });
})();
