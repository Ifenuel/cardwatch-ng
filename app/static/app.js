(function(){
    var b=document.getElementById("themeBtn");
    if(!b) return;
    b.addEventListener("click", function(){
      var now = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
      document.documentElement.setAttribute("data-theme", now);
      try { localStorage.setItem("cw-theme", now); } catch(e) {}
    });
  })();

(function(){
    var KEY = "cw-notice";
    var PATTERNS = [
      [/^\/cards$/, "Card added. It is on the list now."],
      [/^\/cards\/[^/]+\/freeze$/, "Freeze sent. The card is frozen now."],
      [/^\/cards\/[^/]+\/notices$/, "Debit notice sent. The next charge must match its amount."],
      [/^\/cards\/notices\/\d+\/cancel$/, "Notice cancelled. The next charge from this merchant will be declined."],
      [/^\/cards\/[^/]+\/block-merchant$/, "Merchant blocked on this card only."],
      [/^\/cards\/[^/]+\/holder-code$/, "Code made. Give it to the card holder now. It is shown once."],
      [/^\/mycard\/freeze$/, "Card frozen. Every charge is declined now."],
      [/^\/mycard\/notices\/\d+\/cancel$/, "Debit cancelled. The next charge from this merchant will be declined."],
      [/^\/mycard\/block-merchant$/, "Merchant blocked on your card only."],
      [/^\/guard\/mandates\/\d+\/cancel$/, "Mandate cancelled. A cancelled mandate cannot be charged again."],
      [/^\/guard\/mandates$/, "Mandate created. It is in the list below."],
      [/^\/sandbox$/, "Key issued. Copy it now. It is shown once."],
      [/^\/sandbox\/reset$/, "Sandbox reset. Every demo card is back to its first state."],
      [/^\/try$/, "Answer ready. Read the decision below."],
      [/^\/guard$/, "Answer ready. Read the decision below."]
    ];

    function show(text) {
      var box = document.getElementById("toast");
      var label = document.getElementById("toastText");
      if (!box || !label) return;
      label.textContent = text;
      box.hidden = false;
      requestAnimationFrame(function(){ box.classList.add("on"); });
      clearTimeout(show._timer);
      show._timer = setTimeout(function(){
        box.classList.remove("on");
        setTimeout(function(){ box.hidden = true; }, 300);
      }, 5200);
    }

    document.addEventListener("submit", function(event){
      var form = event.target;
      if (!form || !form.getAttribute) return;
      var action = form.getAttribute("action") || "";
      for (var i = 0; i < PATTERNS.length; i++) {
        if (PATTERNS[i][0].test(action)) {
          try { sessionStorage.setItem(KEY, PATTERNS[i][1]); } catch (e) {}
          return;
        }
      }
    });

    document.addEventListener("DOMContentLoaded", function(){
      var pending = null;
      try { pending = sessionStorage.getItem(KEY); sessionStorage.removeItem(KEY); } catch (e) {}
      if (pending) { show(pending); }

      var result = document.querySelector(".result");
      if (!result) return;

      var decision = result.querySelector(".decision");
      if (decision) {
        var codes = [];
        var nodes = result.querySelectorAll(".reasons .code");
        for (var i = 0; i < nodes.length; i++) { codes.push(nodes[i].textContent.trim()); }
        var word = decision.textContent.trim() === "APPROVE" ? "Approved" : "Declined";
        show(word + (codes.length ? " \u00b7 " + codes.join(" ") : "") + ". The full answer is below.");
      } else {
        var failure = result.querySelector(".status");
        if (failure) { show(failure.textContent.trim()); }
      }

      result.scrollIntoView({ block: "center", behavior: "smooth" });
    });
  })();

/* Closing the message, without an onclick attribute, so the content policy can stay strict. */
document.addEventListener("click", function(event){
  var close = event.target.closest && event.target.closest("[data-dismiss]");
  if (!close) return;
  var box = document.getElementById("toast");
  if (box) { box.hidden = true; box.classList.remove("on"); }
});

// Phone menu: open and close the folded links.
(function () {
  var button = document.getElementById("menuBtn");
  var links = document.getElementById("navLinks");
  if (!button || !links) return;
  button.addEventListener("click", function () {
    var open = links.classList.toggle("open");
    button.setAttribute("aria-expanded", open ? "true" : "false");
  });
  links.addEventListener("click", function (event) {
    if (event.target.tagName === "A") {
      links.classList.remove("open");
      button.setAttribute("aria-expanded", "false");
    }
  });
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape") {
      links.classList.remove("open");
      button.setAttribute("aria-expanded", "false");
    }
  });
})();
