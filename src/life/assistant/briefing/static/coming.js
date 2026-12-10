/* 다가오는 일 (the home and the briefing): ✓ on a row hides it (coming.seen), with 되돌리기 in the
   toast. A part of both pages. */
(function () {
  "use strict";

  var Life = window.Life;

  function fold(row, open, done) {
    var height = row.scrollHeight;
    var frames = [{ height: height + "px", opacity: 1 }, { height: "0px", opacity: 0 }];
    if (open) frames.reverse();
    if (!row.animate || matchMedia("(prefers-reduced-motion: reduce)").matches) { if (done) done(); return; }
    row.animate(frames, { duration: 240, easing: "cubic-bezier(0.2, 0.8, 0.2, 1)" }).onfinish = done || null;
  }

  async function onClick(event) {
    var btn = event.target.closest("[data-coming-seen]");
    if (!btn) return;
    var row = btn.closest("[data-coming]");
    var body = { key: row.getAttribute("data-coming"), date: row.getAttribute("data-date") };
    var parent = row.parentNode;
    var next = row.nextSibling;
    btn.disabled = true;
    try {
      await Life.api("POST", "/api/coming/seen", body);
    } catch (e) {
      btn.disabled = false;
      Life.toast(e.message || "숨기지 못했어요.");
      return;
    }
    fold(row, false, function () { row.remove(); });
    Life.toast("다가오는 일에서 숨겼어요.", {
      action: "되돌리기",
      onAction: async function () {
        try {
          await Life.api("POST", "/api/coming/seen", Object.assign({ undo: true }, body));
        } catch (e) {
          Life.toast(e.message || "되돌리지 못했어요.");
          return;
        }
        /* back where it was while that place is still on screen; else the page says where it is */
        if (parent.isConnected) {
          parent.insertBefore(row, next && next.parentNode === parent ? next : null);
          btn.disabled = false;
          fold(row, true);
        } else {
          Life.refresh();
        }
      },
    });
  }

  /* One listener on the page's root: a row is looked up when its ✓ is pressed, so the page can be
     redrawn in place under it. */
  function part() {
    var root = null;
    return {
      mount: function (main) {
        root = main;
        root.addEventListener("click", onClick);
      },
      update: function () {},
      unmount: function () {
        if (root) root.removeEventListener("click", onClick);
        root = null;
      },
    };
  }

  Life.page("home", part());
  Life.page("briefing", part());
})();
