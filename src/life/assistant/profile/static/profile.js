/* 프로필 (/profile): the form sends only the fields that changed. An empty input is sent as null
   (unknown). Reading and showing one input is fields.js (window.LifeFields), shared with the
   benefits' questions page.

   The one listener sits on the page (root) and finds the form's elements when the form is sent, so
   a part of the page the shell drew again in place (Life.refresh, or by itself when the member's
   data changed) needs no binding again, and what was typed in the other inputs stays. */
(function () {
  "use strict";

  var Life = window.Life;

  var page = null; /* the page's root while the profile is shown: where the listener sits */

  function fieldsOf(scope) {
    return Array.prototype.slice.call(scope.querySelectorAll("[data-field]"));
  }

  function setUpFields(root) {
    /* fields.js sets its inputs up when it loads; once it offers init(root), inputs that came
       without a full load (a page swapped in, a part drawn again) are set up here too. */
    if (window.LifeFields && window.LifeFields.init) window.LifeFields.init(root);
  }

  function say(form, text) {
    form.querySelector("[data-save-msg]").textContent = text;
  }

  function clearErrors(form) {
    form.querySelectorAll("[data-error-for]").forEach(function (box) {
      box.hidden = true;
      box.textContent = "";
    });
  }

  function updateCounts(form) {
    form.querySelectorAll("[data-group]").forEach(function (group) {
      var all = fieldsOf(group);
      var filled = all.filter(function (el) {
        return window.LifeFields.read(el) !== null;
      }).length;
      group.querySelector("[data-group-count]").textContent = filled + "/" + all.length;
    });
  }

  function showErrors(form, errors) {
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
    var shareBox = page && page.querySelector("[data-share]");
    if (!shareBox || !share) return;
    shareBox.querySelector("[data-share-bar]").value = share.percent;
    shareBox.querySelector("[data-share-pct]").textContent = "내 정보 " + share.percent + "%";
    shareBox.querySelector("[data-share-text]").textContent = share.text;
  }

  function save(form) {
    var Fields = window.LifeFields;
    clearErrors(form);
    say(form, "");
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
      say(form, "바꾼 내용이 없어요.");
      return;
    }
    /* While the button is busy the shell draws nothing again, so the form and the inputs read
       above are still the ones on the page when the answer comes. */
    Life.busy(
      form.querySelector("button[type=submit]"),
      async function () {
        try {
          var result = await Life.api("PUT", "/api/profile", { values: changes });
          var saved = result.saved || {};
          keys.forEach(function (key) {
            var value = key in saved ? saved[key] : changes[key];
            elements[key].dataset.initial = JSON.stringify(value === undefined ? null : value);
            Fields.show(elements[key], value);
          });
          updateCounts(form);
          showShare(result.share);
          say(form, keys.length + "개 항목을 저장했어요.");
          Life.toast("저장했어요.");
        } catch (e) {
          if (e.data && e.data.errors) {
            showErrors(form, e.data.errors);
            say(form, "입력한 값을 확인해 주세요.");
          } else {
            say(form, e.message);
          }
        }
      },
      "저장 중…"
    );
  }

  function onSubmit(event) {
    var form = event.target;
    if (form.id !== "profile-form") return;
    event.preventDefault();
    save(form);
  }

  function unbind() {
    if (page) page.removeEventListener("submit", onSubmit);
    page = null;
  }

  function bind(root) {
    unbind();
    page = root;
    root.addEventListener("submit", onSubmit);
  }

  Life.page("profile", {
    mount: function (root) {
      bind(root);
      setUpFields(root);
    },
    /* Parts of the page were drawn again in place. The listener is on the page itself, so only the
       inputs that are new need their setting up. */
    update: function (root) {
      if (root && root !== page) bind(root);
      if (page) setUpFields(page);
    },
    unmount: function () {
      unbind();
    },
  });
})();
