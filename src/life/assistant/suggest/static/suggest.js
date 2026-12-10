/* 설정 > 비서: how often it speaks first and what it brings. */
(function () {
  "use strict";

  var Life = window.Life;

  Life.page("settings", {
    mount: function (root) {
      var nudgePanel = root.querySelector("[data-nudge-panel]");
      if (!nudgePanel) return;
      nudgePanel.addEventListener("change", async function (event) {
        var input = event.target.closest("input[name=nudge_level], input[name=nudge_kind]");
        if (!input) return;
        var box = nudgePanel.querySelector("[data-error]");
        Life.showError(box, "");
        var body = input.name === "nudge_level" ? { level: input.value } : {
          kinds: Array.prototype.map.call(nudgePanel.querySelectorAll("input[name=nudge_kind]:checked"),
            function (c) { return c.value; })
        };
        try {
          await Life.api("POST", "/api/prefs/nudge", body);
          Life.toast(input.name === "nudge_level" && input.value === "off" ? "비서가 먼저 말 걸지 않을게요." : "바꿨어요.");
        } catch (e) {
          Life.showError(box, e.message);
        }
      });
    },
  });
})();
