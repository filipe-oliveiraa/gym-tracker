// Measures the current screen (used by tests/e2e.py; see docs/ux-review.md):
// touch targets (WCAG 2.5.8 minimum 24 px; under 44 px is reported as small), text contrast (WCAG AA 4.5:1, 3:1 large),
// text under 12 px, sideways overflow, controls without an accessible name.
() => {
  const vis = (el) => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== "hidden" && s.display !== "none" && +s.opacity > 0.05 && !el.closest(".hidden"); };
  const name = (el) => (el.getAttribute("aria-label") || el.innerText || el.value || el.placeholder || el.title || "").trim().replace(/\s+/g, " ").slice(0, 50);
  const lum = (c) => { const m = c.match(/[\d.]+/g); if (!m) return null; const [r, g, b] = m.slice(0, 3).map((v) => { v = v / 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  const alpha = (c) => { const m = c.match(/[\d.]+/g); return m && m.length > 3 ? +m[3] : 1; };
  const bgOf = (el) => { for (let e = el; e; e = e.parentElement) { const c = getComputedStyle(e).backgroundColor; if (alpha(c) > 0.5) return c; } return getComputedStyle(document.body).backgroundColor; };
  const out = { small: [], tiny: [], contrast: [], font: [], overflow: [], unnamed: [] };
  const W = innerWidth;
  if (document.querySelector("#page").scrollWidth > W + 1) out.overflow.push(`page scrolls sideways: ${document.querySelector("#page").scrollWidth}px`);
  for (const el of document.querySelectorAll("button, a[href], input, select, textarea, summary, [role=button], [role=tab], [role=radio]")) {
    if (!vis(el)) continue;
    const r = el.getBoundingClientRect();
    const label = `${el.tagName.toLowerCase()}${el.className && typeof el.className === "string" ? "." + el.className.split(" ")[0] : ""} "${name(el)}"`;
    if (r.width < 24 || r.height < 24) out.tiny.push(`${label} ${Math.round(r.width)}x${Math.round(r.height)}`);
    else if (r.width < 44 || r.height < 44) out.small.push(`${label} ${Math.round(r.width)}x${Math.round(r.height)}`);
    if (!name(el) && !el.labels?.length && !el.closest("label")) out.unnamed.push(label);
    if (r.right > W + 1) out.overflow.push(`${label} ends at ${Math.round(r.right)}px`);
  }
  const seen = new Set();
  for (const el of document.querySelectorAll("body *")) {
    if (!vis(el) || seen.has(el)) continue;
    const own = [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim());
    if (!own) continue;
    seen.add(el);
    const s = getComputedStyle(el), fs = parseFloat(s.fontSize), bold = +s.fontWeight >= 700;
    const fg = lum(s.color), bg = lum(bgOf(el));
    if (fg == null || bg == null) continue;
    const ratio = (Math.max(fg, bg) + 0.05) / (Math.min(fg, bg) + 0.05);
    const large = fs >= 24 || (bold && fs >= 18.66);
    const txt = el.innerText.trim().replace(/\s+/g, " ").slice(0, 40);
    if (ratio < (large ? 3 : 4.5) && alpha(s.color) > 0.5) out.contrast.push(`"${txt}" ${ratio.toFixed(2)}:1 (${fs}px)`);
    if (fs < 12) out.font.push(`"${txt}" ${fs}px`);
  }
  for (const k in out) out[k] = [...new Set(out[k])];
  return out;
}
