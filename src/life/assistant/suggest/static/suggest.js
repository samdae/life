/* 설정 > 비서: how often it speaks first and what it brings. Each choice is saved when it is made.

   The listener sits on the page (root) and finds the card's inputs when one changes, so a card the
   shell drew again in place (by itself, once the choice is saved: the week's count in the card
   follows it) needs no binding again. */
(function () {
  "use strict";

  var Life = window.Life;

  var page = null; /* the page's root while 설정 is shown: where the listener sits */

  /* The card's error line as it is now (the card may have been drawn again since the choice). */
  function fail(message) {
    var panel = page && page.querySelector("[data-nudge-panel]");
    if (panel) Life.showError(panel.querySelector("[data-error]"), message);
  }

  async function onChange(event) {
    var input = event.target.closest("input[name=nudge_level], input[name=nudge_kind]");
    var panel = input && input.closest("[data-nudge-panel]");
    if (!panel) return;
    fail("");
    var body = input.name === "nudge_level" ? { level: input.value } : {
      kinds: Array.prototype.map.call(panel.querySelectorAll("input[name=nudge_kind]:checked"),
        function (c) { return c.value; })
    };
    try {
      await Life.api("POST", "/api/prefs/nudge", body);
      Life.toast(input.name === "nudge_level" && input.value === "off" ? "비서가 먼저 말 걸지 않을게요." : "바꿨어요.");
    } catch (e) {
      fail(e.message);
    }
  }

  function unbind() {
    if (page) page.removeEventListener("change", onChange);
    page = null;
  }

  function bind(root) {
    unbind();
    page = root;
    root.addEventListener("change", onChange);
  }

  Life.page("settings", {
    mount: function (root) {
      bind(root);
    },
    /* The card was drawn again in place: the listener is on the page itself, nothing to bind. */
    update: function (root) {
      if (root && root !== page) bind(root);
    },
    unmount: function () {
      unbind();
    },
  });
})();
