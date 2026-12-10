const authDialog = document.querySelector("#auth-dialog");
const authForm = document.querySelector("#auth-form");
const authTitle = document.querySelector("#auth-title");
const authDescription = document.querySelector("#auth-description");
const authSubmit = document.querySelector("#auth-submit");
const authSwitchCopy = document.querySelector("#auth-switch-copy");
const authSwitch = document.querySelector("#auth-switch");
const formError = document.querySelector("#form-error");
const landingView = document.querySelector("#landing-view");
const dashboardView = document.querySelector("#dashboard-view");
const imageInput = document.querySelector("#image-input");
const dropZone = document.querySelector("#drop-zone");
const uploadPreview = document.querySelector("#upload-preview");
const dropContent = document.querySelector("#drop-content");
const recommendButton = document.querySelector("#recommend-button");
const resultsGrid = document.querySelector("#results-grid");
const resultsEmpty = document.querySelector("#results-empty");
const loadingState = document.querySelector("#loading-state");
const toast = document.querySelector("#toast");

let authMode = "register";
let selectedImage = null;
let toastTimeout;

function setTheme(theme) {
  document.documentElement.dataset.theme = theme;
  localStorage.setItem("nova-theme", theme);
}

setTheme(localStorage.getItem("nova-theme") || "light");
document.querySelector(".theme-toggle").addEventListener("click", () => {
  setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
});

function showToast(message, variant = "") {
  toast.textContent = message;
  toast.classList.toggle("toast-success", variant === "success");
  toast.classList.add("visible");
  clearTimeout(toastTimeout);
  toastTimeout = setTimeout(() => toast.classList.remove("visible"), 3500);
}

function openAuth(mode) {
  authMode = mode;
  const registering = mode === "register";
  authTitle.textContent = registering ? "حساب بساز، استایلت رو پیدا کن." : "خوش برگشتی!";
  authDescription.textContent = registering
    ? "با ایمیلت ثبت‌نام کن و اولین پیشنهاد استایلت رو بگیر."
    : "وارد حساب کاربریت شو و ادامه بده.";
  authSubmit.textContent = registering ? "ساخت حساب رایگان" : "ورود به حساب";
  authSwitchCopy.textContent = registering ? "از قبل حساب داری؟" : "هنوز حساب نداری؟";
  authSwitch.textContent = registering ? "وارد شو" : "ثبت‌نام کن";
  document.querySelector("#password-input").autocomplete = registering ? "new-password" : "current-password";
  formError.textContent = "";
  authForm.reset();
  authDialog.showModal();
}

document.querySelector("#login-open").addEventListener("click", () => openAuth("login"));
document.querySelector("#signup-open").addEventListener("click", () => openAuth("register"));
document.querySelector("#hero-start").addEventListener("click", () => openAuth("register"));
document.querySelector("#dialog-close").addEventListener("click", () => authDialog.close());
authDialog.addEventListener("click", (event) => {
  if (event.target === authDialog) authDialog.close();
});
authSwitch.addEventListener("click", () => openAuth(authMode === "register" ? "login" : "register"));

async function request(path, options = {}) {
  const headers = new Headers(options.headers || {});
  const token = sessionStorage.getItem("nova-token");
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const response = await fetch(path, { ...options, headers });
  let payload = {};
  try {
    payload = await response.json();
  } catch {
    payload = {};
  }
  if (!response.ok) {
    if (response.status === 401 && token) {
      sessionStorage.removeItem("nova-token");
      showLanding();
    }
    throw new Error(payload.detail || "مشکلی پیش اومد. دوباره تلاش کن.");
  }
  return payload;
}

function showLanding() {
  landingView.hidden = false;
  dashboardView.hidden = true;
  document.querySelector(".main-nav").hidden = false;
  document.querySelector("#login-open").hidden = false;
  document.querySelector("#signup-open").hidden = false;
}

function showDashboard(user) {
  landingView.hidden = true;
  dashboardView.hidden = false;
  document.querySelector(".main-nav").hidden = true;
  document.querySelector("#login-open").hidden = true;
  document.querySelector("#signup-open").hidden = true;
  document.querySelector("#user-name").textContent = user.email.split("@")[0];
}

async function restoreSession() {
  if (!sessionStorage.getItem("nova-token")) return;
  try {
    const user = await request("/api/me");
    showDashboard(user);
  } catch {
    sessionStorage.removeItem("nova-token");
  }
}

authForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  formError.textContent = "";
  authSubmit.disabled = true;
  const credentials = {
    email: document.querySelector("#email-input").value.trim(),
    password: document.querySelector("#password-input").value,
  };
  try {
    const endpoint = authMode === "register" ? "/api/auth/register" : "/api/auth/login";
    const result = await request(endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(credentials),
    });
    sessionStorage.setItem("nova-token", result.access_token);
    authDialog.close();
    showDashboard(result.user);
    showToast(
      authMode === "register" ? "حساب کاربری‌ات آماده‌ست؛ خوش اومدی!" : "با موفقیت وارد شدی.",
      "success",
    );
  } catch (error) {
    formError.textContent = error.message;
  } finally {
    authSubmit.disabled = false;
  }
});

document.querySelector("#logout").addEventListener("click", () => {
  sessionStorage.removeItem("nova-token");
  selectedImage = null;
  imageInput.value = "";
  uploadPreview.hidden = true;
  dropContent.hidden = false;
  recommendButton.disabled = true;
  resultsGrid.replaceChildren();
  showLanding();
  showToast("از حسابت خارج شدی.");
});

function setSelectedImage(file) {
  if (!file) return;
  if (!["image/jpeg", "image/png", "image/webp"].includes(file.type)) {
    showToast("لطفاً یک تصویر JPG، PNG یا WebP انتخاب کن.");
    return;
  }
  if (file.size > 8 * 1024 * 1024) {
    showToast("حجم تصویر باید کمتر از ۸ مگابایت باشه.");
    return;
  }
  selectedImage = file;
  uploadPreview.src = URL.createObjectURL(file);
  uploadPreview.hidden = false;
  dropContent.hidden = true;
  recommendButton.disabled = false;
  resultsGrid.replaceChildren();
  resultsEmpty.hidden = false;
  document.querySelector("#results-caption").textContent = "آماده‌ایم استایلت رو پیدا کنیم.";
}

imageInput.addEventListener("change", () => setSelectedImage(imageInput.files[0]));
for (const eventName of ["dragenter", "dragover"]) {
  dropZone.addEventListener(eventName, (event) => {
    event.preventDefault();
    dropZone.classList.add("drag-over");
  });
}
for (const eventName of ["dragleave", "drop"]) {
  dropZone.addEventListener(eventName, (event) => {
    event.preventDefault();
    dropZone.classList.remove("drag-over");
  });
}
dropZone.addEventListener("drop", (event) => setSelectedImage(event.dataTransfer.files[0]));

recommendButton.addEventListener("click", async () => {
  if (!selectedImage) return;
  const body = new FormData();
  body.append("image", selectedImage);
  recommendButton.disabled = true;
  resultsEmpty.hidden = true;
  resultsGrid.replaceChildren();
  loadingState.hidden = false;
  document.querySelector("#results-caption").textContent = "در حال تحلیل تصویر...";
  try {
    const { matches } = await request("/api/recommendations?limit=6", { method: "POST", body });
    if (matches.length === 0) throw new Error("پیشنهادی پیدا نشد؛ تصویر دیگری رو امتحان کن.");
    for (const [index, match] of matches.entries()) {
      const card = document.createElement("article");
      card.className = "result-card";
      card.style.animationDelay = `${index * 55}ms`;
      const image = document.createElement("img");
      image.src = match.url;
      image.alt = match.filename;
      image.loading = "lazy";
      const details = document.createElement("div");
      details.className = "result-info";
      const title = document.createElement("p");
      title.textContent = match.filename.replace(/\.[^.]+$/, "").replaceAll(/[_-]/g, " ");
      const similarity = document.createElement("span");
      similarity.className = "similarity";
      similarity.textContent = `✦ ${Math.round(Math.max(0, match.score) * 100)}٪ شباهت`;
      details.append(title, similarity);
      card.append(image, details);
      resultsGrid.append(card);
    }
    document.querySelector("#results-caption").textContent = `${matches.length} پیشنهاد بر اساس شباهت تصویری`;
  } catch (error) {
    resultsEmpty.hidden = false;
    showToast(error.message);
    document.querySelector("#results-caption").textContent = "پیشنهادها نمایش داده نشدند.";
  } finally {
    loadingState.hidden = true;
    recommendButton.disabled = false;
  }
});

restoreSession();
