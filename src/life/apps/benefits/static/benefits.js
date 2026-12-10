/* 정부 혜택: what the buttons of its own pages do. Marking a benefit (했어요, 받는 중, 관심 없음,
   나중에, 되돌리기: benefit.state), folding a kind of benefit away (benefit.kind_hide), and the item
   page's box for a question about that item, which goes to the assistant's 물어보기 (POST /api/ask,
   then its page /ask: the tab this app shows it under). A part of each page that draws those (설정's
   card of the kinds folded away is React: ui/settings.section.tsx). */
(function () {
  "use strict";

  var Life = window.Life;

  var STATE_NOTES = {
    done: "처리했다고 표시했어요.",
    yearly: "올해 한 것으로 표시했어요. 내년 이맘때 다시 보여드려요.",
    using: "내 혜택으로 옮겼어요. 앱 서랍의 '내 혜택'에서 볼 수 있어요.",
    ended: "끝난 것으로 표시했어요.",
    ignored: "관심 없음으로 표시했어요. 이 항목은 브리핑에서 빠져요.",
    later: "7일 뒤에 다시 보여드려요.",
  };

  /* A card of the list once it is marked: what was done, and 되돌리기. The card then shows what
     this script drew, not what the server says (there the item has left the list), so while one
     is on the page the page does not follow the data (`live` below): the note stays until the
     member leaves or takes it back. `shown` keeps what a marked card showed before. */
  var HANDLED = "data-handled";
  var shown = new WeakMap();

  function showHandled(card, state, itemId, noteKey, noteText) {
    shown.set(card, Array.prototype.slice.call(card.childNodes));
    card.setAttribute(HANDLED, "");
    card.replaceChildren();
    var note = document.createElement("p");
    note.className = "card-why";
    note.textContent = noteText || STATE_NOTES[noteKey || state] || "처리했어요.";
    var undo = document.createElement("button");
    undo.type = "button";
    undo.className = "btn btn-quiet";
    undo.textContent = "되돌리기";
    undo.dataset.setState = "clear";
    card.dataset.itemId = itemId;
    var error = document.createElement("p");
    error.className = "error";
    error.setAttribute("role", "alert");
    error.dataset.error = "";
    error.hidden = true;
    card.append(note, undo, error);
  }

  /* 되돌리기 went through: the card as it was, which is what the server says again. */
  function showAgain(card) {
    var nodes = shown.get(card);
    if (!nodes) return;
    card.replaceChildren.apply(card, nodes);
    card.removeAttribute(HANDLED);
    shown.delete(card);
  }

  function setState(button) {
    var holder = button.closest("[data-item-id]");
    if (!holder) return;
    var itemId = holder.dataset.itemId;
    var choice = button.dataset.setState;
    var state = choice === "clear" ? null : choice;
    var body = { state: state };
    var noteKey = null;
    if (state === "later") body.snooze_days = 7;
    if (button.dataset.againDays) {
      body.again_days = parseInt(button.dataset.againDays, 10);
      noteKey = "yearly";
    }
    if (button.dataset.note) noteKey = button.dataset.note;
    /* The button's own words (확인했다고, 했다고 ...) when arrange.use_action gives them. */
    var noteText = button.dataset.doneNote || null;
    if (state === "using" && button.dataset.untilFrom) {
      var input = document.getElementById(button.dataset.untilFrom);
      body.until = input && input.value ? input.value : null;
    }
    var errorBox = Life.errorBox(button);
    Life.showError(errorBox, "");
    var again = false;
    Life.busy(button, async function () {
      try {
        await Life.api("POST", "/api/items/" + encodeURIComponent(itemId) + "/state", body);
      } catch (e) {
        Life.showError(errorBox, e.message);
        return;
      }
      if (holder.hasAttribute("data-entry") && state !== null) {
        showHandled(holder, state, itemId, noteKey, noteText);
      } else {
        showAgain(holder);
        again = true;
      }
    }).then(function () {
      if (again) Life.refresh(); /* once the button is itself again: the page then says what the server says */
    });
  }

  function hideKind(button) {
    var errorBox = Life.errorBox(button);
    Life.showError(errorBox, "");
    Life.busy(button, async function () {
      try {
        await Life.api("POST", "/api/kinds/" + encodeURIComponent(button.dataset.kindHide),
                       { hidden: button.dataset.hidden === "1" });
        return true;
      } catch (e) {
        Life.showError(errorBox, e.message);
        return false;
      }
    }).then(function (saved) {
      if (saved) Life.refresh();
    });
  }

  /* 이 항목에 대해 물어보기 (the item page): the question waits for the assistant, whose page shows it. */
  function ask(form) {
    var text = form.querySelector("textarea").value.trim();
    var errorBox = form.querySelector("[data-error]");
    Life.showError(errorBox, "");
    if (!text) {
      Life.showError(errorBox, "질문을 입력해 주세요.");
      return;
    }
    var body = { question: text };
    if (form.dataset.itemId) body.item_id = Number(form.dataset.itemId);
    Life.busy(form.querySelector("button[type=submit]"), async function () {
      try {
        await Life.api("POST", "/api/ask", body);
        return true;
      } catch (e) {
        Life.showError(errorBox, e.message);
        return false;
      }
    }).then(function (sent) {
      if (sent) Life.go("/ask");
    });
  }

  function onSubmit(event) {
    if (!event.target.matches("[data-ask-form]")) return;
    event.preventDefault();
    ask(event.target);
  }

  function onClick(event) {
    var state = event.target.closest("[data-set-state]");
    if (state) {
      setState(state);
      return;
    }
    var kind = event.target.closest("[data-kind-hide]");
    if (kind) hideKind(kind);
  }

  /* The listeners are on the page's root: a button is looked up when it is pressed, so the page can
     be redrawn in place under it. */
  function part() {
    var root = null;
    return {
      get live() { /* asked each time the data changes: not while a marked card shows its note */
        return !(root && root.querySelector("[" + HANDLED + "]"));
      },
      mount: function (main) {
        root = main;
        root.addEventListener("click", onClick);
        root.addEventListener("submit", onSubmit);
      },
      update: function () {},
      unmount: function () {
        if (root) {
          root.removeEventListener("click", onClick);
          root.removeEventListener("submit", onSubmit);
        }
        root = null;
      },
    };
  }

  ["benefits", "wallet", "item"].forEach(function (name) {
    Life.page(name, part());
  });
})();
