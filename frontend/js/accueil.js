const welcomeSplash = document.getElementById("welcomeSplash");
const welcomeEnter = document.getElementById("welcomeEnter");
const reopenWelcome = document.getElementById("reopenWelcome");
const welcomeClose = document.getElementById("welcomeClose");
function showWelcome() {
  welcomeSplash.showModal();
  welcomeEnter.focus({ preventScroll: true });
}

reopenWelcome.addEventListener("click", showWelcome);
welcomeClose.addEventListener("click", () => welcomeSplash.close());
welcomeEnter.addEventListener("click", () => welcomeSplash.close());

function openWelcomeFromLink() {
  if (location.hash === "#bienvenue" && !welcomeSplash.open) showWelcome();
}

window.addEventListener("hashchange", openWelcomeFromLink);
openWelcomeFromLink();
