(function(){
    var b=document.getElementById("themeBtn");
    if(!b) return;
    b.addEventListener("click", function(){
      var now=document.documentElement.getAttribute("data-theme")==="dark"?"light":"dark";
      document.documentElement.setAttribute("data-theme", now);
      try { localStorage.setItem("cw-theme", now); } catch(e) {}
    });
  })();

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
