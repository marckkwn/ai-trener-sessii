// Веб-приложение ИИ-тренера. Все данные берутся из того же API, что использует бот.
const $ = (sel) => document.querySelector(sel);
const state = { subjects: [], current: null, overview: null, quiz: null, qIndex: 0 };
const KIND_NAMES = { daily: "Тест дня", review: "Повторение", final: "Итоговый" };
const STATUS_NAMES = { good: "выучено", ok: "почти", weak: "слабая", new: "не проверяли" };

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}
function fmtDate(iso) {
  const d = new Date(iso + "T00:00:00");
  return d.toLocaleDateString("ru-RU", { day: "numeric", month: "short", weekday: "short" });
}
function todayIso() {
  const d = new Date();
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
}
function toast(msg) {
  const el = $("#toast");
  el.textContent = msg;
  el.hidden = false;
  clearTimeout(toast.t);
  toast.t = setTimeout(() => (el.hidden = true), 4500);
}

// Внутри Telegram (Mini App) браузер может не сохранять cookie, поэтому сессию
// дублируем в sessionStorage и отправляем заголовком X-Session.
const TG = window.Telegram?.WebApp;
const IN_TELEGRAM = Boolean(TG?.initData);
function sessionHeaders() {
  const sid = sessionStorage.getItem("sid");
  return sid ? { "X-Session": sid } : {};
}

async function api(path, opts = {}) {
  const res = await fetch(path, {
    credentials: "same-origin",
    headers: {
      ...sessionHeaders(),
      ...(opts.body && !(opts.body instanceof FormData) ? { "Content-Type": "application/json" } : {}),
    },
    ...opts,
    body: opts.body && !(opts.body instanceof FormData) ? JSON.stringify(opts.body) : opts.body,
  });
  if (res.status === 401) { showLogin(); throw new Error("Нужно войти"); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Ошибка запроса");
  return data;
}

async function withBusy(btn, fn) {
  const label = btn?.textContent;
  if (btn) { btn.disabled = true; btn.textContent = "Подождите…"; }
  try { return await fn(); }
  catch (e) { toast(e.message); }
  finally { if (btn) { btn.disabled = false; btn.textContent = label; } }
}

// ---------- Вход ----------

async function showLogin() {
  $("#app").hidden = true;
  $("#login").hidden = false;
  const params = new URLSearchParams(location.search);
  if (params.get("error") === "expired") {
    $("#login-error").textContent = "Ссылка устарела или уже использована. Отправьте боту /web ещё раз.";
    $("#login-error").hidden = false;
  }
  const cfg = await fetch("/api/config").then((r) => r.json()).catch(() => ({}));
  $("#dev-login").hidden = !cfg.dev_login;
  $("#pass-login").hidden = !cfg.password_login;
  if (cfg.bot_username && !$("#tg-widget").children.length) {
    window.onTelegramAuth = async (user) => {
      try { await api("/api/auth/telegram", { method: "POST", body: user }); start(); }
      catch (e) { toast(e.message); }
    };
    const s = document.createElement("script");
    s.async = true;
    s.src = "https://telegram.org/js/telegram-widget.js?22";
    s.dataset.telegramLogin = cfg.bot_username;
    s.dataset.size = "large";
    s.dataset.onauth = "onTelegramAuth(user)";
    $("#tg-widget").appendChild(s);
  }
}

$("#dev-login").onclick = async () => {
  await api("/api/auth/dev", { method: "POST" });
  start();
};
$("#pass-login").onsubmit = async (e) => {
  e.preventDefault();
  const f = new FormData(e.target);
  const btn = e.target.querySelector("button");
  await withBusy(btn, async () => {
    btn.textContent = "Входим… (первый вход до минуты: ИИ готовит демо-предмет)";
    const res = await fetch("/api/auth/password", {
      method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ login: f.get("login"), password: f.get("password") }),
    });
    const d = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(typeof d.detail === "string" ? d.detail : "Не удалось войти");
    if (d.sid) sessionStorage.setItem("sid", d.sid);
    e.target.reset();
    await start();
  });
};
$("#logout").onclick = async () => {
  await api("/api/logout", { method: "POST" });
  sessionStorage.removeItem("sid");
  showLogin();
};

// ---------- Предметы ----------

async function loadSubjects() {
  state.subjects = await api("/api/subjects");
  const ul = $("#subjects");
  ul.innerHTML = state.subjects.map((s) => `
    <li data-id="${s.id}" class="${s.id === state.current ? "active" : ""}">
      <span>${esc(s.title)}</span><span class="muted small">${s.days_left} дн.</span>
    </li>`).join("") || `<li class="muted">Пока пусто</li>`;
  ul.querySelectorAll("li[data-id]").forEach((li) => (li.onclick = () => openSubject(+li.dataset.id)));
  $("#empty").hidden = state.subjects.length > 0;
}

$("#new-subject").onsubmit = async (e) => {
  e.preventDefault();
  const f = new FormData(e.target);
  const btn = e.target.querySelector("button");
  await withBusy(btn, async () => {
    const res = await api("/api/subjects", { method: "POST", body: { title: f.get("title"), exam_date: f.get("exam_date") } });
    e.target.reset();
    state.current = res.id;
    await loadSubjects();
    await openSubject(res.id);
    switchTab("materials");
    toast("Предмет добавлен. Загрузите лекции и силлабус.");
  });
};

async function openSubject(id) {
  state.current = id;
  state.overview = await api(`/api/subjects/${id}`);
  document.querySelectorAll("#subjects li").forEach((li) => li.classList.toggle("active", +li.dataset.id === id));
  $("#empty").hidden = true;
  $("#subject").hidden = false;
  renderSubject();
}

function renderSubject() {
  const o = state.overview;
  $("#s-title").textContent = o.title;
  $("#s-meta").textContent = `Экзамен ${fmtDate(o.exam_date)} · осталось дней: ${o.days_left} · тем: ${o.topics.length}`;
  $("#s-ready").textContent = o.readiness;
  renderPlan(o);
  renderMap(o);
  renderMaterials(o);
  renderHistory(o);
}

function renderPlan(o) {
  const el = $("#tab-plan");
  if (!o.plan.length) {
    el.innerHTML = o.topics.length
      ? `<p>Темы выделены. Нажмите «Пересоставить план», чтобы разложить их по дням до экзамена.</p>`
      : `<p class="muted">Плана пока нет. Загрузите материалы во вкладке «Материалы».</p>`;
    return;
  }
  const today = todayIso();
  el.innerHTML = `<div class="calendar">${o.plan.map((d) => {
    const cls = ["day", d.kind === "final" ? "final" : "", d.day === today ? "today" : "", d.day < today ? "past" : ""].join(" ");
    const body = d.kind === "final"
      ? `<p>Итоговый пробный тест по всему курсу</p>`
      : `<ul>${d.topics.map((t) => `<li>${esc(t.title)}</li>`).join("")}
         ${d.review.map((t) => `<li class="review">повторить: ${esc(t.title)}</li>`).join("")}</ul>`;
    return `<div class="${cls}"><div class="day-head"><span>${fmtDate(d.day)}${d.day === today ? " · сегодня" : ""}</span>
      <span>${d.done ? "✅" : ""}</span></div>${body}</div>`;
  }).join("")}</div>`;
}

function renderMap(o) {
  const colors = { good: "var(--good)", ok: "var(--ok)", weak: "var(--weak)", new: "var(--new)" };
  $("#tab-map").innerHTML = `
    <div class="legend">${Object.entries(STATUS_NAMES).map(([k, v]) =>
      `<span><span class="dot" style="background:${colors[k]}"></span>${v}</span>`).join("")}</div>
    <div class="map">${o.topics.map((t) => `
      <div class="topic ${t.status}">
        <div class="topic-title">${esc(t.title)}</div>
        <div class="muted small">${esc(t.summary)}</div>
        <div class="bar"><span style="width:${Math.round((t.mastery ?? 0) * 100)}%"></span></div>
        <div class="muted small">${t.mastery == null ? "ещё не проверяли" : `освоено ${Math.round(t.mastery * 100)}% · ответов: ${t.answered}`}</div>
      </div>`).join("") || `<p class="muted">Тем пока нет.</p>`}</div>`;
}

function renderMaterials(o) {
  $("#materials").innerHTML = o.materials.map((m) =>
    `<li><span>${esc(m.filename)}</span><span class="muted small">${m.chunks} фрагм. · ${new Date(m.created_at).toLocaleDateString("ru-RU")}</span></li>`
  ).join("") || `<li class="muted">Материалов пока нет.</li>`;
}

function renderHistory(o) {
  $("#tab-history").innerHTML = o.quizzes.length ? `<ul class="plain-list">${o.quizzes.map((q) => `
    <li><span>${KIND_NAMES[q.kind] || q.kind} · ${new Date(q.finished_at).toLocaleString("ru-RU", { dateStyle: "short", timeStyle: "short" })}</span>
    <span><b>${Math.round((q.score ?? 0) * 100)}%</b> <button class="btn ghost small" data-review="${q.id}">Разбор</button></span></li>`).join("")}</ul>`
    : `<p class="muted">Тестов пока не было.</p>`;
  document.querySelectorAll("[data-review]").forEach((b) => (b.onclick = () => showReview(+b.dataset.review)));
}

$("#upload").onsubmit = async (e) => {
  e.preventDefault();
  const btn = e.target.querySelector("button");
  await withBusy(btn, async () => {
    btn.textContent = "ИИ читает материал…";
    const res = await api(`/api/subjects/${state.current}/materials`, { method: "POST", body: new FormData(e.target) });
    e.target.reset();
    toast(`Выделено тем: ${res.added.length}`);
    await openSubject(state.current);
  });
};

$("#build-plan").onclick = (e) => withBusy(e.target, async () => {
  state.overview = await api(`/api/subjects/${state.current}/plan`, { method: "POST" });
  renderSubject();
  switchTab("plan");
  toast("План составлен");
});

function switchTab(name) {
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === name));
  document.querySelectorAll(".tab-body").forEach((b) => (b.hidden = b.id !== `tab-${name}`));
}
document.querySelectorAll(".tab").forEach((t) => (t.onclick = () => switchTab(t.dataset.tab)));

$("#lang").onchange = async (e) => {
  await api("/api/me/lang", { method: "POST", body: { lang: e.target.value } });
  toast("Язык ответов ИИ изменён");
};

// ---------- Тест ----------

document.querySelectorAll("[data-quiz]").forEach((btn) => (btn.onclick = () => withBusy(btn, async () => {
  btn.textContent = "ИИ составляет вопросы…";
  state.quiz = await api(`/api/subjects/${state.current}/quiz`, { method: "POST", body: { kind: btn.dataset.quiz } });
  state.qIndex = 0;
  $("#quiz").hidden = false;
  renderQuestion();
})));

function renderQuestion() {
  const q = state.quiz.questions[state.qIndex];
  $("#q-progress").textContent = `Вопрос ${state.qIndex + 1} из ${state.quiz.questions.length}`;
  $("#q-body").innerHTML = `
    <div class="q-topic">${esc(q.topic)}</div>
    <div class="q-text">${esc(q.text)}</div>
    ${q.options.map((o, i) => `<button class="option" data-i="${i}">${"ABCD"[i]}) ${esc(o)}</button>`).join("")}
    <div id="q-feedback"></div>`;
  document.querySelectorAll(".option").forEach((b) => (b.onclick = () => answer(+b.dataset.i)));
}

async function answer(i) {
  const q = state.quiz.questions[state.qIndex];
  const opts = document.querySelectorAll(".option");
  opts.forEach((b) => (b.disabled = true));
  try {
    const res = await api(`/api/questions/${q.id}/answer`, { method: "POST", body: { answer: i } });
    opts[res.correct_index].classList.add("right");
    if (!res.correct) opts[i].classList.add("wrong");
    const last = state.qIndex === state.quiz.questions.length - 1;
    $("#q-feedback").innerHTML = `
      <div class="feedback"><b>${res.correct ? "Верно!" : "Неверно."}</b> ${esc(res.explanation)}
      ${res.source ? `<div class="muted small">Источник: ${esc(res.source)}</div>` : ""}</div>
      <button class="btn" id="q-next">${last ? "Завершить" : "Дальше"}</button>`;
    $("#q-next").onclick = () => (last ? finishQuiz() : (state.qIndex++, renderQuestion()));
  } catch (e) {
    toast(e.message);
    opts.forEach((b) => (b.disabled = false));
  }
}

async function finishQuiz() {
  const r = await api(`/api/quizzes/${state.quiz.id}/finish`, { method: "POST" });
  const weak = r.topics.filter((t) => t.weak);
  $("#q-progress").textContent = "Результат";
  $("#q-body").innerHTML = `
    <div class="result-big">${r.correct} / ${r.total}</div>
    <p>${weak.length ? "Слабые темы — они поставлены на повторение в плане:" : "Слабых тем нет, отличная работа!"}</p>
    <ul>${weak.map((t) => `<li>${esc(t.title)} (${t.correct}/${t.total})</li>`).join("")}</ul>
    <button class="btn" id="q-done">Готово</button>`;
  $("#q-done").onclick = closeQuiz;
}

async function showReview(quizId) {
  const q = await api(`/api/quizzes/${quizId}`);
  $("#quiz").hidden = false;
  $("#q-progress").textContent = `Разбор: ${KIND_NAMES[q.kind] || q.kind}, ${Math.round((q.score ?? 0) * 100)}%`;
  $("#q-body").innerHTML = q.questions.map((x, n) => `
    <div class="feedback">
      <b>${n + 1}. ${esc(x.text)}</b><br>
      ${x.user_answer === x.correct ? "✅" : "❌"} Ваш ответ: ${x.user_answer == null ? "—" : esc(x.options[x.user_answer])}<br>
      Правильный: ${esc(x.options[x.correct])}<br>
      <span class="muted small">${esc(x.explanation)}${x.source ? " · " + esc(x.source) : ""}</span>
    </div>`).join("");
}

async function closeQuiz() {
  $("#quiz").hidden = true;
  state.quiz = null;
  if (state.current) await openSubject(state.current);
}
$("#q-close").onclick = closeQuiz;

// ---------- Запуск ----------

// Сайт открыт кнопкой в Telegram-боте: входим автоматически по подписанным данным Telegram.
async function telegramLogin() {
  if (!IN_TELEGRAM) return false;
  TG.ready();
  TG.expand();
  const res = await fetch("/api/auth/webapp", {
    method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ init_data: TG.initData }),
  });
  if (!res.ok) return false;
  const d = await res.json().catch(() => ({}));
  if (d.sid) sessionStorage.setItem("sid", d.sid);
  return true;
}

async function start() {
  let me;
  if (IN_TELEGRAM && !start.tgTried) {
    start.tgTried = true;
    await telegramLogin().catch(() => false);
  }
  try { me = await api("/api/me"); } catch { return; }
  history.replaceState(null, "", "/");
  $("#login").hidden = true;
  $("#app").hidden = false;
  $("#user-name").textContent = me.name;
  $("#lang").value = me.lang;
  await loadSubjects();
  const id = me.current_subject_id && state.subjects.some((s) => s.id === me.current_subject_id)
    ? me.current_subject_id : state.subjects[0]?.id;
  if (id) await openSubject(id);
}
start();
