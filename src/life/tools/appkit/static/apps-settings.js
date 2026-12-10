/* 설정 > 지운 앱: back to the archive, or gone for good once the app's name is typed.
   A part of Life.page("settings"). Its listeners are on the page's root and find the row when something
   happens, so a page that is refreshed in place needs nothing done here (update). */
(function () {
  "use strict";

  var Life = window.Life;

  /* One request of a row's button: busy while it runs, a refusal shown in the row; then the page again,
     once the button is itself again. */
  function send(panel, button, url, body, busyLabel) {
    var errorBox = panel.querySelector("[data-error]");
    Life.showError(errorBox, "");
    Life.busy(button, async function () {
      try {
        await Life.api("POST", url, body);
        return true;
      } catch (e) {
        Life.showError(errorBox, e.message);
        return false;
      }
    }, busyLabel).then(function (ok) {
      if (ok) Life.refresh();
    });
  }

  function apiOf(panel) {
    return "/api/apps/" + encodeURIComponent(panel.dataset.appId);
  }

  Life.page("settings", {
    mount: function (root) {
      root.addEventListener("click", function (event) {
        var button = event.target.closest("[data-app-restore]");
        if (!button) return;
        var panel = button.closest("[data-app-panel]");
        send(panel, button, apiOf(panel) + "/restore", undefined, "되살리는 중…");
      });
      root.addEventListener("input", function (event) {
        var form = event.target.closest("[data-app-purge]");
        if (!form || !event.target.matches("[data-delete-name]")) return;
        form.querySelector("button[type=submit]").disabled = event.target.value.trim() !== form.dataset.appName;
      });
      root.addEventListener("submit", function (event) {
        var form = event.target.closest("[data-app-purge]");
        if (!form) return;
        event.preventDefault();
        var name = form.querySelector("[data-delete-name]").value.trim();
        if (name !== form.dataset.appName) return;
        send(form.closest("[data-app-panel]"), form.querySelector("button[type=submit]"), apiOf(form) + "/purge",
             { name: name }, "지우는 중…");
      });
    },
    update: function () {},
  });
})();
