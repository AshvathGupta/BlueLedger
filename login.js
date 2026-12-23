const form = document.querySelector("#login-form");
const password = document.querySelector("#password");
const show = document.querySelector("#show-password");
const error = document.querySelector("#login-error");
const submit = form.querySelector("button[type=submit]");

show.addEventListener("click", () => {
  const visible = password.type === "password";
  password.type = visible ? "text" : "password";
  show.textContent = visible ? "Hide" : "Show";
  show.setAttribute("aria-pressed", String(visible));
});

form.addEventListener("submit", async event => {
  event.preventDefault();
  error.hidden = true;
  submit.disabled = true;
  submit.textContent = "Signing in…";
  try {
    const response = await fetch("/login", {
      method: "POST", credentials: "same-origin", cache: "no-store",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        username: document.querySelector("#username").value,
        password: password.value,
        remember: document.querySelector("#remember").checked
      })
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "Sign-in failed.");
    password.value = "";
    location.replace("/");
  } catch (failure) {
    error.textContent = failure.message === "Failed to fetch"
      ? "Could not reach BlueLedger. Please try again." : failure.message;
    error.hidden = false;
  } finally {
    submit.disabled = false;
    submit.textContent = "Sign in";
  }
});
