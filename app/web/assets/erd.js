import mermaid from "https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs";

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const DOCS = {
  users: "플랫폼 사용자 (관리자·운영자·공급자·고객 역할)",
  suppliers: "입점 공급자. 심사 상태와 개별 수수료율",
  categories: "상품 카테고리",
  products: "판매 상품. 자유 속성은 JSONB(attributes)",
  orders: "주문 헤더. 금액은 원 단위 정수",
  order_items: "주문 라인. 주문 시점 가격·수수료율 스냅샷 → 과거 정산 불변",
  rules: "운영 기준값(룰). 비개발자가 관리자 화면에서 수정",
  rule_history: "룰 변경 이력 (되돌리기 근거)",
  audit_logs: "관리자 조치 감사 로그",
};

const res = await fetch("/api/v1/meta/schema");
const schema = await res.json();
document.getElementById("tcount").textContent = `테이블 ${schema.tables.length}개`;

mermaid.initialize({ startOnLoad: false, theme: "neutral", er: { useMaxWidth: true }, securityLevel: "strict" });
try {
  const { svg } = await mermaid.render("erdSvg", schema.mermaid);
  document.getElementById("diagram").innerHTML = svg;
} catch (e) {
  document.getElementById("diagram").innerHTML = `<pre class="json">${esc(schema.mermaid)}</pre>`;
}

document.getElementById("tables").innerHTML = schema.tables.map((t) => `
  <div class="panel tbl">
    <div class="panel-h"><h3>${esc(t.name)}</h3><span class="muted">${esc(DOCS[t.name] || "")}</span></div>
    <table class="data"><thead><tr><th>컬럼</th><th>타입</th><th>제약</th></tr></thead><tbody>
      ${t.columns.map((c) => `<tr><td class="mono"><b>${esc(c.name)}</b></td><td class="mono muted">${esc(c.type)}</td><td>
        ${c.primary_key ? '<span class="badge accent">PK</span> ' : ""}${c.foreign_key ? `<span class="badge">FK → ${esc(c.foreign_key)}</span> ` : ""}${c.index && !c.primary_key ? '<span class="badge">INDEX</span> ' : ""}${c.nullable ? '<span class="muted">NULL 허용</span>' : '<span class="muted">NOT NULL</span>'}
      </td></tr>`).join("")}
    </tbody></table>
  </div>`).join("");
