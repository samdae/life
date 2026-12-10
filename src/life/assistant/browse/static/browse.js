/* 브라우저 일 (/browse, /browse/<id>): giving the assistant a task, stopping one, deleting one.
   docs/impl/47-assistant-browse.md

   The listeners sit on the page root, so parts the shell draws again in place (Life.refresh, or by
   itself when a task's row changes in the database) need no binding again. The pages are live: the
   shell redraws them as the worker writes the task's progress and steps. */
(function () {
  "use strict";

  var Life = window.Life;
  var page = null;

  async function onSubmit(event) {
    var form = event.target.closest("[data-browse-form]");
    if (!form) return;
    event.preventDefault();
    var box = form.querySelector("[data-error]");
    Life.showError(box, "");
    var button = form.querySelector("button[type=submit]");
    var body = { goal: form.elements.goal.value, url: form.elements.url.value };
    try {
      var result = await Life.busy(button, function () { return Life.api("POST", "/api/browse", body); }, "맡기는 중");
      form.reset();
      Life.toast("맡겼어요. 끝나면 알려 드릴게요.");
      Life.go(result.url);
    } catch (e) {
      Life.showError(box, e.message);
    }
  }

  async function onClick(event) {
    var stop = event.target.closest("[data-browse-stop]");
    if (stop) {
      var box = stop.parentNode.querySelector("[data-error]");
      try {
        await Life.busy(stop, function () {
          return Life.api("POST", "/api/browse/" + stop.getAttribute("data-browse-stop") + "/stop");
        }, "멈추는 중");
        Life.refresh();
      } catch (e) {
        Life.showError(box, e.message);
      }
      return;
    }
    var del = event.target.closest("[data-browse-delete]");
    if (!del) return;
    if (!(await Life.confirm("이 브라우저 일과 기록을 지울까요? 되돌릴 수 없어요.", { ok: "지우기", danger: true }))) return;
    var errorBox = page && page.querySelector("[data-list-error]");
    try {
      await Life.api("POST", "/api/browse/" + del.getAttribute("data-browse-delete") + "/delete");
      Life.toast("지웠어요.");
      if (page && page.querySelector("[data-browse-task]")) Life.go("/browse");
      else Life.refresh();
    } catch (e) {
      Life.showError(errorBox, e.message);
    }
  }

  function bind(root) {
    unbind();
    page = root;
    root.addEventListener("submit", onSubmit);
    root.addEventListener("click", onClick);
  }

  function unbind() {
    if (!page) return;
    page.removeEventListener("submit", onSubmit);
    page.removeEventListener("click", onClick);
    page = null;
  }

  var def = {
    mount: bind,
    update: function (root) { if (root && root !== page) bind(root); },
    unmount: unbind,
  };
  Life.page("browse", def);
  Life.page("browse_task", def);
})();
