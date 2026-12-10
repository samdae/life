/* 프로필 (/profile): the form sends only the fields that changed. An empty input is sent as null
   (unknown). Reading and showing one input is fields.js (window.LifeFields), shared with the
   benefits' questions page. */
(function () {
  "use strict";

  var Life = window.Life;

  function fieldsOf(scope) {
    return Array.prototype.slice.call(scope.querySelectorAll("[data-field]"));
  }

  function mountForm(root) {
    var form = root.querySelector("#profile-form");
    if (!form) return;
    var Fields = window.LifeFields;
    var message = form.querySelector("[data-save-msg]");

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
          return Fields.read(el) !== null;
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

    /* The 채운 정도 card above the form: the server's answer says how far the profile is now. */
    function showShare(share) {
      var shareBox = root.querySelector("[data-share]");
      if (!shareBox || !share) return;
      shareBox.querySelector("[data-share-bar]").value = share.percent;
      shareBox.querySelector("[data-share-pct]").textContent = "내 정보 " + share.percent + "%";
      shareBox.querySelector("[data-share-text]").textContent = share.text;
    }

    form.addEventListener("submit", function (event) {
      event.preventDefault();
      var button = form.querySelector("button[type=submit]");
      clearErrors();
      message.textContent = "";
      var changes = {};
      var elements = {};
      fieldsOf(form).forEach(function (el) {
        var value = Fields.read(el);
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
      Life.busy(
        button,
        async function () {
          try {
            var result = await Life.api("PUT", "/api/profile", { values: changes });
            var saved = result.saved || {};
            keys.forEach(function (key) {
              var value = key in saved ? saved[key] : changes[key];
              elements[key].dataset.initial = JSON.stringify(value === undefined ? null : value);
              Fields.show(elements[key], value);
            });
            updateCounts();
            showShare(result.share);
            message.textContent = keys.length + "개 항목을 저장했어요.";
            Life.toast("저장했어요.");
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
  }

  Life.page("profile", {
    mount: function (root) {
      /* fields.js sets its inputs up when it loads; once it offers init(root), a page shown without
         a full load is set up here too. */
      if (window.LifeFields && window.LifeFields.init) window.LifeFields.init(root);
      mountForm(root);
    },
    unmount: function () {
      /* nothing runs on: the listeners sit on the form and go with it */
    },
  });
})();
