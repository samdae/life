/* Chat home: send a message, wait for the reply (and an ask's answer), apply what was ticked. */
(function () {
  "use strict";

  var Life = window.Life;
  var form = document.querySelector("[data-chat-form]");
  var input = document.getElementById("chat-input");
  var end = document.getElementById("chat-end");

  var LifeUI = window.LifeUI;
  /* a push about one turn (an app build) opens the chat at that turn */
  var aimed = /^#turn-\d+$/.test(location.hash) ? document.getElementById(location.hash.slice(1)) : null;
  if (aimed) {
    aimed.scrollIntoView({ block: "start" });
  } else if (end && document.querySelector(".bubble-me")) {
    end.scrollIntoView({ block: "end" });
  }

  function reloadAtEnd() {
    location.replace(location.pathname + "#chat-end");
    location.reload();
  }

  /* ---- files to send with the message ---- */
  var MAX_FILES = 4;
  var PHOTO_SIDE = 1600; /* longest side of a photo sent to the model */
  var picked = [];
  var fileInput = document.querySelector("[data-attach-input]");
  var fileList = document.querySelector("[data-attach-list]");
  var attachButton = document.querySelector("[data-attach-button]");

  function sizeText(bytes) {
    return bytes >= 1048576 ? (bytes / 1048576).toFixed(1) + "MB" : Math.max(1, Math.round(bytes / 1024)) + "KB";
  }

  function drawPicked() {
    fileList.textContent = "";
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
      fileList.appendChild(li);
    });
    fileList.hidden = picked.length === 0;
    attachButton.classList.toggle("is-on", picked.length > 0);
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

  if (fileInput && attachButton) {
    attachButton.addEventListener("click", function () { fileInput.click(); });
    fileInput.addEventListener("change", function () {
      var errorBox = form.querySelector("[data-error]");
      Life.showError(errorBox, "");
      Array.prototype.forEach.call(fileInput.files, function (file) {
        if (picked.length < MAX_FILES) picked.push(file);
        else Life.showError(errorBox, "파일은 한 번에 " + MAX_FILES + "개까지 올릴 수 있어요.");
      });
      fileInput.value = "";
      drawPicked();
    });
  }

  if (form) {
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      var text = input.value.trim();
      var errorBox = form.querySelector("[data-error]");
      Life.showError(errorBox, "");
      if (!text && !picked.length) {
        Life.showError(errorBox, "하고 싶은 말을 적어 주세요.");
        return;
      }
      var button = form.querySelector("button[type=submit]");
      /* an answer still on its way: send this one now (answered alongside it) or after it */
      var asked = document.querySelector("[data-turn-wait]") ? chooseWhen() : Promise.resolve("after");
      asked.then(function (when) {
        if (!when) return;
        var now = when === "now";
        Life.busy(button, async function () {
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
          } catch (e) {
            Life.showError(errorBox, e.message);
            return;
          }
          input.value = "";
          picked = [];
          reloadAtEnd();
        }); /* an icon button: the spinner alone says it is sending */
      });
    });
    input.addEventListener("keydown", function (event) {
      if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
        event.preventDefault();
        form.requestSubmit();
      }
    });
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
    return LifeUI.sheet({
      title: "아직 앞 답을 만드는 중이에요",
      body: body,
      actions: [{ label: "지금 보내기", value: "now" },
                { label: "답 받고 보내기", kind: "btn-primary", value: "after" }],
    }).closed;
  }

  document.addEventListener("click", function (event) {
    var resend = event.target.closest("[data-resend]");
    if (resend && input && form) {
      input.value = resend.dataset.resend;
      form.requestSubmit();
      return;
    }
    var example = event.target.closest("[data-say]");
    if (!example || !input) return;
    input.value = example.dataset.say;
    input.focus();
  });

  /* ---- 기획서 card: 만들기 starts a turn that makes the app ---- */
  document.addEventListener("click", function (event) {
    var button = event.target.closest("[data-plan-build]");
    if (!button) return;
    var card = button.closest(".plan-card");
    var errorBox = card && card.querySelector("[data-error]");
    Life.busy(button, async function () {
      try {
        await Life.api("POST", "/api/chat/" + encodeURIComponent(button.dataset.turnId) + "/plan/build");
      } catch (e) {
        if (errorBox) Life.showError(errorBox, e.message);
        return;
      }
      reloadAtEnd();
    }, "시작하는 중…");
  });

  /* ---- 먼저 말 거는 비서: answers to its messages ---- */
  document.addEventListener("click", async function (event) {
    var react = event.target.closest("[data-nudge-react]");
    var level = event.target.closest("[data-nudge-level]");
    var less = event.target.closest("[data-nudge-less]");
    if (!react && !level && !less) return;
    var bubble = event.target.closest("[data-nudge]");
    if (!bubble) return;
    event.preventDefault();
    var outside = react && react.dataset.nudgeReact === "acted" && /^https?:/.test(react.getAttribute("href") || "");
    if (outside) window.open(react.getAttribute("href"), "_blank", "noopener");
    try {
      if (react) {
        var item = react.closest("[data-nudge-item]");
        var kind = react.dataset.nudgeReact;
        await Life.api("POST", "/api/nudges/items/" + encodeURIComponent(item.dataset.nudgeItem) + "/react",
          { reaction: kind });
        if (kind === "acted") {
          if (react.dataset.sayNow && input && form) {
            input.value = react.dataset.sayNow;
            form.requestSubmit();
          } else if (outside) {
            /* a news article: opened outside life above, before the await (popup blockers) */
          } else if (react.getAttribute("href")) {
            location.href = react.getAttribute("href");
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
  });

  /* ---- 멈추기: a waiting answer ends now (an app build asks first: minutes of work go) ---- */
  document.querySelectorAll("[data-turn-stop]").forEach(function (button) {
    button.addEventListener("click", async function () {
      var wait = button.closest("[data-turn-wait]");
      var building = wait && !wait.querySelector("[data-build-progress]").hidden;
      if (building && !(await LifeUI.confirm("지금까지 만든 것은 남지 않아요.",
          { title: "앱 만들기를 멈출까요?", ok: "멈추기", cancel: "계속 만들기", danger: true }))) return;
      Life.busy(button, async function () {
        try {
          await Life.api("POST", "/api/chat/" + encodeURIComponent(button.dataset.turnId) + "/stop");
        } catch (e) {
          /* finished meanwhile: the reload shows the answer */
        }
        reloadAtEnd();
      }, "멈추는 중…");
    });
  });

  /* ---- 만들기 취소: drop the proposed app and its preview ---- */
  document.querySelectorAll("[data-discard]").forEach(function (button) {
    button.addEventListener("click", async function () {
      var card = button.closest("[data-apply]");
      var what = button.dataset.change ? "고치기" : "만들기";
      if (!(await LifeUI.confirm("미리보기도 지워져요. 다시 만들려면 채팅으로 다시 말하면 돼요.",
          { title: (button.dataset.name || "앱") + " " + what + "를 취소할까요?", ok: what + " 취소",
            cancel: "그대로 두기", danger: true }))) return;
      var errorBox = card.querySelector("[data-error]");
      Life.showError(errorBox, "");
      Life.busy(button, async function () {
        try {
          await Life.api("POST", "/api/chat/" + encodeURIComponent(card.dataset.turnId) + "/discard");
        } catch (e) {
          Life.showError(errorBox, e.message);
          return;
        }
        reloadAtEnd();
      }, "취소하는 중…");
    });
  });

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
  document.querySelectorAll(".build-bar[data-percent]").forEach(function (bar) {
    var fill = bar.firstElementChild; /* CSP: no inline style in the page, so the width is set here */
    fill.style.transition = "none"; /* where it is now, not grown from 0 */
    fill.style.width = bar.dataset.percent + "%";
    void fill.offsetWidth;
    fill.style.transition = "";
  });

  /* ---- wait for a reply or for an ask's answer ---- */
  var waits = [];
  document.querySelectorAll("[data-turn-wait]").forEach(function (el) {
    waits.push({ url: "/api/chat/" + encodeURIComponent(el.dataset.turnId), el: el });
  });
  document.querySelectorAll("[data-ask-wait]").forEach(function (el) {
    waits.push({ url: "/api/ask/" + encodeURIComponent(el.dataset.askId), el: el });
  });
  if (waits.length) {
    var timer = setInterval(async function () {
      for (var i = 0; i < waits.length; i++) {
        try {
          var row = await Life.api("GET", waits[i].url);
          if (row.status === "done" || row.status === "error") {
            clearInterval(timer);
            reloadAtEnd();
            return;
          }
          var line = waits[i].el.querySelector("[data-turn-progress]") || waits[i].el;
          if (row.progress && line.textContent !== row.progress) {
            line.textContent = row.progress; /* an app build says what it is doing */
          }
          if (row.stage) drawStage(waits[i].el, row.stage);
        } catch (e) {
          /* keep polling: a short network gap should not stop the page */
        }
      }
    }, 2000);
  }

  /* ---- apply the ticked proposals of a turn ---- */
  document.querySelectorAll("[data-apply]").forEach(function (card) {
    card.addEventListener("submit", function (event) {
      event.preventDefault();
      var body = { fields: [], questions: [], records: [], actions: [], build: card.hasAttribute("data-build"),
                   seed: false, finish: false };
      var unnamed = null; /* a ticked action that wants its name typed, and the name is not there */
      card.querySelectorAll("input[type=checkbox]:checked").forEach(function (box) {
        var kind = box.dataset.kind;
        if (kind === "field") body.fields.push(box.value);
        else if (kind === "question") body.questions.push(Number(box.value));
        else if (kind === "record") body.records.push(Number(box.value));
        else if (kind === "seed") body.seed = true;
        else if (kind === "finish") body.finish = true;
        else if (kind === "action") {
          var pick = { index: Number(box.value) };
          var typed = card.querySelector('[data-action-typed="' + box.value + '"]');
          if (typed) {
            pick.typed = typed.value.trim();
            if (pick.typed !== typed.dataset.typeName) unnamed = unnamed || typed;
          }
          body.actions.push(pick);
        }
      });
      var sharedBox = card.querySelector("input[data-kind=shared]");
      if (sharedBox) body.shared = sharedBox.checked;
      var errorBox = card.querySelector("[data-error]");
      Life.showError(errorBox, "");
      if (unnamed) {
        Life.showError(errorBox, "'" + unnamed.dataset.typeName + "'을(를) 그대로 적어야 할 수 있어요. 하지 않으려면 표시를 꺼 주세요.");
        unnamed.focus();
        return;
      }
      var button = card.querySelector("button[type=submit]");
      Life.busy(button, async function () {
        try {
          var result = await Life.api("POST", "/api/chat/" + encodeURIComponent(card.dataset.turnId) + "/apply", body);
          if (result.app_id && body.build) {
            location.assign("/apps/" + encodeURIComponent(result.app_id) + (card.hasAttribute("data-needs-accounts") ? "#accounts" : ""));
            return;
          }
          if (result.finished) {
            location.assign("/apps/" + encodeURIComponent(result.finished));
            return;
          }
        } catch (e) {
          Life.showError(errorBox, e.message);
          return;
        }
        reloadAtEnd();
      }, body.build ? "만드는 중…" : "적용하는 중…");
    });
  });

  /* ---- answer the questions asked before an app is made: they go back as one message ---- */
  document.querySelectorAll("[data-clarify]").forEach(function (card) {
    card.addEventListener("submit", function (event) {
      event.preventDefault();
      var lines = [card.dataset.request];
      card.querySelectorAll("[data-q]").forEach(function (q) {
        var picked = [];
        if (q.dataset.kind === "text") {
          var input = q.querySelector("[data-q-text]");
          if (input && input.value.trim()) picked.push(input.value.trim());
        } else {
          q.querySelectorAll("input:checked").forEach(function (box) { picked.push(box.value); });
        }
        lines.push("- " + q.dataset.text + " " + (picked.length ? picked.join(", ") : "(넘김)"));
      });
      var extra = card.querySelector("[data-extra]");
      if (extra && extra.value.trim()) lines.push("- 더 바라는 것: " + extra.value.trim());
      var errorBox = card.querySelector("[data-error]");
      Life.showError(errorBox, "");
      Life.busy(card.querySelector("button[type=submit]"), async function () {
        try {
          await Life.api("POST", "/api/chat", { message: lines.join("\n").slice(0, 2000) });
        } catch (e) {
          Life.showError(errorBox, e.message);
          return;
        }
        reloadAtEnd();
      }, "보내는 중…");
    });
  });
})();
