/* 설정 > 첫 화면: which page opens first, the home or the briefing. A part of Life.page("settings").
   Its listener is on the page's root and finds the card when a choice is made, so a page that is
   redrawn in place needs nothing done here (update). */
(function () {
  "use strict";

  var Life = window.Life;

  async function onChange(event) {
    var radio = event.target.closest("[data-home-panel] input[name=home_screen]");
    if (!radio) return;
    var homeError = radio.closest("[data-home-panel]").querySelector("[data-error]");
    Life.showError(homeError, "");
    try {
      await Life.api("POST", "/api/prefs/home", { value: radio.value });
      Life.toast(radio.value === "briefing" ? "이제 브리핑이 먼저 열려요." : "이제 홈이 먼저 열려요.");
    } catch (e) {
      Life.showError(homeError, e.message);
    }
  }

  var root = null; /* the page on screen; nothing else is kept from one showing to the next */
  Life.page("settings", {
    mount: function (main) {
      root = main;
      root.addEventListener("change", onChange);
    },
    update: function () {},
    unmount: function () {
      if (root) root.removeEventListener("change", onChange);
      root = null;
    },
  });
})();
