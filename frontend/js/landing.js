// Menu déroulant de la page d'accueil sur les écrans étroits.
const menuToggle = document.getElementById("landingMenuToggle");
const landingNav = document.getElementById("landingNav");

menuToggle?.addEventListener("click", () => {
  const isOpen = landingNav.classList.toggle("open");
  menuToggle.setAttribute("aria-expanded", String(isOpen));
  menuToggle.setAttribute("aria-label", isOpen ? "Fermer la navigation" : "Ouvrir la navigation");
});

landingNav?.querySelectorAll('a[href^="#"]').forEach(link => {
  link.addEventListener("click", () => {
    landingNav.classList.remove("open");
    menuToggle?.setAttribute("aria-expanded", "false");
    menuToggle?.setAttribute("aria-label", "Ouvrir la navigation");
  });
});

// Année du pied de page calculée automatiquement.
document.getElementById("currentYear").textContent = new Date().getFullYear();

// Révèle les sections lorsqu'elles entrent dans la fenêtre, sans dépendance d'animation externe.
const revealItems = document.querySelectorAll(".reveal");
if ("IntersectionObserver" in window) {
  const revealObserver = new IntersectionObserver(entries => {
    entries.forEach(entry => {
      if (!entry.isIntersecting) return;
      entry.target.classList.add("is-visible");
      revealObserver.unobserve(entry.target);
    });
  }, { threshold: 0.14 });
  revealItems.forEach(item => revealObserver.observe(item));
} else {
  revealItems.forEach(item => item.classList.add("is-visible"));
}

document.addEventListener("keydown", event => {
  if (event.key === "Escape" && landingNav.classList.contains("open")) {
    menuToggle.click();
    menuToggle.focus();
  }
});
