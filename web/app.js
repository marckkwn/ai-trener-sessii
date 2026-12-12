// Веб-приложение ИИ-тренера. Все данные берутся из того же API, что использует бот.
const $ = (sel) => document.querySelector(sel);
const state = { subjects: [], current: null, overview: null, quiz: null, qIndex: 0 };
const KIND_NAMES = { daily: "Тест дня", extra: "Ещё тест", review: "Повторение", final: "Итоговый" };
const FORMAT_NAMES = { test: "тест", oral: "устный зачёт" };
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
  $("#empty").hidden = state.subjects.length > 0 || !$("#profile").hidden;
}

$("#new-subject").onsubmit = async (e) => {
  e.preventDefault();
  const f = new FormData(e.target);
  const btn = e.target.querySelector("button");
  await withBusy(btn, async () => {
    const res = await api("/api/subjects", {
      method: "POST",
      body: { title: f.get("title"), exam_date: f.get("exam_date"), exam_format: f.get("exam_format") || "test" },
    });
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
  $("#profile").hidden = true;
  $("#profile-link").classList.remove("active");
  $("#empty").hidden = true;
  $("#subject").hidden = false;
  renderSubject();
}

function renderSubject() {
  const o = state.overview;
  $("#s-title").textContent = o.title;
  $("#s-meta").textContent = `Экзамен ${fmtDate(o.exam_date)} · осталось дней: ${o.days_left} · тем: ${o.topics.length}`;
  $("#s-format").value = o.exam_format || "test";
  $("#s-ready").textContent = o.readiness;
  $("#s-ring").style.setProperty("--p", o.readiness);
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

// ---------- Профиль ----------

const STATUS_COLORS = { good: "var(--good)", ok: "var(--ok)", weak: "var(--weak)", new: "var(--new)" };
const pct = (x) => (x == null ? "—" : `${Math.round(x * 100)}%`);
function initial(name) { return (name || "?").trim().charAt(0).toUpperCase() || "?"; }
function plural(n, one, few, many) {
  const m10 = n % 10, m100 = n % 100;
  return m10 === 1 && m100 !== 11 ? one : m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14) ? few : many;
}

// ---------- Игровой прогресс: серия, очки, уровень ----------

function renderGame(g) {
  if (!g) return;
  state.game = g;
  const chip = $("#game-chip");
  chip.hidden = false;
  chip.innerHTML = `
    <span class="streak ${g.today_done ? "lit" : ""}" title="Серия: дней подряд с тестом">🔥 ${g.streak}</span>
    <span class="points" title="Очки за тесты и выполненные дни плана">⚡ ${g.points}</span>`;
  const left = g.level_size - g.level_points;
  const nudge = g.today_done
    ? "Сегодня тест пройден — серия продлена"
    : g.streak ? `Пройдите тест сегодня, чтобы не прервать серию из ${g.streak} ${plural(g.streak, "дня", "дней", "дней")}`
    : "Пройдите тест сегодня и начните серию";
  const card = $("#level-card");
  card.hidden = false;
  card.innerHTML = `
    <div class="level-row"><span class="level-badge">${g.level}</span>
      <div><div class="level-title">Уровень ${g.level}</div>
      <div class="level-sub">ещё ${left} ${plural(left, "очко", "очка", "очков")} до ${g.level + 1}-го</div></div></div>
    <div class="xp"><span style="width:${Math.round((100 * g.level_points) / g.level_size)}%"></span></div>
    <div class="level-sub">${nudge}</div>`;
}

async function loadGame() {
  renderGame(await api("/api/game").catch(() => null));
}

async function showProfile() {
  const p = await api("/api/profile");
  const s = p.stats;
  document.querySelectorAll("#subjects li").forEach((li) => li.classList.remove("active"));
  $("#profile-link").classList.add("active");
  $("#subject").hidden = true;
  $("#empty").hidden = true;
  $("#profile").hidden = false;

  const account = p.user.account === "test" ? "Тестовый доступ" : "Аккаунт Telegram";
  const since = new Date(p.user.since + "T00:00:00").toLocaleDateString("ru-RU", { day: "numeric", month: "long", year: "numeric" });
  const totalTopics = Object.values(p.topic_status).reduce((a, b) => a + b, 0);
  const maxAct = Math.max(1, ...p.activity.map((a) => a.quizzes));

  $("#profile").innerHTML = `
    <section class="profile-head card">
      <div class="avatar big-avatar">${esc(initial(p.user.name))}</div>
      <div class="profile-id">
        <h1>${esc(p.user.name || "Студент")}</h1>
        <div class="muted">${account} · с нами с ${since} · язык ответов ИИ: ${({ kk: "қазақша", en: "английский" })[p.user.lang] || "русский"}</div>
      </div>
      <div class="readiness ring" style="--p:${s.readiness}">
        <div class="readiness-num">${s.readiness}%</div>
        <div class="muted small">общая готовность</div>
      </div>
    </section>

    <section class="kpis">
      ${[
        ["Уровень", p.game.level, `${p.game.points} ${plural(p.game.points, "очко", "очка", "очков")}`],
        ["Предметов", s.subjects],
        ["Тем изучается", s.topics],
        ["Тестов пройдено", s.quizzes],
        ["Верных ответов", s.accuracy == null ? "—" : `${s.accuracy}%`, s.answered ? `${s.correct} из ${s.answered}` : "ещё нет ответов"],
        ["Серия", `${s.streak} ${plural(s.streak, "день", "дня", "дней")}`, `активных дней: ${s.active_days}`],
        ["Дней плана выполнено", `${s.plan_done} / ${s.plan_total}`],
      ].map(([label, value, hint]) => `
        <div class="kpi card"><div class="kpi-value">${value}</div><div class="muted small">${label}</div>
        ${hint ? `<div class="muted small">${hint}</div>` : ""}</div>`).join("")}
    </section>

    <div class="profile-grid">
      <section class="card">
        <h2>Темы по готовности</h2>
        ${totalTopics ? `
          <div class="stack">${Object.entries(p.topic_status).filter(([, n]) => n).map(([k, n]) =>
            `<span style="width:${(100 * n) / totalTopics}%;background:${STATUS_COLORS[k]}" title="${STATUS_NAMES[k]}: ${n}"></span>`).join("")}</div>
          <div class="legend">${Object.entries(p.topic_status).map(([k, n]) =>
            `<span><span class="dot" style="background:${STATUS_COLORS[k]}"></span>${STATUS_NAMES[k]}: <b>${n}</b></span>`).join("")}</div>`
          : `<p class="muted">Тем пока нет — загрузите материалы в предмет.</p>`}
      </section>

      <section class="card">
        <h2>Активность за 2 недели</h2>
        <div class="activity">${p.activity.map((a) => `
          <div class="act-col" title="${fmtDate(a.day)}: ${a.quizzes} ${plural(a.quizzes, "тест", "теста", "тестов")}">
            <div class="act-bar ${a.quizzes ? "" : "zero"}" style="height:${a.quizzes ? 8 + (52 * a.quizzes) / maxAct : 4}px"></div>
            <div class="act-label">${new Date(a.day + "T00:00:00").getDate()}</div>
          </div>`).join("")}</div>
        <div class="muted small">Столбик — число пройденных тестов за день</div>
      </section>
    </div>

    <section class="card">
      <h2>Прогресс по предметам</h2>
      ${p.subjects.length ? `<div class="subj-rows">${p.subjects.map((x) => `
        <button class="subj-row" data-open="${x.id}">
          <div class="subj-main">
            <div class="topic-title">${esc(x.title)}</div>
            <div class="muted small">Экзамен ${fmtDate(x.exam_date)} · ${x.days_left >= 0 ? `осталось ${x.days_left} дн.` : "прошёл"}
              · тем: ${x.topics} · выучено: ${x.good} · слабых: ${x.weak} · тестов: ${x.quizzes}
              ${x.last_score != null ? ` · последний: ${pct(x.last_score)}` : ""}</div>
            <div class="bar"><span style="width:${x.readiness}%"></span></div>
          </div>
          <div class="subj-ready"><b>${x.readiness}%</b><div class="muted small">план ${x.plan_done}/${x.plan_total}</div></div>
        </button>`).join("")}</div>`
        : `<p class="muted">Предметов пока нет. Добавьте первый слева.</p>`}
    </section>

    <div class="profile-grid">
      <section class="card">
        <h2>Что подтянуть</h2>
        ${p.weak_topics.length ? `<ul class="plain-list">${p.weak_topics.map((t) => `
          <li><span>${esc(t.title)}<br><span class="muted small">${esc(t.subject)}</span></span>
          <b style="color:${t.mastery < 0.7 ? "var(--weak)" : "var(--ok)"}">${pct(t.mastery)}</b></li>`).join("")}</ul>`
          : `<p class="muted">Слабых тем нет — или тесты ещё не пройдены.</p>`}
      </section>

      <section class="card">
        <h2>Последние тесты</h2>
        ${p.recent.length ? `<ul class="plain-list">${p.recent.map((q) => `
          <li><span>${KIND_NAMES[q.kind] || q.kind} · ${esc(q.subject)}<br>
            <span class="muted small">${new Date(q.finished_at).toLocaleString("ru-RU", { dateStyle: "short", timeStyle: "short" })} · ${q.correct}/${q.total}</span></span>
          <span><b>${pct(q.score)}</b> <button class="btn ghost small" data-review="${q.id}">Разбор</button></span></li>`).join("")}</ul>`
          : `<p class="muted">Тестов пока не было.</p>`}
      </section>
    </div>`;

  renderGame(p.game);
  $("#profile").querySelectorAll("[data-open]").forEach((b) => (b.onclick = () => openSubject(+b.dataset.open)));
  $("#profile").querySelectorAll("[data-review]").forEach((b) => (b.onclick = () => showReview(+b.dataset.review)));
}

$("#open-profile").onclick = () => showProfile().catch((e) => toast(e.message));
$("#profile-link").onclick = () => showProfile().catch((e) => toast(e.message));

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

$("#s-format").onchange = async (e) => {
  try {
    state.overview = await api(`/api/subjects/${state.current}/format`, { method: "POST", body: { exam_format: e.target.value } });
    renderSubject();
    toast(e.target.value === "oral"
      ? "Устный зачёт: в тестах будут открытые вопросы — отвечайте текстом или голосом"
      : "Формат: тест с вариантами ответа");
  } catch (err) {
    toast(err.message);
    e.target.value = state.overview?.exam_format || "test";
  }
};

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

const QUIZ_TITLES = {
  daily: "Тест на сегодня", extra: "Пройти ещё — новые вопросы", review: "Повторение слабых тем", final: "Итоговый тест",
};
const DEFAULT_N = { daily: 10, extra: 10, review: 10, final: 15 };

// Перед тестом — выбор количества вопросов
function showCountPicker(kind) {
  const oral = state.overview?.exam_format === "oral";
  const def = DEFAULT_N[kind] || 10;
  const counts = [...new Set([5, 10, 15, 20, 30, 50, def])].sort((a, b) => a - b);
  $("#quiz").hidden = false;
  $("#q-progress").textContent = QUIZ_TITLES[kind] || "Тест";
  $("#q-body").innerHTML = `
    <div class="q-text">Сколько вопросов?</div>
    <p class="muted small">${oral
      ? "Устный зачёт: открытые вопросы, отвечайте своими словами — текстом или голосом. ИИ сверит ответ с лекцией."
      : "Вопросы с 4 вариантами ответа по вашим лекциям."}
      ${kind === "extra" ? " Вопросы не повторяют уже пройденные." : ""} Можно ввести своё число — до 100.</p>
    <div class="count-pick">${counts.map((n) =>
      `<button class="count ${n === def ? "active" : ""}" data-n="${n}">${n}</button>`).join("")}
      <input id="q-count" type="number" min="3" max="100" value="${def}" title="Своё число (3–100)">
    </div>
    <button class="btn" id="q-start">Начать</button>`;
  document.querySelectorAll(".count").forEach((b) => (b.onclick = () => {
    document.querySelectorAll(".count").forEach((x) => x.classList.toggle("active", x === b));
    $("#q-count").value = b.dataset.n;
  }));
  $("#q-count").oninput = () => document.querySelectorAll(".count").forEach((x) =>
    x.classList.toggle("active", x.dataset.n === $("#q-count").value));
  $("#q-start").onclick = (e) => withBusy(e.target, async () => {
    const n = Math.max(3, Math.min(100, parseInt($("#q-count").value, 10) || def));
    e.target.textContent = "ИИ составляет вопросы…";
    state.quiz = await api(`/api/subjects/${state.current}/quiz`, { method: "POST", body: { kind, n } });
    const got = state.quiz.questions?.length || 0;
    if (got && got < n) toast(`По вашим лекциям получилось ${got} разных вопросов из ${n}. Загрузите ещё материалы, чтобы вопросов было больше.`);
    state.qIndex = 0;
    renderQuestion();
  });
}

document.querySelectorAll("[data-quiz]").forEach((btn) => (btn.onclick = () => showCountPicker(btn.dataset.quiz)));

function renderQuestion() {
  const q = state.quiz.questions[state.qIndex];
  $("#q-progress").textContent = `Вопрос ${state.qIndex + 1} из ${state.quiz.questions.length}`;
  if (q.kind === "open") return renderOpenQuestion(q);
  $("#q-body").innerHTML = `
    <div class="q-topic">${esc(q.topic)}</div>
    <div class="q-text">${esc(q.text)}</div>
    ${q.has_photo ? `<img class="q-photo" src="/api/questions/${q.id}/image" alt="Фото к вопросу">` : ""}
    ${q.options.map((o, i) => `<button class="option" data-i="${i}">${"ABCD"[i]}) ${esc(o)}</button>`).join("")}
    <div id="q-feedback"></div>`;
  document.querySelectorAll(".option").forEach((b) => (b.onclick = () => answer(+b.dataset.i)));
}

// ---------- Открытый вопрос (устный зачёт): ответ текстом или голосом ----------

function renderOpenQuestion(q, prefill = "") {
  $("#q-body").innerHTML = `
    <div class="q-topic">${esc(q.topic)}</div>
    <div class="q-text">${esc(q.text)}</div>
    <div id="open-input">
      <textarea id="open-text" rows="5" placeholder="Ответьте своими словами, как на зачёте…">${esc(prefill)}</textarea>
      <div class="open-actions">
        <button class="btn" id="open-send">Ответить</button>
        <button class="btn secondary" id="open-rec">🎤 Ответить голосом</button>
        <span id="rec-status" class="muted small"></span>
      </div>
    </div>
    <div id="q-feedback"></div>`;
  $("#open-send").onclick = (e) => withBusy(e.target, async () => {
    const text = $("#open-text").value.trim();
    if (!text) throw new Error("Напишите ответ или запишите голосовое");
    e.target.textContent = "Сохраняю…";
    const res = await api(`/api/questions/${q.id}/open`, { method: "POST", body: { text } });
    showOpenResult(res);
  });
  $("#open-rec").onclick = () => toggleRecording(q);
}

const rec = { recorder: null, chunks: [], stream: null, timer: null, started: 0 };

async function toggleRecording(q) {
  const btn = $("#open-rec");
  if (rec.recorder && rec.recorder.state === "recording") {
    rec.recorder.stop();
    return;
  }
  if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
    toast("Браузер не поддерживает запись с микрофона — напишите ответ текстом");
    return;
  }
  try {
    rec.stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  } catch {
    toast("Нет доступа к микрофону. Разрешите его в настройках браузера или ответьте текстом.");
    return;
  }
  rec.chunks = [];
  rec.recorder = new MediaRecorder(rec.stream);
  rec.recorder.ondataavailable = (e) => e.data.size && rec.chunks.push(e.data);
  rec.recorder.onstop = async () => {
    clearInterval(rec.timer);
    rec.stream.getTracks().forEach((t) => t.stop());
    btn.textContent = "🎤 Ответить голосом";
    btn.classList.remove("recording");
    const blob = new Blob(rec.chunks, { type: rec.recorder.mimeType || "audio/webm" });
    await withBusy(btn, async () => {
      $("#rec-status").textContent = "";
      btn.textContent = "Расшифровываю…";
      $("#open-send").disabled = true;
      try {
        const wav = await toWav(blob);
        const fd = new FormData();
        fd.append("file", wav, "answer.wav");
        const res = await api(`/api/questions/${q.id}/voice`, { method: "POST", body: fd });
        showOpenResult(res);
      } finally {
        if ($("#open-send")) $("#open-send").disabled = false;
      }
    });
  };
  rec.recorder.start();
  rec.started = Date.now();
  btn.textContent = "⏹ Остановить и отправить";
  btn.classList.add("recording");
  const tick = () => {
    const s = Math.floor((Date.now() - rec.started) / 1000);
    $("#rec-status").textContent = `● запись ${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
    if (s >= 300) rec.recorder.stop();  // не дольше 5 минут
  };
  tick();
  rec.timer = setInterval(tick, 500);
}

// Запись браузера (webm/ogg/mp4) → WAV 16 кГц моно: этот формат одинаково понимают все ИИ-сервисы.
async function toWav(blob) {
  const Ctx = window.AudioContext || window.webkitAudioContext;
  const ctx = new Ctx();
  const decoded = await ctx.decodeAudioData(await blob.arrayBuffer());
  ctx.close();
  const rate = 16000;
  const off = new OfflineAudioContext(1, Math.ceil(decoded.duration * rate), rate);
  const src = off.createBufferSource();
  src.buffer = decoded;
  src.connect(off.destination);
  src.start();
  const pcm = (await off.startRendering()).getChannelData(0);
  const buf = new ArrayBuffer(44 + pcm.length * 2);
  const v = new DataView(buf);
  const str = (o, s) => [...s].forEach((c, i) => v.setUint8(o + i, c.charCodeAt(0)));
  str(0, "RIFF"); v.setUint32(4, 36 + pcm.length * 2, true); str(8, "WAVE");
  str(12, "fmt "); v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
  v.setUint32(24, rate, true); v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
  str(36, "data"); v.setUint32(40, pcm.length * 2, true);
  for (let i = 0; i < pcm.length; i++) {
    const x = Math.max(-1, Math.min(1, pcm[i]));
    v.setInt16(44 + i * 2, x < 0 ? x * 0x8000 : x * 0x7fff, true);
  }
  return new Blob([buf], { type: "audio/wav" });
}

function scoreClass(score) {
  return score >= 0.85 ? "good" : score >= 0.6 ? "ok" : "weak";
}

// Ответ сохранён; оценки ИИ ставит всем ответам сразу, когда тест завершён (так тратится один запрос, а не десять).
function showOpenResult(res) {
  const last = state.qIndex === state.quiz.questions.length - 1;
  $("#open-input").innerHTML = `
    <div class="your-answer"><span class="muted small">${res.transcript ? "Ваш ответ (расшифровка голосового)" : "Ваш ответ"}</span>
      <div>${esc(res.user_text)}</div></div>`;
  $("#q-feedback").innerHTML = `
    <div class="feedback muted">Ответ сохранён. Оценки и эталонные ответы — в конце теста.
      ${res.transcript ? "<br>Если голос распознан неверно — исправьте текст или запишите ответ заново." : ""}</div>
    <button class="btn" id="q-next">${last ? "Завершить и проверить" : "Дальше"}</button>
    <button class="btn ghost" id="q-edit">✏️ Исправить ответ</button>`;
  $("#q-next").onclick = () => (last ? finishQuiz() : (state.qIndex++, renderQuestion()));
  $("#q-edit").onclick = () => renderOpenQuestion(state.quiz.questions[state.qIndex], res.user_text);
}

function openAnswersHtml(answers) {
  return answers.map((a, n) => `
    <div class="feedback">
      <b>${n + 1}. ${esc(a.text)}</b><br>
      ${a.score == null ? "—" : `<span class="open-score inline ${scoreClass(a.score)}">${Math.round(a.score * 100)}%</span>`}
      Ваш ответ: ${a.user_text ? esc(a.user_text) : "—"}<br>
      ${a.feedback ? `<i>${esc(a.feedback)}</i><br>` : ""}
      <span class="muted small"><b>Эталон:</b> ${esc(a.reference)}${a.source ? " · " + esc(a.source) : ""}</span>
    </div>`).join("");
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
  const btn = $("#q-next");
  const label = btn?.textContent;
  if (btn) {
    btn.disabled = true;  // защита от двойного нажатия «Завершить»
    if (state.quiz.questions.some((q) => q.kind === "open")) btn.textContent = "ИИ проверяет ответы…";
  }
  let r;
  try {
    r = await api(`/api/quizzes/${state.quiz.id}/finish`, { method: "POST" });
  } catch (e) {
    toast(e.message);
    if (btn) { btn.disabled = false; btn.textContent = label; }
    return;
  }
  const weak = r.topics.filter((t) => t.weak);
  $("#q-progress").textContent = "Результат";
  const g = r.game;
  renderGame(g);
  $("#q-body").innerHTML = `
    <div class="result-big">${r.correct} / ${r.total}</div>
    ${g ? `<div class="reward">
      <span class="reward-points">+${r.earned} ${plural(r.earned, "очко", "очка", "очков")}</span>
      <span class="reward-streak">🔥 серия ${g.streak} ${plural(g.streak, "день", "дня", "дней")}</span>
      ${r.level_up ? `<span class="reward-level">Новый уровень: ${g.level}!</span>` : ""}
    </div>` : ""}
    ${r.open ? `<p class="muted small">Устный зачёт: за каждый ответ — балл от 0 до 1 по оценке ИИ. Итог: ${Math.round((r.score ?? 0) * 100)}%</p>` : ""}
    <p>${weak.length ? "Слабые темы — они поставлены на повторение в плане:" : "Слабых тем нет, отличная работа!"}</p>
    <ul>${weak.map((t) => `<li>${esc(t.title)} (${t.correct}/${t.total})</li>`).join("")}</ul>
    ${r.answers ? `<h3>Разбор ответов</h3>${openAnswersHtml(r.answers)}` : ""}
    <div class="open-actions">
      <button class="btn" id="q-more">Пройти ещё</button>
      <button class="btn ghost" id="q-done">Готово</button>
    </div>`;
  $("#q-done").onclick = closeQuiz;
  $("#q-more").onclick = async () => {
    if (state.current) state.overview = await api(`/api/subjects/${state.current}`).catch(() => state.overview);
    showCountPicker("extra");
  };
}

async function showReview(quizId) {
  const q = await api(`/api/quizzes/${quizId}`);
  $("#quiz").hidden = false;
  $("#q-progress").textContent = `Разбор: ${KIND_NAMES[q.kind] || q.kind}, ${Math.round((q.score ?? 0) * 100)}%`;
  $("#q-body").innerHTML = q.questions.map((x, n) => x.kind === "open" ? `
    <div class="feedback">
      <b>${n + 1}. ${esc(x.text)}</b><br>
      ${x.score == null ? "—" : `<span class="open-score inline ${scoreClass(x.score)}">${Math.round(x.score * 100)}%</span>`}
      Ваш ответ: ${x.user_text ? esc(x.user_text) : "—"}<br>
      ${x.feedback ? `<i>${esc(x.feedback)}</i><br>` : ""}
      <span class="muted small">Эталон: ${esc(x.explanation)}${x.source ? " · " + esc(x.source) : ""}</span>
    </div>` : `
    <div class="feedback">
      <b>${n + 1}. ${esc(x.text)}</b><br>
      ${x.user_answer === x.correct ? "✅" : "❌"} Ваш ответ: ${x.user_answer == null ? "—" : esc(x.options[x.user_answer])}<br>
      Правильный: ${esc(x.options[x.correct])}<br>
      <span class="muted small">${esc(x.explanation)}${x.source ? " · " + esc(x.source) : ""}</span>
    </div>`).join("");
}

async function closeQuiz() {
  if (rec.recorder && rec.recorder.state === "recording") {
    rec.recorder.onstop = null;
    rec.recorder.stop();
    clearInterval(rec.timer);
    rec.stream?.getTracks().forEach((t) => t.stop());
  }
  $("#quiz").hidden = true;
  state.quiz = null;
  if (!$("#profile").hidden) await showProfile();  // разбор открыт из профиля
  else if (state.current) await openSubject(state.current);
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
  $("#user-avatar").textContent = initial(me.name);
  $("#lang").value = me.lang;
  loadGame();
  await loadSubjects();
  const id = me.current_subject_id && state.subjects.some((s) => s.id === me.current_subject_id)
    ? me.current_subject_id : state.subjects[0]?.id;
  if (id) await openSubject(id);
}
start();
