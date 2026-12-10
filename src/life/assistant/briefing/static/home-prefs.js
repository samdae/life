/* 설정 > 첫 화면: which page opens first, the home or the briefing. */
(function () {
  "use strict";

  var Life = window.Life;

  Life.page("settings", {
    mount: function (root) {
      var homePanel = root.querySelector("[data-home-panel]");
      if (!homePanel) return;
      homePanel.addEventListener("change", async function (event) {
        var radio = event.target.closest("input[name=home_screen]");
        if (!radio) return;
        var homeError = homePanel.querySelector("[data-error]");
        Life.showError(homeError, "");
        try {
          await Life.api("POST", "/api/prefs/home", { value: radio.value });
          Life.toast(radio.value === "briefing" ? "이제 브리핑이 먼저 열려요." : "이제 홈이 먼저 열려요.");
        } catch (e) {
          Life.showError(homeError, e.message);
        }
      });
    },
  });
})();
