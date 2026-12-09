/* Profile form: sends only the fields that changed. An empty input is sent as null (unknown). */
(function () {
  "use strict";

  var form = document.getElementById("profile-form");
  if (!form) return;
  var message = form.querySelector("[data-save-msg]");

  function fieldsOf(root) {
    return Array.prototype.slice.call(root.querySelectorAll("[data-field]"));
  }

  function clearErrors() {
    form.querySelectorAll("[data-error-for]").forEach(function (box) {
      box.hidden = true;
      box.textContent = "";
    });
  }

  function updateCounts() {
    form.querySelectorAll("[data-group]").forEach(function (group) {
      var all = fieldsOf(group);
      var filled = all.filter(function (el) {
        return window.LifeFields.read(el) !== null;
      }).length;
      group.querySelector("[data-group-count]").textContent = filled + "/" + all.length;
    });
  }

  function showErrors(errors) {
    var first = null;
    Object.keys(errors).forEach(function (key) {
      var box = form.querySelector('[data-error-for="' + key + '"]');
      if (!box) return;
      box.textContent = errors[key];
      box.hidden = false;
      var details = box.closest("details");
      if (details) details.open = true;
      if (!first) first = box;
    });
    if (first) {
      var wrap = first.closest("[data-field]");
      var focusable = wrap && wrap.querySelector("input, select, textarea");
      if (focusable) focusable.focus();
      first.scrollIntoView({ block: "center" });
    }
  }

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    var button = form.querySelector("button[type=submit]");
    clearErrors();
    message.textContent = "";
    var changes = {};
    var elements = {};
    fieldsOf(form).forEach(function (el) {
      var value = window.LifeFields.read(el);
      if (JSON.stringify(value) !== el.dataset.initial) {
        changes[el.dataset.key] = value;
        elements[el.dataset.key] = el;
      }
    });
    var keys = Object.keys(changes);
    if (!keys.length) {
      message.textContent = "바꾼 내용이 없어요.";
      return;
    }
    window.Life.busy(
      button,
      async function () {
        try {
          var result = await window.Life.api("PUT", "/api/profile", { values: changes });
          var saved = result.saved || {};
          keys.forEach(function (key) {
            var value = key in saved ? saved[key] : changes[key];
            elements[key].dataset.initial = JSON.stringify(value === undefined ? null : value);
            window.LifeFields.show(elements[key], value);
          });
          updateCounts();
          var shareBox = document.querySelector("[data-share]");
          if (shareBox && result.share) {
            shareBox.querySelector("[data-share-bar]").value = result.share.percent;
            shareBox.querySelector("[data-share-pct]").textContent = "내 정보 " + result.share.percent + "%";
            shareBox.querySelector("[data-share-text]").textContent = result.share.text;
          }
          message.textContent = keys.length + "개 항목을 저장했어요.";
          window.Life.toast("저장했어요.");
        } catch (e) {
          if (e.data && e.data.errors) {
            showErrors(e.data.errors);
            message.textContent = "입력한 값을 확인해 주세요.";
          } else {
            message.textContent = e.message;
          }
        }
      },
      "저장 중…"
    );
  });
})();
