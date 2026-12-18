const form = document.getElementById("loginForm");
const loginInput = document.getElementById("login");
const passwordInput = document.getElementById("password");
const rememberInput = document.getElementById("remember");
const errorNode = document.getElementById("loginError");
const submitButton = document.getElementById("loginButton");
const passwordToggle = document.getElementById("passwordToggle");

if (new URLSearchParams(location.search).get("password_changed") === "1") {
  errorNode.textContent = "密码已更新，请使用新密码重新登录";
  errorNode.classList.add("success");
  errorNode.hidden = false;
}

function showError(message) {
  errorNode.classList.remove("success");
  errorNode.textContent = message;
  errorNode.hidden = false;
}

function setBusy(busy) {
  submitButton.disabled = busy;
  submitButton.querySelector("span").textContent = busy ? "正在登录…" : "进入中台";
}

passwordToggle.onclick = () => {
  const showing = passwordInput.type === "text";
  passwordInput.type = showing ? "password" : "text";
  passwordToggle.textContent = showing ? "显示" : "隐藏";
  passwordToggle.setAttribute("aria-label", showing ? "显示密码" : "隐藏密码");
  passwordInput.focus();
};

form.onsubmit = async (event) => {
  event.preventDefault();
  errorNode.hidden = true;
  const login = loginInput.value.trim();
  const password = passwordInput.value;
  if (!login || !password) {
    showError("请输入账号和密码");
    return;
  }
  setBusy(true);
  try {
    const response = await fetch("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        login,
        password,
        remember: rememberInput.checked,
      }),
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || "登录失败");
    }
    const next = new URLSearchParams(location.search).get("next");
    const target = next && next.startsWith("/") && !next.startsWith("//")
      ? next
      : "/";
    location.replace(data.user?.must_change_password
      ? `${target}${target.includes("?") ? "&" : "?"}force_password=1`
      : target);
  } catch (error) {
    showError(error.message || "登录失败，请稍后再试");
    passwordInput.select();
  } finally {
    setBusy(false);
  }
};
