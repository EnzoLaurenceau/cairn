// The result as a picture people can post: the repo drawn as a cairn, one stone per dependency.
// Stones that moved slide off the pile in ember; their size is the number of files standing on them.
// Shapes are seeded by the package name, so the same scan always draws the same cairn.
export const CARD = { slate: "#14171C", bone: "#E6E1D3", ember: "#FF5A36", dim: "#8B8A84", font: "Overpass", mono: "Overpass Mono" };

const seed = (s) => { let h = 2166136261; for (const c of s) h = Math.imul(h ^ c.charCodeAt(0), 16777619); return () => ((h = Math.imul(h ^ (h >>> 15), 2246822507) >>> 0) / 2 ** 32); };
const short = (id) => id.replace(/^P-\w+:/, "");

function reason(d) {
  if (d.vulns?.length) return `${d.vulns.length} known vulnerabilit${d.vulns.length > 1 ? "ies" : "y"}`;
  const m = (d.why || "").match(/(\d+) major/);
  if (m) return `${m[1]} major versions behind`;
  return (d.why || d.status).split(":")[0].slice(0, 34);
}

function stone(ctx, x, y, rx, ry, rnd) {
  // 10 seeded points joined by curves through their midpoints: a smooth, irregular pebble
  const n = 10, pts = [];
  for (let i = 0; i < n; i++) {
    const a = (i / n) * Math.PI * 2, k = 1 + (rnd() - 0.5) * 0.18 - (Math.sin(a) > 0 ? 0.1 : 0); // flatter underside, like a stone that settled
    pts.push([x + Math.cos(a) * rx * k, y + Math.sin(a) * ry * k]);
  }
  const mid = (p, q) => [(p[0] + q[0]) / 2, (p[1] + q[1]) / 2];
  ctx.beginPath();
  ctx.moveTo(...mid(pts[n - 1], pts[0]));
  pts.forEach((p, i) => ctx.quadraticCurveTo(p[0], p[1], ...mid(p, pts[(i + 1) % n])));
  ctx.closePath();
}

// card = { owner, repo, deps, s: { stones, filesStanding }, sourcesRead }
export async function renderShareCard(card, { width = 1200, height = 630 } = {}) {
  const C = CARD;
  await Promise.all([`900 80px ${C.font}`, `600 28px ${C.font}`, `600 20px ${C.mono}`].map((f) => document.fonts.load(f).catch(() => {})));
  const cv = Object.assign(document.createElement("canvas"), { width, height });
  const ctx = cv.getContext("2d");
  ctx.fillStyle = C.slate; ctx.fillRect(0, 0, width, height);

  const byId = new Map(card.deps.map((d) => [`P-${d.eco}:${d.name}`, d]));
  const moved = [...card.s.stones].sort((a, b) => b.files - a.files);
  const holds = card.deps.filter((d) => d.status === "holds" || d.status === "unpinned").slice(0, 6);

  // The cairn: stones that hold, stacked big-to-small on the ground line.
  const cx = width * 0.77, ground = height - 74;
  const stack = holds.map((d) => { const r = seed(d.name); return { name: d.name, rx: 62 + r() * 48 }; }).sort((a, b) => b.rx - a.rx);
  const levels = [];
  let y = ground;
  for (const p of stack) {
    const rnd = seed(p.name), ry = p.rx * 0.44;
    y -= ry * 0.92;
    ctx.save(); ctx.translate(cx + (rnd() - 0.5) * 14, y); ctx.rotate((rnd() - 0.5) * 0.08);
    stone(ctx, 0, 0, p.rx, ry, seed(p.name)); ctx.fillStyle = C.bone; ctx.globalAlpha = 0.6 + rnd() * 0.35; ctx.fill();
    ctx.restore(); ctx.globalAlpha = 1;
    levels.push(y);
    y -= ry * 0.78; // the next stone sits a little into this one
  }
  const pileHalf = (stack[0]?.rx || 60) + 6;

  // Stones that moved: fallen off the pile, alternating sides, the heaviest (most files) lowest. Size = files standing on it.
  moved.slice(0, 5).forEach((m, i) => {
    const name = short(m.id), side = i % 2 ? -1 : 1, rnd = seed(name);
    const rx = 30 + 72 * Math.sqrt(m.files / Math.max(1, card.sourcesRead)), ry = rx * 0.44; // share of the repo, not of the biggest stone
    const lvl = levels.length ? levels[Math.min(levels.length - 1, Math.floor(i / 2) * 2)] : ground - ry;
    const fy = Math.min(ground - ry * 0.6, lvl + 30 + i * 6); // a fallen stone ends lower than where it sat
    let fx = cx + side * (pileHalf + rx * 0.75 + 8);
    fx = Math.max(width * 0.5 + rx, Math.min(width - rx - 18, fx));
    ctx.save(); ctx.translate(fx, fy); ctx.rotate(side * (0.18 + rnd() * 0.12));
    stone(ctx, 0, 0, rx, ry, seed(name)); ctx.fillStyle = C.ember; ctx.fill();
    ctx.restore();
    if (m.files) { // named under the ground line, where nothing else is drawn
      ctx.font = `600 16px ${C.mono}`; ctx.fillStyle = C.ember; ctx.textAlign = "center";
      ctx.fillText(`${name} · ${m.files} file${m.files > 1 ? "s" : ""}`, Math.max(width * 0.5 + 130, Math.min(width - 100, fx)), ground + 30);
    }
  });
  ctx.strokeStyle = C.dim; ctx.globalAlpha = 0.45; ctx.beginPath(); ctx.moveTo(width * 0.5 + 10, ground + 2); ctx.lineTo(width - 24, ground + 2); ctx.stroke(); ctx.globalAlpha = 1;

  // Words, left column.
  const L = 64, fit = (text, weight, size, maxW, fam = C.font) => { let s = size; do ctx.font = `${weight} ${s}px ${fam}`; while (ctx.measureText(text).width > maxW && --s > 20); return s; };
  ctx.textAlign = "left"; ctx.fillStyle = C.dim; ctx.font = `600 18px ${C.mono}`;
  ctx.fillText(`CAIRN · ${new Date().toISOString().slice(0, 10)} · RE-CHECKED LIVE`, L, 78);
  const n = moved.length, repo = `${card.owner}/${card.repo}`;
  const head = n ? `${n} stone${n > 1 ? "s" : ""} moved` : "Every stone holds";
  fit(head, 900, 82, 560); ctx.fillStyle = n ? C.ember : C.bone; ctx.fillText(head, L, 170);
  fit(`under ${repo}`, 800, 50, 560); ctx.fillStyle = C.bone; ctx.fillText(`under ${repo}`, L, 232);
  ctx.font = `600 27px ${C.font}`; ctx.fillStyle = C.bone;
  ctx.fillText(n ? `${card.s.filesStanding} of ${card.sourcesRead} files stand on them.` : `${card.deps.length} dependencies re-checked. Today.`, L, 290);
  ctx.font = `600 20px ${C.mono}`;
  moved.slice(0, 4).forEach((m, i) => {
    const d = byId.get(m.id) || {};
    ctx.fillStyle = C.ember; ctx.fillText(m.status === "broken" ? "✕" : "↘", L, 350 + i * 36);
    ctx.fillStyle = C.bone; fit(`${short(m.id)} ${d.version || ""} · ${reason(d)}`, 600, 20, 520, C.mono);
    ctx.fillText(`${short(m.id)} ${d.version || ""} · ${reason(d)}`, L + 30, 350 + i * 36);
  });
  ctx.font = `600 18px ${C.mono}`; ctx.fillStyle = C.dim;
  ctx.fillText("scan yours → enzolaurenceau.github.io/cairn/scan.html", L, height - 48);
  return cv;
}

// Share as an image where the browser can (phones), else download it. Returns what happened, for the status line.
export async function shareCard(card, text) {
  const cv = await renderShareCard(card);
  const blob = await new Promise((ok) => cv.toBlob(ok, "image/png"));
  const file = new File([blob], `cairn-${card.owner}-${card.repo}.png`, { type: "image/png" });
  if (navigator.canShare?.({ files: [file] })) {
    try { await navigator.share({ files: [file], text }); return "shared"; } catch (e) { if (e.name === "AbortError") return "cancelled"; }
  }
  const a = Object.assign(document.createElement("a"), { href: URL.createObjectURL(blob), download: file.name });
  a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  return "downloaded " + file.name;
}
