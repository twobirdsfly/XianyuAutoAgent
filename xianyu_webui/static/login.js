const form = document.querySelector("#login-form");
const passwordForm = document.querySelector("#password-form");
const message = document.querySelector("#login-message");
const passwordMessage = document.querySelector("#password-message");
const title = document.querySelector("#login-title");
const help = document.querySelector("#login-help");
let csrfToken = "";

function setMessage(target, text, tone = "") {
  target.textContent = text;
  target.dataset.tone = tone;
}

async function loadSession() {
  const response = await fetch("/api/session", { credentials: "same-origin" });
  if (!response.ok) {
    return null;
  }
  return response.json();
}

function showPasswordForm() {
  form.hidden = true;
  passwordForm.hidden = false;
  title.textContent = "修改默认密码";
  help.textContent = "默认密码只允许完成首次登录。请设置新的管理员密码后继续使用控制台。";
  document.querySelector("#current-password").value = "";
  document.querySelector("#current-password").focus();
}

async function prepareExistingSession() {
  const session = await loadSession();
  if (!session) {
    return;
  }
  csrfToken = session.csrf_token;
  if (session.password_change_required) {
    showPasswordForm();
    return;
  }
  window.location.href = "/";
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  setMessage(message, "正在登录...");
  const button = form.querySelector("button");
  button.disabled = true;
  const password = document.querySelector("#password").value;
  try {
    const response = await fetch("/api/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      body: JSON.stringify({
        username: document.querySelector("#username").value,
        password,
      }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(data.detail || "登录失败");
    }
    if (data.password_change_required) {
      const session = await loadSession();
      csrfToken = session?.csrf_token || "";
      setMessage(message, "");
      showPasswordForm();
      return;
    }
    window.location.href = "/";
  } catch (error) {
    setMessage(message, error.message, "error");
  } finally {
    button.disabled = false;
  }
});

passwordForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = passwordForm.querySelector("button");
  const currentPassword = document.querySelector("#current-password").value;
  const newPassword = document.querySelector("#new-password").value;
  const confirmPassword = document.querySelector("#confirm-password").value;
  if (newPassword !== confirmPassword) {
    setMessage(passwordMessage, "两次输入的新密码不一致。", "error");
    return;
  }
  if (newPassword.length < 8) {
    setMessage(passwordMessage, "新密码至少需要 8 个字符。", "error");
    return;
  }
  if (newPassword === "changepassword") {
    setMessage(passwordMessage, "新密码不能继续使用默认密码。", "error");
    return;
  }
  setMessage(passwordMessage, "正在修改密码...");
  button.disabled = true;
  try {
    if (!csrfToken) {
      const session = await loadSession();
      csrfToken = session?.csrf_token || "";
    }
    const response = await fetch("/api/password", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "x-csrf-token": csrfToken,
      },
      credentials: "same-origin",
      body: JSON.stringify({
        current_password: currentPassword,
        new_password: newPassword,
      }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(data.detail || "修改密码失败");
    }
    window.location.href = "/";
  } catch (error) {
    setMessage(passwordMessage, error.message, "error");
  } finally {
    button.disabled = false;
  }
});

prepareExistingSession().catch(() => {});
