// 배경: 마우스를 따라 흐르는 그라디언트 트레일 (Codegrid animated-gradients 응용)
(() => {
  const canvas = document.getElementById("trail");
  const ctx = canvas.getContext("2d");
  let mouseMoved = false;
  const pointer = { x: 0.5 * innerWidth, y: 0.5 * innerHeight };
  const params = { pointsNumber: 40, widthFactor: 10, spring: 0.25, friction: 0.5 };
  const trail = Array.from({ length: params.pointsNumber }, () => ({ x: pointer.x, y: pointer.y, dx: 0, dy: 0 }));
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;

  addEventListener("mousemove", (e) => { mouseMoved = true; pointer.x = e.clientX; pointer.y = e.clientY; });
  addEventListener("touchmove", (e) => { mouseMoved = true; pointer.x = e.targetTouches[0].clientX; pointer.y = e.targetTouches[0].clientY; }, { passive: true });

  function setup() { canvas.width = innerWidth; canvas.height = innerHeight; }
  setup();
  addEventListener("resize", setup);

  function update(t) {
    if (!mouseMoved) {
      pointer.x = (0.5 + 0.3 * Math.cos(0.002 * t) * Math.sin(0.005 * t)) * innerWidth;
      pointer.y = (0.5 + 0.2 * Math.cos(0.005 * t) + 0.1 * Math.cos(0.01 * t)) * innerHeight;
    }
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    trail.forEach((p, i) => {
      const prev = i === 0 ? pointer : trail[i - 1];
      const spring = i === 0 ? 0.4 * params.spring : params.spring;
      p.dx += (prev.x - p.x) * spring;
      p.dy += (prev.y - p.y) * spring;
      p.dx *= params.friction;
      p.dy *= params.friction;
      p.x += p.dx;
      p.y += p.dy;
    });
    const g = ctx.createLinearGradient(0, 0, canvas.width, canvas.height);
    g.addColorStop(0, "rgba(139, 92, 246, 1)");
    g.addColorStop(1, "rgba(59, 130, 246, 1)");
    ctx.strokeStyle = g;
    ctx.lineCap = "round";
    ctx.beginPath();
    ctx.moveTo(trail[0].x, trail[0].y);
    for (let i = 1; i < trail.length - 1; i++) {
      const xc = 0.5 * (trail[i].x + trail[i + 1].x);
      const yc = 0.5 * (trail[i].y + trail[i + 1].y);
      ctx.quadraticCurveTo(trail[i].x, trail[i].y, xc, yc);
      ctx.lineWidth = params.widthFactor * (params.pointsNumber - i);
      ctx.stroke();
    }
    ctx.lineTo(trail[trail.length - 1].x, trail[trail.length - 1].y);
    ctx.stroke();
    if (!reduce) requestAnimationFrame(update);
  }
  update(0);
})();

// 실시간 서버 상태 (메타 API)
(async () => {
  const box = document.getElementById("status");
  try {
    const t0 = performance.now();
    const res = await fetch("/api/v1/meta");
    const rtt = Math.round(performance.now() - t0);
    const m = await res.json();
    const gh = m.links.github;
    document.getElementById("gh-nav").href = gh;
    document.querySelectorAll(".gh-link").forEach((a) => { a.href = gh + (a.dataset.path || "#readme"); });
    box.innerHTML = [
      `<span class="chip"><span class="live"></span><b>서버 정상</b> 운영 중</span>`,
      `<span class="chip">DB <b>${m.database.engine}</b> · ${m.database.provider}</span>`,
      `<span class="chip">REST API <b>${m.counts.endpoints}개</b></span>`,
      `<span class="chip">테이블 <b>${m.counts.tables}개</b></span>`,
      `<span class="chip">운영 룰 <b>${m.counts.rules}개</b></span>`,
      `<span class="chip">API 응답 <b>${rtt}ms</b></span>`,
    ].join("");
  } catch (e) {
    box.innerHTML = `<span class="chip">서버가 깨어나는 중입니다. 잠시 후 새로고침해 주세요.</span>`;
  }
})();
