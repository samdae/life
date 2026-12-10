/* Reads the value of one profile input (a [data-field] element) in the shape the server expects.
   An empty input means "unknown" and is read as null.

   window.LifeFields: read(el), show(el, value), init(root). The listeners are on the document, so
   they work for inputs drawn later; a page that draws inputs calls init(root) in its mount and
   update (the server already marks the "자녀 없음" input disabled; init puts it right for inputs a
   script made). */
(function () {
  "use strict";

  var INTEGER = /^-?\d+$/;

  function number(raw) {
    var clean = raw.replace(/[,\s]/g, "");
    return INTEGER.test(clean) ? Number(clean) : raw;
  }

  function read(el) {
    var type = el.dataset.type;
    var input = el.querySelector("input:not([data-none-toggle]):not([type=radio]):not([type=checkbox]), select, textarea");
    if (type === "bool") {
      var radio = el.querySelector("input[type=radio]:checked");
      if (!radio || radio.value === "") return null;
      return radio.value === "true";
    }
    if (type === "multichoice") {
      var picked = Array.prototype.map.call(
        el.querySelectorAll("input[type=checkbox]:checked"),
        function (box) {
          return box.value;
        }
      );
      return picked.length ? picked : null;
    }
    if (type === "choice") return input.value || null;
    if (type === "int" || type === "year" || type === "money") {
      var raw = input.value.trim();
      return raw ? number(raw) : null;
    }
    if (type === "date" || type === "month") return input.value || null;
    if (type === "text" || type === "freetext") return input.value.trim() || null;
    if (type === "yearlist" || type === "intlist") {
      var toggle = el.querySelector("[data-none-toggle]");
      if (toggle && toggle.checked) return [];
      var text = input.value.trim();
      if (!text) return null;
      var parts = text.split(/[,\s]+/).filter(Boolean).map(function (p) {
        return INTEGER.test(p) ? Number(p) : p;
      });
      if (parts.every(function (p) { return typeof p === "number"; })) {
        parts.sort(function (a, b) { return a - b; });
        return parts;
      }
      return text;
    }
    return null;
  }

  function groupDigits(value) {
    return String(value).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  }

  /* Show a saved value back in its input (money gets thousands separators). */
  function show(el, value) {
    var type = el.dataset.type;
    var input = el.querySelector("input:not([data-none-toggle]):not([type=radio]):not([type=checkbox]), select, textarea");
    if (type === "money" && typeof value === "number") input.value = groupDigits(value);
  }

  document.addEventListener("change", function (event) {
    var toggle = event.target.closest("[data-none-toggle]");
    if (!toggle) return;
    var input = toggle.closest("[data-field]").querySelector("input[type=text]");
    if (toggle.checked) input.value = "";
    input.disabled = toggle.checked;
  });

  document.addEventListener("focusout", function (event) {
    var wrap = event.target.closest && event.target.closest("[data-field][data-type=money]");
    if (!wrap) return;
    var value = read(wrap);
    if (typeof value === "number") event.target.value = groupDigits(value);
  });

  function init(root) {
    (root || document).querySelectorAll("[data-none-toggle]").forEach(function (toggle) {
      var input = toggle.closest("[data-field]").querySelector("input[type=text]");
      if (input) input.disabled = toggle.checked;
    });
  }
  init();

  window.LifeFields = { read: read, show: show, init: init };
})();
