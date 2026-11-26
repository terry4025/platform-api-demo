/* 운영 관리자 화면 — 모든 데이터는 같은 REST API(/api/v1)로만 읽고 씁니다. */
const API = "/api/v1";
const $app = document.getElementById("app");
const state = {
  token: localStorage.getItem("demo_token"),
  user: JSON.parse(localStorage.getItem("demo_user") || "null"),
  rules: [],
  products: [],
  cart: null,
  customerId: "",
  lastQuote: null,
  showJson: false,
};

const VIEWS = {
  dashboard: { label: "대시보드", ico: "◧", desc: "공급자·상품·주문·정산 현황을 한눈에 확인합니다." },
  rules: { label: "룰(기준값) 관리", ico: "⚙", desc: "코드 수정·배포 없이 운영 기준값을 바꾸면 API 계산에 즉시 반영됩니다." },
  history: { label: "변경 이력", ico: "↺", desc: "누가·언제·무엇을·왜 바꿨는지 기록되며, 이전 값으로 되돌릴 수 있습니다." },
  suppliers: { label: "공급자", ico: "▣", desc: "입점 공급자 심사·승인·정지와 개별 수수료율을 관리합니다." },
  products: { label: "상품", ico: "▤", desc: "상품 재고·상태를 확인합니다. 재고 부족 표시는 룰 기준값을 따릅니다." },
  orders: { label: "주문", ico: "▦", desc: "결제·배송·취소/환불을 처리합니다. 환불 가능 여부는 환불 기간 룰을 따릅니다." },
  audit: { label: "감사 로그", ico: "≡", desc: "관리자 조치가 모두 기록됩니다. (개인정보 안전조치·운영 추적 대비)" },
};

const STATUS = {
  pending: ["결제 대기", ""], paid: ["결제 완료", "accent"], shipping: ["배송 중", "accent"], delivered: ["배송 완료", "good"],
  cancelled: ["취소", "bad"], refunded: ["환불", "bad"], approved: ["승인", "good"], suspended: ["정지", "bad"],
  active: ["판매 중", "good"], soldout: ["품절", "warn"], hidden: ["숨김", ""], draft: ["임시", ""],
};
const SUP_PENDING = ["심사 대기", "warn"];

// ── 유틸 ──────────────────────────────────────────────────────────
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const won = (n) => `${Number(n || 0).toLocaleString("ko-KR")}원`;
const fmtDate = (iso) => (iso ? new Date(iso).toLocaleString("ko-KR", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" }) : "—");
function rel(iso) {
  if (!iso) return "—";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return "방금 전";
  if (s < 3600) return `${Math.floor(s / 60)}분 전`;
  if (s < 86400) return `${Math.floor(s / 3600)}시간 전`;
  return `${Math.floor(s / 86400)}일 전`;
}
function badge(status, kind) {
  const [label, tone] = kind === "supplier" && status === "pending" ? SUP_PENDING : STATUS[status] || [status, ""];
  return `<span class="badge ${tone}">${esc(label)}</span>`;
}
function fmtValue(rule, v) {
  if (rule.value_type === "bool") return v ? "켜짐" : "꺼짐";
  if (rule.unit === "원") return won(v);
  return `${Number(v).toLocaleString("ko-KR")}${rule.unit || ""}`;
}

function toast(msg, tone = "", sub = "") {
  const el = document.createElement("div");
  el.className = `toast ${tone}`;
  el.innerHTML = `${esc(msg)}${sub ? `<small>${esc(sub)}</small>` : ""}`;
  document.getElementById("toasts").appendChild(el);
  setTimeout(() => el.remove(), 4200);
}

async function api(path, { method = "GET", body, form } = {}) {
  const headers = {};
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  let payload;
  if (form) { payload = new URLSearchParams(form); headers["Content-Type"] = "application/x-www-form-urlencoded"; }
  else if (body !== undefined) { payload = JSON.stringify(body); headers["Content-Type"] = "application/json"; }
  const res = await fetch(API + path, { method, headers, body: payload });
  if (res.status === 204) return null;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new Error(data?.error?.message || `요청 실패 (HTTP ${res.status})`);
    err.code = data?.error?.code || `HTTP_${res.status}`;
    err.details = data?.error?.details;
    err.status = res.status;
    if (res.status === 401 && state.token && !path.startsWith("/auth/")) logout(true);
    throw err;
  }
  return data;
}

// ── 로그인 ────────────────────────────────────────────────────────
const DEMO_ACCOUNTS = [
  ["admin@demo.kr", "관리자", "전체 권한 · 데모 초기화"],
  ["ops@demo.kr", "운영자", "룰·공급자·주문·정산"],
  ["customer@demo.kr", "고객", "룰 수정 시 403 권한 오류 확인용"],
];

function renderLogin(message = "") {
  $app.innerHTML = `
  <div class="login-wrap">
    <form class="login-card" id="loginForm">
      <div style="display:flex;align-items:center;gap:10px"><img src="/assets/favicon.svg" width="30" height="30" alt="" /><h1>운영 관리자</h1></div>
      <p>비개발자 운영자가 룰(기준값)·공급자·주문을 관리하는 화면입니다. 모든 동작은 공개된 REST API를 그대로 호출합니다.</p>
      ${message ? `<div class="rule-err show" style="margin-top:14px">${esc(message)}</div>` : ""}
      <div class="field"><label for="email">이메일</label><input class="input" id="email" value="admin@demo.kr" autocomplete="username" /></div>
      <div class="field"><label for="pw">비밀번호</label><input class="input" id="pw" type="password" value="demo1234" autocomplete="current-password" /></div>
      <button class="btn btn-primary" style="width:100%;margin-top:18px;height:44px" type="submit">데모 관리자로 로그인</button>
      <div class="demo-accounts">
        ${DEMO_ACCOUNTS.map(([e, r, d]) => `<button type="button" class="demo-acc" data-email="${e}"><span><b>${r}</b> · ${e}</span><span class="muted">${d}</span></button>`).join("")}
      </div>
      <p style="margin-top:14px;font-size:12px">모든 데모 계정 비밀번호: <code>demo1234</code> · <a href="/" style="color:var(--accent)">← 데모 소개로</a></p>
    </form>
  </div>`;
  document.querySelectorAll(".demo-acc").forEach((b) => b.addEventListener("click", () => { document.getElementById("email").value = b.dataset.email; document.getElementById("pw").value = "demo1234"; }));
  document.getElementById("loginForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = e.submitter || e.target.querySelector("button[type=submit]");
    btn.disabled = true; btn.textContent = "로그인 중…";
    try {
      const r = await api("/auth/login", { method: "POST", body: { email: document.getElementById("email").value, password: document.getElementById("pw").value } });
      state.token = r.access_token; state.user = r.user;
      localStorage.setItem("demo_token", r.access_token); localStorage.setItem("demo_user", JSON.stringify(r.user));
      toast(`${r.user.name}(${r.user.role})으로 로그인했습니다`, "good");
      renderShell();
    } catch (err) {
      renderLogin(err.message);
    }
  });
}

function logout(expired = false) {
  state.token = null; state.user = null;
  localStorage.removeItem("demo_token"); localStorage.removeItem("demo_user");
  renderLogin(expired ? "로그인이 만료되었습니다. 다시 로그인해 주세요." : "");
}

// ── 셸 ────────────────────────────────────────────────────────────
function currentView() {
  const v = location.hash.replace("#", "");
  return VIEWS[v] ? v : "rules";
}

function renderShell() {
  const view = currentView();
  const isStaff = ["admin", "operator"].includes(state.user?.role);
  $app.innerHTML = `
  <div class="shell">
    <aside class="side">
      <div class="brand"><img src="/assets/favicon.svg" alt="" />운영 관리자</div>
      <div class="grp">운영</div>
      ${["dashboard", "rules", "history"].map((k) => navBtn(k, view)).join("")}
      <div class="grp">데이터</div>
      ${["suppliers", "products", "orders", "audit"].map((k) => navBtn(k, view)).join("")}
      <div class="grp">개발 문서</div>
      <a class="nav" href="/docs" target="_blank"><span class="ico">{ }</span>API 명세서</a>
      <a class="nav" href="/erd" target="_blank"><span class="ico">⬡</span>DB 스키마 (ERD)</a>
      <a class="nav" href="/"><span class="ico">←</span>데모 소개</a>
      <div class="foot">로그인: <b>${esc(state.user?.name)}</b><br />${esc(state.user?.email)} · ${esc(state.user?.role)}${isStaff ? "" : "<br /><span style='color:#fda4af'>운영 권한이 없어 수정 시 403 오류가 납니다</span>"}</div>
    </aside>
    <main class="main">
      <div class="topbar">
        <div><h1>${VIEWS[view].label}</h1><div class="desc">${VIEWS[view].desc}</div></div>
        <div class="right">
          ${state.user?.role === "admin" ? `<button class="btn btn-sm" id="resetBtn" title="모든 데이터와 룰을 기본값으로 되돌립니다">데모 초기화</button>` : ""}
          <button class="btn btn-sm btn-ghost" id="logoutBtn">로그아웃</button>
        </div>
      </div>
      <div id="view"><div class="empty">불러오는 중…</div></div>
    </main>
  </div>`;
  document.querySelectorAll("button.nav[data-view]").forEach((b) => b.addEventListener("click", () => { location.hash = b.dataset.view; }));
  document.getElementById("logoutBtn").addEventListener("click", () => logout());
  document.getElementById("resetBtn")?.addEventListener("click", resetDemo);
  loadView(view);
}

function navBtn(k, view) {
  return `<button class="nav ${k === view ? "on" : ""}" data-view="${k}"><span class="ico">${VIEWS[k].ico}</span>${VIEWS[k].label}</button>`;
}

async function resetDemo() {
  if (!confirm("모든 데이터와 룰을 기본값으로 초기화할까요?")) return;
  try {
    await api("/demo/reset", { method: "POST" });
    toast("데모 데이터를 초기화했습니다", "good");
    logout();
  } catch (err) { toast(err.message, "bad", err.code); }
}

async function loadView(view) {
  const box = document.getElementById("view");
  try {
    await ({ dashboard: viewDashboard, rules: viewRules, history: viewHistory, suppliers: viewSuppliers, products: viewProducts, orders: viewOrders, audit: viewAudit }[view])(box);
  } catch (err) {
    box.innerHTML = `<div class="panel"><div class="empty">${esc(err.message)}<br /><span class="mono">${esc(err.code || "")}</span></div></div>`;
  }
}

// ── 대시보드 ──────────────────────────────────────────────────────
async function viewDashboard(box) {
  const isStaff = ["admin", "operator"].includes(state.user?.role);
  const [s, hist, settle] = await Promise.all([api("/stats"), api("/rules/history?limit=5"), isStaff ? api("/settlements") : Promise.resolve(null)]);
  const sum = (o) => Object.values(o || {}).reduce((a, b) => a + b, 0);
  box.innerHTML = `
    <div class="kpis">
      <div class="kpi"><div class="l">거래액 (GMV)</div><div class="v num">${won(s.gmv)}</div><div class="s">결제 완료 이후 주문 합계</div></div>
      <div class="kpi"><div class="l">플랫폼 수수료</div><div class="v num">${won(s.commission)}</div><div class="s">주문 시점 수수료율 기준</div></div>
      <div class="kpi"><div class="l">주문</div><div class="v num">${sum(s.orders)}건</div><div class="s">결제 대기 ${s.orders.pending || 0} · 배송 중 ${s.orders.shipping || 0}</div></div>
      <div class="kpi"><div class="l">공급자</div><div class="v num">${sum(s.suppliers)}곳</div><div class="s">심사 대기 ${s.suppliers.pending || 0} · 정지 ${s.suppliers.suspended || 0}</div></div>
      <div class="kpi"><div class="l">판매 중 상품</div><div class="v num">${s.products_active}개</div><div class="s">재고 부족 ${s.products_low_stock}개</div></div>
      <div class="kpi"><div class="l">룰 변경 (24시간)</div><div class="v num">${s.rule_changes_24h}회</div><div class="s"><a href="#history" style="color:var(--accent)">변경 이력 보기 →</a></div></div>
    </div>
    <div class="rules-layout">
      <div class="panel">
        <div class="panel-h"><h2>공급자별 정산 집계</h2><span class="muted">GET /api/v1/settlements</span></div>
        ${settle ? `<table class="data"><thead><tr><th>공급자</th><th class="r">주문</th><th class="r">판매액</th><th class="r">수수료</th><th class="r">지급액</th></tr></thead><tbody>
          ${settle.rows.map((r) => `<tr><td>${esc(r.supplier_name)}</td><td class="r">${r.order_count}</td><td class="r">${won(r.gross_sales)}</td><td class="r">${won(r.commission)}</td><td class="r"><b>${won(r.payout)}</b></td></tr>`).join("")}
          <tr><td><b>합계</b></td><td class="r"><b>${settle.totals.order_count}</b></td><td class="r"><b>${won(settle.totals.gross_sales)}</b></td><td class="r"><b>${won(settle.totals.commission)}</b></td><td class="r"><b>${won(settle.totals.payout)}</b></td></tr>
        </tbody></table>` : `<div class="empty">정산 집계는 운영자 권한이 필요합니다.</div>`}
      </div>
      <div class="panel">
        <div class="panel-h"><h2>최근 룰 변경</h2><a class="btn btn-sm" href="#rules">룰 관리</a></div>
        ${hist.length ? `<table class="data"><tbody>${hist.map((h) => `<tr><td><b>${esc(h.rule_key)}</b><div class="muted">${esc(h.reason || "사유 없음")}</div></td><td class="r"><span class="mono">${esc(JSON.stringify(h.old_value))}</span><span class="arrow">→</span><b class="mono">${esc(JSON.stringify(h.new_value))}</b><div class="muted">${rel(h.changed_at)} · ${esc(h.changed_by)}</div></td></tr>`).join("")}</tbody></table>` : `<div class="empty">아직 변경 이력이 없습니다. <a href="#rules" style="color:var(--accent)">룰을 바꿔보세요 →</a></div>`}
      </div>
    </div>`;
}

// ── 룰 관리 ──────────────────────────────────────────────────────
async function viewRules(box) {
  const [rules, prods] = await Promise.all([api("/rules"), api("/products?size=100&status=active")]);
  state.rules = rules;
  state.products = prods.items;
  if (!state.cart) {
    const pick = (name, qty) => { const p = state.products.find((x) => x.name === name); return p ? { product_id: p.id, quantity: qty } : null; };
    state.cart = [pick("제주 녹차 티백 50입", 1), pick("도자기 머그컵", 1)].filter(Boolean);
    if (!state.cart.length && state.products[0]) state.cart = [{ product_id: state.products[0].id, quantity: 1 }];
  }
  const groups = {};
  rules.forEach((r) => (groups[r.category] ||= []).push(r));
  box.innerHTML = `
    <div class="tour"><b>체험 순서</b>
      <ol>
        <li><b>기본 판매 수수료율</b>을 10 → 12로 바꾸고 저장 → 오른쪽 견적의 수수료·정산액이 즉시 다시 계산됩니다.</li>
        <li><b>무료배송 기준 금액</b>을 30,000원으로 낮추면 배송비가 0원이 됩니다.</li>
        <li><b>청약철회(환불) 가능 기간</b>에 5를 입력하면 법정 최소 기준(7일) 위반으로 저장이 거부됩니다.</li>
      </ol>
    </div>
    <div class="rules-layout">
      <div>
        ${Object.entries(groups).map(([cat, list]) => `
          <div class="rule-group"><div class="gh">${esc(cat)}</div>
            <div class="panel">${list.map(ruleCard).join("")}</div>
          </div>`).join("")}
      </div>
      <div class="preview">
        <div class="panel">
          <div class="panel-h"><h2>실시간 반영 미리보기</h2><span class="badge accent">POST /orders/quote</span></div>
          <div class="panel-b" id="quoteBox"><div class="empty">계산 중…</div></div>
        </div>
      </div>
    </div>`;
  bindRuleCards();
  await runQuote(false);
}

function ruleCard(r) {
  const range = r.value_type === "bool" ? "" : `허용 범위 ${r.min_value ?? "−∞"} ~ ${r.max_value ?? "∞"}${r.unit || ""}`;
  const input = r.value_type === "bool"
    ? `<div style="display:flex;align-items:center;gap:10px"><button type="button" class="toggle ${r.value ? "on" : ""}" data-toggle="${r.key}" aria-pressed="${r.value}" aria-label="${esc(r.label)}"></button><span class="muted" data-toggle-label="${r.key}">${r.value ? "켜짐" : "꺼짐"}</span></div>`
    : `<div class="unit-input"><input class="input" type="number" step="${r.value_type === "percent" ? "0.5" : "1"}" data-input="${r.key}" value="${esc(r.value)}" aria-label="${esc(r.label)}" /><span class="u">${esc(r.unit || "")}</span></div>`;
  return `
    <div class="rule" id="rule-${r.key.replace(/\./g, "-")}">
      <div class="rule-top">
        <div><div class="rule-title">${esc(r.label)}</div><div class="rule-key">${esc(r.key)}</div></div>
        <span class="badge ${r.value === r.default_value ? "" : "accent"}">v${r.version}</span>
      </div>
      <div class="rule-desc">${esc(r.description)}</div>
      <div class="rule-edit">
        ${input}
        <input class="input" data-reason="${r.key}" placeholder="변경 사유 (선택)" title="예: 연말 프로모션 기간 수수료 조정" maxlength="300" />
        <button class="btn btn-primary" data-save="${r.key}">저장</button>
      </div>
      <div class="rule-err" data-err="${r.key}"></div>
      <div class="rule-meta"><span>현재 <b>${esc(fmtValue(r, r.value))}</b></span><span>기본값 ${esc(fmtValue(r, r.default_value))}</span>${range ? `<span>${esc(range)}</span>` : ""}<span>최근 수정 ${rel(r.updated_at)} · ${esc(r.updated_by)}</span></div>
    </div>`;
}

function bindRuleCards(root = document) {
  root.querySelectorAll("[data-toggle]").forEach((b) => b.addEventListener("click", () => {
    const on = !b.classList.contains("on");
    b.classList.toggle("on", on); b.setAttribute("aria-pressed", on);
    document.querySelector(`[data-toggle-label="${b.dataset.toggle}"]`).textContent = on ? "켜짐" : "꺼짐";
  }));
  root.querySelectorAll("[data-save]").forEach((b) => b.addEventListener("click", () => saveRule(b.dataset.save, b)));
  root.querySelectorAll("[data-input]").forEach((i) => i.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); saveRule(i.dataset.input, root.querySelector(`[data-save="${i.dataset.input}"]`)); } }));
}

const saving = new Set();
async function saveRule(key, btn) {
  if (saving.has(key)) return;
  saving.add(key);
  const rule = state.rules.find((r) => r.key === key);
  const err = document.querySelector(`[data-err="${key}"]`);
  err.classList.remove("show");
  const value = rule.value_type === "bool" ? document.querySelector(`[data-toggle="${key}"]`).classList.contains("on") : Number(document.querySelector(`[data-input="${key}"]`).value);
  const reason = document.querySelector(`[data-reason="${key}"]`).value.trim();
  if (btn) { btn.disabled = true; btn.textContent = "저장 중"; }
  try {
    const updated = await api(`/rules/${encodeURIComponent(key)}`, { method: "PATCH", body: { value, reason } });
    toast(`'${updated.label}' → ${fmtValue(updated, updated.value)} (v${updated.version})`, "good", "다음 API 호출부터 즉시 반영됩니다");
    const idx = state.rules.findIndex((r) => r.key === key);
    state.rules[idx] = updated;
    const card = document.getElementById(`rule-${key.replace(/\./g, "-")}`);
    card.outerHTML = ruleCard(updated);
    const fresh = document.getElementById(`rule-${key.replace(/\./g, "-")}`);
    bindRuleCards(fresh);
    fresh.classList.add("flash"); setTimeout(() => fresh.classList.remove("flash"), 1200);
    await runQuote(true);
  } catch (e) {
    err.innerHTML = `${esc(e.message)} <span class="mono" style="opacity:.75">(${esc(e.code)}${e.status ? ` · HTTP ${e.status}` : ""})</span>`;
    err.classList.add("show");
    toast(e.message, "bad", e.code);
  } finally {
    saving.delete(key);
    if (btn && document.body.contains(btn)) { btn.disabled = false; btn.textContent = "저장"; }
  }
}

async function runQuote(highlight) {
  const box = document.getElementById("quoteBox");
  if (!box) return;
  const prev = state.lastQuote;
  let q;
  try {
    q = await api("/orders/quote", { method: "POST", body: { items: state.cart, customer_id: state.customerId ? Number(state.customerId) : null } });
  } catch (e) {
    box.innerHTML = `<div class="viol">${esc(e.message)}</div>`;
    return;
  }
  state.lastQuote = q;
  const ch = (k) => (highlight && prev && prev[k] !== q[k] ? "changed" : "");
  const productOptions = state.products.map((p) => `<option value="${p.id}">${esc(p.name)} · ${won(p.price)}</option>`).join("");
  box.innerHTML = `
    <div class="field" style="margin-top:0"><label>고객 유형</label>
      <select class="input" id="custSel"><option value="">신규 고객 (첫 주문 할인 대상)</option><option value="4">기존 고객 · customer@demo.kr</option></select>
    </div>
    <div style="margin-top:12px">
      ${state.cart.map((c, i) => { const p = state.products.find((x) => x.id === c.product_id); const line = q.lines.find((l) => l.product_id === c.product_id);
        return `<div class="cart-row"><div class="pn"><b>${esc(p?.name || `상품 #${c.product_id}`)}</b><span>${esc(p?.supplier_name || "")} · ${won(p?.price)}${line ? ` · 수수료 ${line.commission_rate}%${line.commission_rate_source === "supplier_override" ? " (공급자 개별)" : ""}` : ""}</span></div>
          <div style="display:flex;gap:4px"><input class="input qty" type="number" min="1" value="${c.quantity}" data-qty="${i}" aria-label="수량" /><button class="btn btn-sm btn-ghost" data-rm="${i}" aria-label="삭제">✕</button></div></div>`; }).join("")}
      <div style="display:flex;gap:6px;margin-top:10px"><select class="input" id="addSel">${productOptions}</select><button class="btn" id="addBtn">담기</button></div>
    </div>
    <table class="sumtable" style="margin-top:14px">
      <tr><td>상품 합계</td><td class="${ch("subtotal")}">${won(q.subtotal)}</td></tr>
      <tr><td>할인<span class="why">${esc(q.discount_reason || "해당 없음")}</span></td><td class="${ch("discount")}">−${won(q.discount)}</td></tr>
      <tr><td>배송비<span class="why">${esc(q.shipping_reason)}</span></td><td class="${ch("shipping_fee")}">${won(q.shipping_fee)}</td></tr>
      <tr class="total"><td>결제 금액</td><td class="${ch("total")}">${won(q.total)}</td></tr>
      <tr><td>플랫폼 수수료</td><td class="${ch("commission_total")}">${won(q.commission_total)}</td></tr>
      <tr><td>공급자 정산액</td><td class="${ch("payout_total")}">${won(q.payout_total)}</td></tr>
    </table>
    ${q.violations.length ? `<div class="viol">주문 불가 · ${q.violations.map((v) => esc(v.message)).join("<br />")}</div>` : `<div class="ok-box">✓ 주문 가능 — POST /orders 로 같은 규칙이 적용됩니다</div>`}
    <div class="applied">${q.applied_rules.map((a) => `<span class="badge" title="${esc(a.key)}">${esc(a.label)} ${esc(a.value)}${esc(a.unit || "")} · v${a.version}</span>`).join("")}</div>
    <button class="btn btn-sm btn-ghost" id="jsonBtn" style="margin-top:10px">${state.showJson ? "API 응답 숨기기" : "API 응답(JSON) 보기"}</button>
    ${state.showJson ? `<pre class="json">${esc(JSON.stringify(q, null, 2))}</pre>` : ""}`;
  document.getElementById("custSel").value = state.customerId;
  document.getElementById("custSel").addEventListener("change", (e) => { state.customerId = e.target.value; runQuote(true); });
  box.querySelectorAll("[data-qty]").forEach((i) => i.addEventListener("change", () => { state.cart[Number(i.dataset.qty)].quantity = Math.max(1, Number(i.value) || 1); runQuote(true); }));
  box.querySelectorAll("[data-rm]").forEach((b) => b.addEventListener("click", () => { state.cart.splice(Number(b.dataset.rm), 1); runQuote(true); }));
  document.getElementById("addBtn").addEventListener("click", () => {
    const id = Number(document.getElementById("addSel").value);
    const ex = state.cart.find((c) => c.product_id === id);
    if (ex) ex.quantity += 1; else state.cart.push({ product_id: id, quantity: 1 });
    runQuote(true);
  });
  document.getElementById("jsonBtn").addEventListener("click", () => { state.showJson = !state.showJson; runQuote(false); });
}

// ── 변경 이력 ─────────────────────────────────────────────────────
async function viewHistory(box) {
  const [hist, rules] = await Promise.all([api("/rules/history?limit=100"), api("/rules")]);
  const byKey = Object.fromEntries(rules.map((r) => [r.key, r]));
  box.innerHTML = `<div class="panel">
    <div class="panel-h"><h2>룰 변경 이력 ${hist.length}건</h2><span class="muted">GET /api/v1/rules/history</span></div>
    ${hist.length ? `<table class="data"><thead><tr><th>시각</th><th>룰</th><th>변경 내용</th><th>사유</th><th>변경자</th><th class="r"></th></tr></thead><tbody>
      ${hist.map((h) => { const r = byKey[h.rule_key] || { value_type: "int", unit: "" };
        return `<tr><td class="muted">${fmtDate(h.changed_at)}<br />${rel(h.changed_at)}</td><td><b>${esc(r.label || h.rule_key)}</b><div class="rule-key">${esc(h.rule_key)} · v${h.version}</div></td>
          <td>${esc(fmtValue(r, h.old_value))}<span class="arrow">→</span><b>${esc(fmtValue(r, h.new_value))}</b></td><td>${esc(h.reason || "—")}</td><td class="muted">${esc(h.changed_by)}</td>
          <td class="r"><button class="btn btn-sm" data-rb="${h.id}" data-key="${esc(h.rule_key)}">이 변경 되돌리기</button></td></tr>`; }).join("")}
    </tbody></table>` : `<div class="empty">아직 변경 이력이 없습니다. <a href="#rules" style="color:var(--accent)">룰 관리에서 값을 바꿔보세요 →</a></div>`}
  </div>`;
  box.querySelectorAll("[data-rb]").forEach((b) => b.addEventListener("click", async () => {
    b.disabled = true;
    try {
      const r = await api(`/rules/${encodeURIComponent(b.dataset.key)}/rollback/${b.dataset.rb}`, { method: "POST" });
      toast(`'${r.label}' 을(를) ${fmtValue(r, r.value)} 로 되돌렸습니다 (v${r.version})`, "good");
      viewHistory(box);
    } catch (e) { toast(e.message, "bad", e.code); b.disabled = false; }
  }));
}

// ── 공급자 ────────────────────────────────────────────────────────
async function viewSuppliers(box) {
  const [page, rules] = await Promise.all([api("/suppliers?size=100"), api("/rules")]);
  const auto = rules.find((r) => r.key === "supplier.auto_approve");
  box.innerHTML = `
    <div class="panel" style="margin-bottom:16px">
      <div class="panel-h"><h2>신규 공급자 등록</h2><span class="badge ${auto?.value ? "good" : "warn"}">자동 승인 룰: ${auto?.value ? "켜짐 → 즉시 승인" : "꺼짐 → 심사 대기"}</span></div>
      <form class="panel-b" id="supForm" style="display:grid;grid-template-columns:1fr 200px auto;gap:8px">
        <input class="input" name="name" placeholder="공급자명 · 예: 서촌 베이커리" required />
        <input class="input" name="business_no" placeholder="000-00-00000" value="${Math.floor(100 + Math.random() * 899)}-${Math.floor(10 + Math.random() * 89)}-${Math.floor(10000 + Math.random() * 89999)}" required />
        <button class="btn btn-primary">등록</button>
      </form>
    </div>
    <div class="panel">
      <div class="panel-h"><h2>공급자 ${page.total}곳</h2><span class="muted">GET /api/v1/suppliers</span></div>
      <table class="data"><thead><tr><th>공급자</th><th>사업자번호</th><th>상태</th><th class="r">적용 수수료율</th><th class="r">상품</th><th>등록일</th><th class="r"></th></tr></thead><tbody>
      ${page.items.map((s) => `<tr><td><b>${esc(s.name)}</b></td><td class="mono">${esc(s.business_no)}</td><td>${badge(s.status, "supplier")}</td>
        <td class="r">${s.effective_commission_rate}%${s.commission_rate_override !== null ? ` <span class="badge accent">개별</span>` : ` <span class="muted">기본 룰</span>`}</td><td class="r">${s.product_count}</td><td class="muted">${fmtDate(s.created_at)}</td>
        <td class="r"><div class="row-actions">${s.status !== "approved" ? `<button class="btn btn-sm" data-st="approved" data-id="${s.id}">승인</button>` : ""}${s.status === "approved" ? `<button class="btn btn-sm btn-danger" data-st="suspended" data-id="${s.id}">정지</button>` : ""}</div></td></tr>`).join("")}
      </tbody></table>
    </div>`;
  box.querySelectorAll("[data-st]").forEach((b) => b.addEventListener("click", async () => {
    try { await api(`/suppliers/${b.dataset.id}/status`, { method: "POST", body: { status: b.dataset.st, reason: "관리자 화면에서 처리" } }); toast("공급자 상태를 변경했습니다", "good"); viewSuppliers(box); }
    catch (e) { toast(e.message, "bad", e.code); }
  }));
  document.getElementById("supForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = new FormData(e.target);
    try {
      const s = await api("/suppliers", { method: "POST", body: { name: f.get("name"), business_no: f.get("business_no") } });
      toast(`'${s.name}' 등록 → ${s.status === "approved" ? "자동 승인" : "심사 대기"}`, "good", "supplier.auto_approve 룰 적용");
      viewSuppliers(box);
    } catch (err) {
      const detail = Array.isArray(err.details) ? err.details.map((d) => d.field).join(", ") : "";
      toast(err.message, "bad", `${err.code}${detail ? ` · ${detail}` : ""}`);
    }
  });
}

// ── 상품 ──────────────────────────────────────────────────────────
async function viewProducts(box) {
  const [page, rules] = await Promise.all([api("/products?size=100&sort=stock_asc"), api("/rules")]);
  const low = rules.find((r) => r.key === "product.low_stock_threshold");
  box.innerHTML = `<div class="panel">
    <div class="panel-h"><h2>상품 ${page.total}개</h2><span class="badge warn">재고 부족 기준: ${low?.value}개 이하 (룰)</span></div>
    <table class="data"><thead><tr><th>상품</th><th>공급자</th><th>카테고리</th><th class="r">가격</th><th class="r">재고</th><th>상태</th></tr></thead><tbody>
    ${page.items.map((p) => `<tr><td><b>${esc(p.name)}</b><div class="muted">${esc(Object.entries(p.attributes || {}).map(([k, v]) => `${k}: ${v}`).join(" · "))}</div></td><td>${esc(p.supplier_name)}</td><td>${esc(p.category_name || "—")}</td>
      <td class="r">${won(p.price)}</td><td class="r"><b>${p.stock}</b>${p.is_low_stock ? ` <span class="badge warn">부족</span>` : ""}</td><td>${badge(p.status)}</td></tr>`).join("")}
    </tbody></table></div>`;
}

// ── 주문 ──────────────────────────────────────────────────────────
async function viewOrders(box) {
  const [page, rules] = await Promise.all([api("/orders?size=100"), api("/rules")]);
  const win = rules.find((r) => r.key === "refund.window_days");
  const now = Date.now();
  box.innerHTML = `<div class="panel">
    <div class="panel-h"><h2>주문 ${page.total}건</h2><span class="badge accent">환불 가능 기간: 결제 후 ${win?.value}일 (룰)</span></div>
    <table class="data"><thead><tr><th>주문번호</th><th>고객</th><th>상태</th><th class="r">결제 금액</th><th>결제일</th><th>환불 가능</th><th class="r"></th></tr></thead><tbody>
    ${page.items.map((o) => {
      const until = o.refundable_until ? new Date(o.refundable_until).getTime() : null;
      const refund = until === null ? `<span class="muted">—</span>` : until >= now ? `<span class="badge good">~ ${fmtDate(o.refundable_until)}</span>` : `<span class="badge bad">기간 만료</span>`;
      const actions = [];
      if (o.status === "pending") actions.push(`<button class="btn btn-sm" data-act="pay" data-id="${o.id}">결제 처리</button>`);
      if (o.status === "paid") actions.push(`<button class="btn btn-sm" data-act="shipping" data-id="${o.id}">배송 시작</button>`);
      if (o.status === "shipping") actions.push(`<button class="btn btn-sm" data-act="delivered" data-id="${o.id}">배송 완료</button>`);
      if (!["cancelled", "refunded"].includes(o.status)) actions.push(`<button class="btn btn-sm btn-danger" data-act="cancel" data-id="${o.id}">${o.status === "pending" ? "취소" : "환불"}</button>`);
      return `<tr><td class="mono">${esc(o.order_no)}<div class="muted">${o.items.map((i) => `${esc(i.product_name)}×${i.quantity}`).join(", ")}</div></td><td>${esc(o.customer_name)}</td><td>${badge(o.status)}</td>
        <td class="r"><b>${won(o.total)}</b><div class="muted">수수료 ${won(o.commission_total)}</div></td><td class="muted">${fmtDate(o.paid_at)}</td><td>${refund}</td><td class="r"><div class="row-actions">${actions.join("")}</div></td></tr>`;
    }).join("")}
    </tbody></table></div>`;
  box.querySelectorAll("[data-act]").forEach((b) => b.addEventListener("click", async () => {
    const id = b.dataset.id; const act = b.dataset.act;
    try {
      if (act === "pay") await api(`/orders/${id}/pay`, { method: "POST" });
      else if (act === "cancel") await api(`/orders/${id}/cancel`, { method: "POST", body: { reason: "관리자 화면에서 처리" } });
      else await api(`/orders/${id}/status`, { method: "POST", body: { status: act } });
      toast("주문 상태를 변경했습니다", "good");
      viewOrders(box);
    } catch (e) {
      toast(e.message, "bad", e.code === "REFUND_WINDOW_EXPIRED" ? "룰 관리에서 '청약철회(환불) 가능 기간'을 늘리면 환불할 수 있습니다" : e.code);
    }
  }));
}

// ── 감사 로그 ─────────────────────────────────────────────────────
async function viewAudit(box) {
  const logs = await api("/audit-logs?limit=100");
  box.innerHTML = `<div class="panel">
    <div class="panel-h"><h2>감사 로그 ${logs.length}건</h2><span class="muted">GET /api/v1/audit-logs</span></div>
    ${logs.length ? `<table class="data"><thead><tr><th>시각</th><th>작업자</th><th>작업</th><th>대상</th><th>상세</th></tr></thead><tbody>
    ${logs.map((l) => `<tr><td class="muted">${fmtDate(l.created_at)}</td><td>${esc(l.actor)}</td><td><span class="badge">${esc(l.action)}</span></td><td class="mono">${esc(l.target_type)}:${esc(l.target_id)}</td><td class="mono muted">${esc(JSON.stringify(l.detail))}</td></tr>`).join("")}
    </tbody></table>` : `<div class="empty">아직 기록된 관리자 조치가 없습니다.</div>`}
  </div>`;
}

// ── 시작 ──────────────────────────────────────────────────────────
addEventListener("hashchange", () => { if (state.token) renderShell(); });
(async () => {
  if (!state.token) return renderLogin();
  try {
    state.user = await api("/auth/me");
    localStorage.setItem("demo_user", JSON.stringify(state.user));
    renderShell();
  } catch {
    logout(true);
  }
})();
