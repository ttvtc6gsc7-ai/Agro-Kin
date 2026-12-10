const passwordInput = document.getElementById("id_password");
const passwordToggle = document.getElementById("passwordToggle");

passwordToggle.hidden = false;
passwordToggle.addEventListener("click", () => {
  const visible = passwordInput.type === "password";
  passwordInput.type = visible ? "text" : "password";
  passwordToggle.setAttribute("aria-pressed", String(visible));
  passwordToggle.querySelector("i").className = visible ? "bi bi-eye-slash" : "bi bi-eye";
});
