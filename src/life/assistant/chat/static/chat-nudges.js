/* The chat page, 먼저 말 거는 비서: the member's answers to its messages (해 줘 / 열기, 좋아요,
   관심 없어요, 덜 자주, and the three levels of its first message). A part of the page "chat"
   (chat.js is the conversation). Nothing is kept between showings. */
(function () {
  "use strict";

  var Life = window.Life;
  var BUTTONS = "[data-nudge-react],[data-nudge-level],[data-nudge-less]";

  /* One showing of the page. Returns what ends it. */
  function show(root) {
    var gone = false; /* the page has left: an answer still on its way changes nothing */

    async function onClick(event) {
      var el = event.target.closest(BUTTONS);
      var bubble = el && el.closest("[data-nudge]");
      if (!bubble || !root.contains(bubble)) return;
      var react = el.matches("[data-nudge-react]") ? el : null;
      var level = el.matches("[data-nudge-level]") ? el : null;
      event.preventDefault();
      var outside = react && react.dataset.nudgeReact === "acted" && /^https?:/.test(react.getAttribute("href") || "");
      if (outside) window.open(react.getAttribute("href"), "_blank", "noopener");
      try {
        if (react) {
          var item = react.closest("[data-nudge-item]");
          var kind = react.dataset.nudgeReact;
          await Life.api("POST", "/api/nudges/items/" + encodeURIComponent(item.dataset.nudgeItem) + "/react",
            { reaction: kind });
          if (gone) return;
          if (kind === "acted") {
            if (react.dataset.sayNow && root.querySelector("#chat-input") && root.querySelector("[data-chat-form]")) {
              window.LifeChat.say(root, react.dataset.sayNow, true);
            } else if (outside) {
              /* a news article: opened outside life above, before the await (popup blockers) */
            } else if (react.getAttribute("href")) {
              Life.go(react.getAttribute("href"));
            }
          } else if (kind === "liked") {
            react.setAttribute("aria-pressed", "true");
            Life.toast("좋아요. 이런 걸 더 찾아올게요.");
          } else {
            item.classList.add("is-dismissed");
            var actions = item.querySelector(".nudge-actions");
            if (actions) actions.remove();
            var note = document.createElement("p");
            note.className = "meta-text";
            note.textContent = "알겠어요. 한 달 동안 이런 건 가져오지 않을게요.";
            item.appendChild(note);
          }
        } else if (level) {
          await Life.api("POST", "/api/prefs/nudge",
            { level: level.dataset.nudgeLevel, nudge_id: Number(bubble.dataset.nudge) });
          var box = level.closest("[data-nudge-intro]");
          var done = document.createElement("p");
          done.className = "meta-text";
          done.textContent = level.dataset.nudgeLevel === "off"
            ? "알겠어요. 먼저 말 걸지 않을게요. 설정의 '비서'에서 다시 켤 수 있어요."
            : "고마워요. 쓸모 있는 게 있을 때만 찾아올게요.";
          box.replaceWith(done);
        } else {
          var result = await Life.api("POST", "/api/nudges/" + encodeURIComponent(bubble.dataset.nudge) + "/less");
          Life.toast("알겠어요. 덜 자주 올게요 (일주일에 " + result.cap + "번까지).");
        }
      } catch (e) {
        Life.toast(e.message || "보내지 못했어요.");
      }
    }
    root.addEventListener("click", onClick);

    return function () {
      gone = true;
      root.removeEventListener("click", onClick);
    };
  }

  var leave = null; /* ends the showing on screen; nothing else is kept from one showing to the next */
  Life.page("chat", {
    live: false, /* as chat.js says: the page polls its own turns */
    mount: function (root) {
      leave = show(root);
    },
    update: function () {
      /* nothing is held: the listener is on root, and a message is looked up when it is answered */
    },
    unmount: function () {
      if (leave) leave();
      leave = null;
    },
  });
})();
