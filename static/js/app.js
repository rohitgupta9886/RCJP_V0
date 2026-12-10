/* RCJP Progressive Enhancement: Mobile Menu, Dropdowns, Reveal Animations, HTMX Swaps */
document.addEventListener("DOMContentLoaded", function () {
  const hamburger = document.getElementById("mobile-menu-toggle");
  const navBar = document.getElementById("primary-nav");
  if (hamburger && navBar) {
    hamburger.addEventListener("click", function () {
      const isOpen = navBar.classList.toggle("open");
      hamburger.setAttribute("aria-expanded", String(isOpen));
    });
  }

  const dropdownToggles = document.querySelectorAll("[data-dropdown-toggle]");
  dropdownToggles.forEach(function (btn) {
    btn.addEventListener("click", function (e) {
      e.stopPropagation();
      const targetId = btn.getAttribute("data-dropdown-toggle");
      const menu = document.getElementById(targetId);
      document.querySelectorAll(".dropdown-menu.open").forEach(function (m) {
        if (m !== menu) m.classList.remove("open");
      });
      if (menu) {
        menu.classList.toggle("open");
      }
    });
  });

  document.addEventListener("click", function () {
    document.querySelectorAll(".dropdown-menu.open").forEach(function (m) {
      m.classList.remove("open");
    });
  });

  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") {
      document.querySelectorAll(".dropdown-menu.open").forEach(function (m) {
        m.classList.remove("open");
      });
    }
  });

  // Subtle IntersectionObserver section reveal
  const reveals = document.querySelectorAll(".reveal");
  if ("IntersectionObserver" in window && reveals.length > 0) {
    const observer = new IntersectionObserver(
      function (entries) {
        entries.forEach(function (entry) {
          if (entry.isIntersecting) {
            entry.target.classList.add("is-visible");
            observer.unobserve(entry.target);
          }
        });
      },
      { threshold: 0.08 }
    );
    reveals.forEach(function (el) {
      observer.observe(el);
    });
  } else {
    reveals.forEach(function (el) {
      el.classList.add("is-visible");
    });
  }

  // HTMX-compatible progressive form partial updater
  document.querySelectorAll("[data-hx-form]").forEach(function (form) {
    form.addEventListener("submit", async function (e) {
      e.preventDefault();
      const targetSel = form.getAttribute("data-hx-target");
      const target = targetSel ? document.querySelector(targetSel) : null;
      const url = form.getAttribute("action");
      const method = (form.getAttribute("method") || "POST").toUpperCase();
      const formData = new FormData(form);
      if (target) {
        target.style.opacity = "0.6";
      }
      try {
        let fetchUrl = url;
        const opts = {
          method: method,
          headers: { "HX-Request": "true" },
        };
        if (method === "GET") {
          const params = new URLSearchParams(formData);
          fetchUrl = url + "?" + params.toString();
        } else {
          opts.body = formData;
        }
        const resp = await fetch(fetchUrl, opts);
        const html = await resp.text();
        if (target) {
          target.innerHTML = html;
          target.style.opacity = "1";
        }
      } catch (err) {
        if (target) target.style.opacity = "1";
        console.error("Partial update failed:", err);
      }
    });
  });
});
