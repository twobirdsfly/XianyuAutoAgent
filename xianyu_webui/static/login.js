const form = document.querySelector("#login-form");
const message = document.querySelector("#login-message");

function setMessage(text, tone = "") {
  message.textContent = text;
  message.dataset.tone = tone;
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  setMessage("正在登录...");
  const button = form.querySelector("button");
  button.disabled = true;
  try {
    const response = await fetch("/api/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      body: JSON.stringify({
        username: document.querySelector("#username").value,
        password: document.querySelector("#password").value,
      }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(data.detail || "登录失败");
    }
    window.location.href = "/";
  } catch (error) {
    setMessage(error.message, "error");
  } finally {
    button.disabled = false;
  }
});

