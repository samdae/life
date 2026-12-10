/* The chat page, its conversation: send a message (with files) and wait for the reply (and an
   ask's answer). The cards under a reply are chat-cards.js, the assistant's own messages
   chat-nudges.js: each is a part of the page "chat".
   Everything one showing holds is inside show(root): its listeners sit on root and elements are
   looked up when they are needed, so the page can be redrawn in place under it (update); leaving
   takes the listeners off and stops the polling. */
(function () {
  "use strict";

  var Life = window.Life;
  var MAX_FILES = 4;
  var PHOTO_SIDE = 1600; /* longest side of a photo sent to the model */
  var POLL_MS = 2000;
  var REDRAW_MS = 10000; /* how long a redraw that was asked for is waited for before asking again */
  var END = "#chat-end";
  var SETTLE_MS = 2500; /* how long the page keeps its place while photos and previews still grow */
  var SHORT_REPLY = 160; /* a reply this tall or less stays in view above the questions under it */
  var MOVES = ["wheel", "touchstart", "keydown"]; /* the member moving the page first: the place is theirs */

  /* What the page's parts share. It holds nothing. */
  var LifeChat = (window.LifeChat = {
    /* Show the chat again from its end (what was just sent or answered), not at ?say= or #turn-N:
       the address says so, and the conversation scrolls there once the page is drawn (update, or
       mount when the page is drawn anew). Call it when nothing is busy any more. */
    refreshAtEnd: function () {
      history.replaceState(history.state, "", location.pathname + END);
      Life.refresh();
    },
    /* Put words in the input; `now` sends them as they are. */
    say: function (root, text, now) {
      var input = root.querySelector("#chat-input");
      var form = root.querySelector("[data-chat-form]");
      if (!input || (now && !form)) return;
      input.value = text;
      if (now) form.requestSubmit();
      else input.focus();
    },
  });

  function sizeText(bytes) {
    return bytes >= 1048576 ? (bytes / 1048576).toFixed(1) + "MB" : Math.max(1, Math.round(bytes / 1024)) + "KB";
  }

  /* A photo goes as a JPEG at most PHOTO_SIDE on its longest side: smaller to send and to read,
     and the re-drawing drops the location the phone stored in it. Kept as it is when the browser
     cannot draw it (the server still takes JPEG, PNG, WEBP and GIF). */
  async function shrink(file) {
    if (!/^image\//.test(file.type) || file.type === "image/gif" || !window.createImageBitmap) return file;
    var bitmap;
    try {
      bitmap = await createImageBitmap(file, { imageOrientation: "from-image" });
    } catch (e) {
      return file;
    }
    var scale = Math.min(1, PHOTO_SIDE / Math.max(bitmap.width, bitmap.height));
    var canvas = document.createElement("canvas");
    canvas.width = Math.round(bitmap.width * scale);
    canvas.height = Math.round(bitmap.height * scale);
    var ctx = canvas.getContext("2d");
    ctx.fillStyle = "#fff"; /* a transparent PNG becomes white, not black */
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    if (bitmap.close) bitmap.close();
    var blob = await new Promise(function (resolve) { canvas.toBlob(resolve, "image/jpeg", 0.85); });
    if (!blob || (blob.size >= file.size && scale === 1 && file.type === "image/jpeg")) return file;
    return new File([blob], file.name.replace(/\.[^.]+$/, "") + ".jpg", { type: "image/jpeg" });
  }

  /* Resolves "now", "after" or null (closed). */
  function chooseWhen() {
    var body = document.createElement("div");
    [["답 받고 보내기", "앞 답이 나온 뒤에 그 내용까지 보고 이어서 답해요."],
     ["지금 보내기", "앞 답을 기다리지 않고 바로 답해요. 앞 답 내용은 모르고 답해요."]].forEach(function (pair) {
      var p = document.createElement("p");
      var strong = document.createElement("strong");
      strong.textContent = pair[0];
      p.append(strong, " " + pair[1]);
      body.appendChild(p);
    });
    return window.LifeUI.sheet({
      title: "아직 앞 답을 만드는 중이에요",
      body: body,
      actions: [{ label: "지금 보내기", value: "now" },
                { label: "답 받고 보내기", kind: "btn-primary", value: "after" }],
    }).closed;
  }

  /* ---- an app build's progress bar ---- */
  function drawStage(wait, stage) {
    var box = wait.querySelector("[data-build-progress]");
    if (!box || !stage) return;
    box.hidden = false;
    var bar = box.querySelector(".build-bar");
    bar.dataset.percent = stage.percent;
    bar.setAttribute("aria-valuenow", String(Math.round(stage.percent)));
    bar.firstElementChild.style.width = stage.percent + "%";
    box.querySelectorAll("[data-step]").forEach(function (el) {
      var n = Number(el.dataset.step);
      el.classList.toggle("is-done", n < stage.step);
      el.classList.toggle("is-now", n === stage.step);
    });
    var elapsed = box.querySelector("[data-build-elapsed]");
    if (elapsed) elapsed.textContent = stage.elapsed_text || "";
  }

  /* One showing of the page: {leave, update}. */
  function show(root) {
    var picked = []; /* files to send with the message */
    var timer = null;
    var gone = false; /* the page has left: an answer still on its way changes nothing */
    var askedAt = 0; /* when this showing asked for the page to be drawn again; 0 once it was */
    var offs = [];

    function find(selector) { return root.querySelector(selector); }
    function on(type, handler) {
      root.addEventListener(type, handler);
      offs.push(function () { root.removeEventListener(type, handler); });
    }
    function refreshAtEnd() {
      if (gone) return;
      askedAt = Date.now();
      LifeChat.refreshAtEnd();
    }
    /* Where the conversation is shown from: the questions of an app build that wait for answers
       start at the top, under the floating header (with the reply that asks them when it is short);
       anything else shows the end. */
    function placeOnce() {
      var clarify = root.querySelectorAll("[data-clarify]");
      clarify = clarify.length ? clarify[clarify.length - 1] : null;
      if (clarify) {
        var key = (clarify.getAttribute("data-key") || "").replace(/-clarify$/, "-reply");
        var reply = key ? root.querySelector('[data-key="' + key + '"]') : null;
        var top = reply && reply.offsetHeight <= SHORT_REPLY ? reply : clarify;
        top.scrollIntoView({ block: "start" });
        return;
      }
      var end = find(END);
      if (end) end.scrollIntoView({ block: "end" });
    }
    /* Photos, previews of apps and fonts still change the height for a moment: the place is kept
       until then, unless the member scrolls first. */
    var settling = null;
    function place() {
      placeOnce();
      if (settling) settling.stop();
      var chat = find("#chat");
      if (!chat || !window.ResizeObserver) return;
      var done = false;
      var observer = new ResizeObserver(function () { if (!done) placeOnce(); });
      function stop() {
        if (done) return;
        done = true;
        observer.disconnect();
        clearTimeout(timeout);
        MOVES.forEach(function (type) { root.removeEventListener(type, stop); });
        settling = null;
      }
      var timeout = setTimeout(stop, SETTLE_MS);
      MOVES.forEach(function (type) { root.addEventListener(type, stop, { passive: true }); });
      observer.observe(chat);
      settling = { stop: stop };
    }

    /* ---- files to send with the message ---- */
    function drawPicked() {
      var list = find("[data-attach-list]");
      var button = find("[data-attach-button]");
      if (!list || !button) return;
      list.textContent = "";
      picked.forEach(function (file, i) {
        var li = document.createElement("li");
        var name = document.createElement("span");
        name.className = "attach-name";
        name.textContent = (/^image\//.test(file.type) ? "🖼️ " : "📄 ") + file.name;
        var size = document.createElement("span");
        size.className = "meta-text";
        size.textContent = sizeText(file.size);
        var drop = document.createElement("button");
        drop.type = "button";
        drop.setAttribute("aria-label", file.name + " 빼기");
        drop.textContent = "✕";
        drop.addEventListener("click", function () {
          picked.splice(i, 1);
          drawPicked();
        });
        li.append(name, size, drop);
        list.appendChild(li);
      });
      list.hidden = picked.length === 0;
      button.classList.toggle("is-on", picked.length > 0);
    }

    on("change", function (event) {
      var fileInput = event.target;
      var form = find("[data-chat-form]");
      if (!fileInput.matches("[data-attach-input]") || !form) return;
      var errorBox = form.querySelector("[data-error]");
      Life.showError(errorBox, "");
      Array.prototype.forEach.call(fileInput.files, function (file) {
        if (picked.length < MAX_FILES) picked.push(file);
        else Life.showError(errorBox, "파일은 한 번에 " + MAX_FILES + "개까지 올릴 수 있어요.");
      });
      fileInput.value = "";
      drawPicked();
    });

    /* ---- the message ---- */
    function send(form) {
      var input = find("#chat-input");
      var text = input.value.trim();
      var errorBox = form.querySelector("[data-error]");
      Life.showError(errorBox, "");
      if (!text && !picked.length) {
        Life.showError(errorBox, "하고 싶은 말을 적어 주세요.");
        return;
      }
      var button = form.querySelector("button[type=submit]");
      /* an answer still on its way: send this one now (answered alongside it) or after it */
      var asked = find("[data-turn-wait]") ? chooseWhen() : Promise.resolve("after");
      asked.then(function (when) {
        if (!when || gone) return;
        var now = when === "now";
        Life.busy(button, async function () { /* an icon button: the spinner alone says it is sending */
          try {
            if (picked.length) {
              var body = new FormData();
              body.append("message", text);
              if (now) body.append("now", "1");
              for (var i = 0; i < picked.length; i++) {
                var file = await shrink(picked[i]);
                body.append("files", file, file.name);
              }
              await Life.api("POST", "/api/chat/files", body);
            } else {
              await Life.api("POST", "/api/chat", { message: text, now: now });
            }
            return true;
          } catch (e) {
            Life.showError(errorBox, e.message);
            return false;
          }
        }).then(function (sent) {
          if (!sent) return;
          input.value = ""; /* the box and the picked files stay on the page when it is redrawn in place */
          picked = [];
          drawPicked();
          refreshAtEnd();
        });
      });
    }

    on("submit", function (event) {
      if (!event.target.matches("[data-chat-form]")) return;
      event.preventDefault();
      send(event.target);
    });
    on("keydown", function (event) {
      if (event.target.id !== "chat-input") return;
      if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
        event.preventDefault();
        var form = find("[data-chat-form]");
        if (form) form.requestSubmit();
      }
    });

    /* ---- 멈추기: a waiting answer ends now (an app build asks first: minutes of work go) ---- */
    async function stopTurn(button) {
      var wait = button.closest("[data-turn-wait]");
      var building = wait && !wait.querySelector("[data-build-progress]").hidden;
      if (building && !(await window.LifeUI.confirm("지금까지 만든 것은 남지 않아요.",
          { title: "앱 만들기를 멈출까요?", ok: "멈추기", cancel: "계속 만들기", danger: true }))) return;
      Life.busy(button, async function () {
        try {
          await Life.api("POST", "/api/chat/" + encodeURIComponent(button.dataset.turnId) + "/stop");
        } catch (e) {
          /* finished meanwhile: the refresh shows the answer */
        }
      }, "멈추는 중…").then(refreshAtEnd);
    }

    var CLICKS = [
      ["[data-attach-button]", function () {
        var fileInput = find("[data-attach-input]");
        if (fileInput) fileInput.click();
      }],
      ["[data-resend]", function (el) { LifeChat.say(root, el.dataset.resend, true); }],
      ["[data-say]", function (el) { LifeChat.say(root, el.dataset.say, false); }],
      ["[data-turn-stop]", stopTurn],
    ];
    on("click", function (event) {
      for (var i = 0; i < CLICKS.length; i++) {
        var el = event.target.closest(CLICKS[i][0]);
        if (el && root.contains(el)) {
          CLICKS[i][1](el);
          return;
        }
      }
    });

    /* The bar of a build under way starts where it is now, not grown from 0. (CSP: no inline style
       in the page, so the width is set here; a bar that has its width is left to the polling.) */
    function drawBars() {
      root.querySelectorAll(".build-bar[data-percent]").forEach(function (bar) {
        var fill = bar.firstElementChild;
        if (!fill || fill.style.width) return;
        fill.style.transition = "none";
        fill.style.width = bar.dataset.percent + "%";
        void fill.offsetWidth;
        fill.style.transition = "";
      });
    }

    /* ---- wait for a reply or for an ask's answer ---- */
    function waits() {
      var list = [];
      root.querySelectorAll("[data-turn-wait]").forEach(function (el) {
        list.push({ url: "/api/chat/" + encodeURIComponent(el.dataset.turnId), el: el });
      });
      root.querySelectorAll("[data-ask-wait]").forEach(function (el) {
        list.push({ url: "/api/ask/" + encodeURIComponent(el.dataset.askId), el: el });
      });
      return list;
    }
    function stopPolling() {
      if (timer) clearInterval(timer);
      timer = null;
    }
    async function look() {
      var list = waits();
      if (!list.length) {
        stopPolling(); /* update starts it again when something waits */
        return;
      }
      if (Date.now() - askedAt < REDRAW_MS) return; /* the page is being drawn again */
      for (var i = 0; i < list.length; i++) {
        try {
          var row = await Life.api("GET", list[i].url);
          if (gone) return;
          if (row.status === "done" || row.status === "error") {
            /* the page drawn again has the answer in the waiting box's place; if it does not
               come (the network), the look after REDRAW_MS asks once more */
            refreshAtEnd();
            return;
          }
          var line = list[i].el.querySelector("[data-turn-progress]") || list[i].el;
          if (row.progress && line.textContent !== row.progress) {
            line.textContent = row.progress; /* an app build says what it is doing */
          }
          if (row.stage) drawStage(list[i].el, row.stage);
        } catch (e) {
          /* keep polling: a short network gap should not stop the page */
        }
      }
    }
    function poll() {
      if (!timer && !gone && waits().length) timer = setInterval(look, POLL_MS);
    }

    /* a push or a notice opens the chat at one turn (an app build) or at one of the assistant's
       own messages; any other address shows the end */
    function start() {
      var aimed = /^#(turn|nudge)-\d+$/.test(location.hash) ? find(location.hash) : null;
      if (aimed) aimed.scrollIntoView({ block: "start" });
      else place();
      return true;
    }
    drawBars();
    poll();

    return {
      /* the shell drew this page anew (a full load, or swapped in) and asks where it starts */
      start: start,
      /* the page was redrawn in place (Life.refresh): unchanged elements are the same nodes, the
         rest is new */
      update: function () {
        askedAt = 0;
        drawPicked();
        drawBars();
        poll();
        if (location.hash === END) place();
      },
      leave: function () {
        gone = true;
        if (settling) settling.stop();
        stopPolling();
        offs.forEach(function (off) { off(); });
        picked = [];
      },
    };
  }

  /* previews of a proposed app: appframe.js (loaded before this script) attaches them itself */
  var shown = null; /* the showing on screen; nothing else is kept from one showing to the next */
  Life.page("chat", {
    live: false, /* the page polls its own turns: it is not refreshed underneath */
    mount: function (root) {
      shown = show(root);
    },
    start: function () {
      return shown ? shown.start() : false;
    },
    update: function () {
      if (shown) shown.update();
    },
    unmount: function () {
      if (shown) shown.leave();
      shown = null;
    },
  });
})();
