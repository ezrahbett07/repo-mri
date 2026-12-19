"""Self-contained HTML report: inline JSON + hand-rolled SVG, no CDN.

Renders with JS disabled (tables are plain HTML); JS only powers filters.
"""
from __future__ import annotations

import html
import json
import math


def _fmt(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}k"
    return str(n)


def _svg_scatter(points: list[dict], width: int = 860, height: int = 420) -> str:
    """churn (x, log) vs complexity (y, log), radius by commits."""
    if not points:
        return "<p class='empty'>no files to plot</p>"
    pad_l, pad_b, pad_t, pad_r = 60, 44, 16, 16
    xs = [max(1, p["churn"]) for p in points]
    ys = [max(1, p["complexity"]) for p in points]
    x0, x1 = math.log10(min(xs)), math.log10(max(xs))
    y0, y1 = math.log10(min(ys)), math.log10(max(ys))
    x0, x1 = (x0, x0 if x1 == x0 else x1)
    y0, y1 = (y0, y0 if y1 == y0 else y1)

    def X(v):
        return pad_l + (math.log10(max(1, v)) - x0) / (x1 - x0 or 1) * (width - pad_l - pad_r)

    def Y(v):
        return height - pad_b - (math.log10(max(1, v)) - y0) / (y1 - y0 or 1) * (height - pad_t - pad_b)

    max_commits = max(1, max(p["commits"] for p in points))
    parts = [
        f'<svg viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img">'
    ]
    # quadrant guides
    for i in range(5):
        gx = pad_l + i * (width - pad_l - pad_r) / 4
        parts.append(f'<line x1="{gx:.1f}" y1="{pad_t}" x2="{gx:.1f}" y2="{height - pad_b}" stroke="#2a2f3a"/>')
    for i in range(5):
        gy = pad_t + i * (height - pad_t - pad_b) / 4
        parts.append(f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{width - pad_r}" y2="{gy:.1f}" stroke="#2a2f3a"/>')
    for p in points:
        cx, cy = X(p["churn"]), Y(p["complexity"])
        r = 3 + 6 * math.sqrt(p["commits"] / max_commits)
        color = "#d95f59" if p["percentile"] >= 90 else ("#d9a13b" if p["percentile"] >= 70 else "#4f8cff")
        tip = html.escape(f"{p['path']} — score {p['score']}, churn {p['churn']}, complexity {p['complexity']}")
        parts.append(
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="{color}" fill-opacity="0.75" stroke="#0f1115">'
            f"<title>{tip}</title></circle>"
        )
    # axis labels (log ticks)
    for i in range(5):
        gx = pad_l + i * (width - pad_l - pad_r) / 4
        val = 10 ** (x0 + (x1 - x0 or 1) * i / 4)
        parts.append(f'<text x="{gx:.1f}" y="{height - 26}" fill="#8a92a3" font-size="11" text-anchor="middle">{_fmt(int(val))}</text>')
    parts.append(f'<text x="{width / 2:.0f}" y="{height - 8}" fill="#8a92a3" font-size="12" text-anchor="middle">churn (lines added+deleted, log)</text>')
    for i in range(5):
        gy = pad_t + i * (height - pad_t - pad_b) / 4
        val = 10 ** (y0 + (y1 - y0 or 1) * (4 - i) / 4)
        parts.append(f'<text x="{pad_l - 8}" y="{gy + 4:.1f}" fill="#8a92a3" font-size="11" text-anchor="end">{int(val)}</text>')
    parts.append("</svg>")
    return "".join(parts)


def _svg_package_graph(package_edges: list[list[str]], width: int = 860, height: int = 460) -> str:
    """Deterministic circular layout of the package-level import graph."""
    nodes = sorted({n for e in package_edges for n in e})
    if not nodes:
        return "<p class='empty'>no internal package edges resolved</p>"
    import math

    cx, cy = width / 2, height / 2 + 8
    radius = min(width, height) / 2 - 46
    pos = {}
    for i, node in enumerate(nodes):
        angle = 2 * math.pi * i / len(nodes)
        pos[node] = (cx + radius * math.cos(angle), cy + radius * math.sin(angle))

    parts = [f'<svg viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img">']
    for a, b in package_edges:
        x1, y1 = pos[a]
        x2, y2 = pos[b]
        parts.append(
            f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="#4f8cff" stroke-opacity="0.45" stroke-width="1.2"/>'
        )
    for node in nodes:
        x, y = pos[node]
        parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="5" fill="#59c2ff"><title>{html.escape(node)}</title></circle>')
        # label outside the circle
        lx, ly = pos[node]
        dx, dy = lx - cx, ly - cy
        norm = math.hypot(dx, dy) or 1
        tx, ty = lx + 16 * dx / norm, ly + 16 * dy / norm
        anchor = "start" if dx >= 0 else "end"
        parts.append(
            f'<text x="{tx:.1f}" y="{ty + 4:.1f}" fill="#8a92a3" font-size="11" text-anchor="{anchor}">{html.escape(node)}</text>'
        )
    parts.append("</svg>")
    return "".join(parts)


def render_html(report: dict) -> str:
    repo = report["repo"]
    hotspots = report["metrics"]["churn_hotspots"]
    analyzer = report["analyzer"]
    graph = report.get("graph", {})
    package_edges = [tuple(e) for e in graph.get("package_edges", [])]
    cycles = graph.get("cycles", [])
    knowledge = report.get("knowledge", {})
    kg_packages = knowledge.get("packages", [])
    kg_authors = knowledge.get("top_authors", [])
    kg_stale = knowledge.get("stale_owners", [])

    top_rows = ""
    for h in hotspots[:60]:
        top_rows += (
            "<tr>"
            f"<td><code>{html.escape(h['path'])}</code></td>"
            f"<td class='num'>{h['score']:,}</td>"
            f"<td class='num'>{h['churn']:,}</td>"
            f"<td class='num'>{h['complexity']:,}</td>"
            f"<td class='num'>{h['commits']:,}</td>"
            f"<td class='num'>{h['authors']}</td>"
            f"<td class='num'>{h['percentile']:.0f}</td>"
            "</tr>"
        )

    notes = "".join(f"<li>{html.escape(n)}</li>" for n in analyzer["notes"])
    cycles_html = "".join(
        f"<tr><td class='num'>{i}</td><td><code>{html.escape(' → '.join(c[:6]))}</code>"
        f"{' …' if len(c) > 6 else ''}</td><td class='num'>{len(c)}</td></tr>"
        for i, c in enumerate(cycles[:20], 1)
    ) or "<tr><td colspan='3' class='empty'>no cycles detected</td></tr>"
    package_count = len({n for e in package_edges for n in e})

    def _bf_color(n: int) -> str:
        return {"1": "var(--bad)", "2": "var(--warn)"}.get(str(n), "var(--ok)")

    packages_html = "".join(
        f"<tr><td><code>{html.escape(p['package'])}</code></td>"
        f"<td class='num'>{p['files']:,}</td><td class='num'>{p['commits']:,}</td>"
        f"<td class='num'>{p['authors']}</td>"
        f"<td class='num' style='color:{_bf_color(p['bus_factor'])}'>{p['bus_factor']}</td>"
        f"<td><code>{html.escape(p['top_author'])}</code></td>"
        f"<td class='num'>{p['top_share']:.0%}</td></tr>"
        for p in kg_packages[:25]
    ) or "<tr><td colspan='7' class='empty'>no packages analyzed</td></tr>"

    authors_html = "".join(
        f"<tr><td><code>{html.escape(a['author'])}</code></td>"
        f"<td class='num'>{a['commits']:,}</td><td class='num'>{a['files']:,}</td>"
        f"<td class='num'>{a['share']:.1%}</td></tr>"
        for a in kg_authors[:12]
    ) or "<tr><td colspan='4' class='empty'>no authors</td></tr>"

    stale_html = "".join(
        f"<tr><td><code>{html.escape(s['path'])}</code></td>"
        f"<td><code>{html.escape(s['primary_author'])}</code></td>"
        f"<td class='num'>{s['age_days']:.0f}</td></tr>"
        for s in kg_stale[:25]
    ) or (
        "<tr><td colspan='3' class='empty'>no owners stale (all touched within "
        f"{knowledge.get('stale_days', 90):.0f} days of HEAD)</td></tr>"
    )

    deadcode = report.get("dead_code", {})
    dead_exports = deadcode.get("dead_exports", [])
    dead_stats = deadcode.get("stats", {})
    dead_html = "".join(
        f"<tr><td><code>{html.escape(d['file'])}</code></td>"
        f"<td><code>{html.escape(d['export'])}</code></td></tr>"
        for d in dead_exports[:40]
    ) or (
        "<tr><td colspan='2' class='empty'>no dead exports found — every public "
        "name is imported somewhere (or lives in an entrypoint)</td></tr>"
    )

    deps = report.get("dependencies", {})
    dep_rows = "".join(
        f"<tr><td><code>{html.escape(m['manifest'])}</code></td>"
        f"<td class='num'>{m['declared']}</td>"
        f"<td class='num'>{m['unused_count']}{' (' + html.escape(', '.join(m['unused'][:6])) + (' …' if m['unused_count'] > 6 else '') + ')' if m['unused_count'] else ''}</td>"
        f"<td class='num' style='color:var(--bad)'>{m['missing_count']}{' (' + html.escape(', '.join(m['missing'][:6])) + (' …' if m['missing_count'] > 6 else '') + ')' if m['missing_count'] else ''}</td></tr>"
        for m in deps.get("manifests", [])
    ) or "<tr><td colspan='4' class='empty'>no manifests found</td></tr>"
    json_blob = json.dumps(report).replace("</", "<\\/")

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>repo-mri — {html.escape(repo['name'])}</title>
<style>
:root {{ --bg:#0f1115; --panel:#171a21; --line:#262b36; --text:#d8dce3; --muted:#8a92a3; --accent:#4f8cff; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--bg); color:var(--text); font:14px/1.5 system-ui,"Segoe UI",sans-serif; }}
header {{ padding:16px 22px; border-bottom:1px solid var(--line); background:var(--panel); }}
header h1 {{ margin:0; font-size:18px; }}
header .meta {{ color:var(--muted); font-size:13px; margin-top:4px; }}
main {{ padding:18px 22px; max-width:980px; }}
section {{ background:var(--panel); border:1px solid var(--line); border-radius:10px; padding:14px 16px; margin-bottom:16px; }}
h2 {{ font-size:13px; text-transform:uppercase; letter-spacing:.1em; color:var(--muted); margin:0 0 10px; }}
table {{ width:100%; border-collapse:collapse; font-size:13px; }}
th, td {{ padding:5px 8px; border-bottom:1px solid var(--line); text-align:left; }}
th {{ color:var(--muted); font-weight:600; font-size:11px; text-transform:uppercase; letter-spacing:.06em; }}
td.num, th.num {{ text-align:right; font-variant-numeric:tabular-nums; }}
code {{ font-family:ui-monospace,monospace; font-size:12px; }}
.kpis {{ display:flex; gap:12px; flex-wrap:wrap; }}
.kpi {{ background:#10131a; border:1px solid var(--line); border-radius:8px; padding:8px 14px; }}
.kpi .k {{ font-size:11px; color:var(--muted); text-transform:uppercase; }}
.kpi .v {{ font-size:18px; font-weight:600; }}
ul.notes {{ color:var(--muted); font-size:12px; margin:6px 0 0; padding-left:18px; }}
input[type=search] {{ width:100%; background:#10131a; color:var(--text); border:1px solid var(--line); border-radius:6px; padding:6px 8px; margin-bottom:8px; }}
svg {{ max-width:100%; height:auto; }}
.empty {{ color:var(--muted); }}
footer {{ padding:12px 22px; color:var(--muted); font-size:12px; }}
</style>
</head>
<body>
<header>
  <h1>repo-mri</h1>
  <div class="meta">{html.escape(repo['name'])} — {repo['commits']:,} commits, {len(repo['authors'])} authors</div>
</header>
<main>
  <section>
    <h2>Overview</h2>
    <div class="kpis">
      <div class="kpi"><div class="k">files tracked</div><div class="v">{len(report['files']):,}</div></div>
      <div class="kpi"><div class="k">python files analyzed</div><div class="v">{len(report['python_analysis']):,}</div></div>
      <div class="kpi"><div class="k">hotspots</div><div class="v">{len(hotspots):,}</div></div>
    </div>
    <ul class="notes">{notes}</ul>
  </section>

  <section>
    <h2>Churn × complexity hotspots (radius = commits, red = top decile)</h2>
    {_svg_scatter(hotspots)}
  </section>

  <section>
    <h2>Package dependencies ({package_count} packages, {len(package_edges)} edges)</h2>
    {_svg_package_graph(package_edges)}
  </section>

  <section>
    <h2>Import cycles (Tarjan SCC)</h2>
    <table>
      <thead><tr><th class="num">#</th><th>members</th><th class="num">size</th></tr></thead>
      <tbody>{cycles_html}</tbody>
    </table>
  </section>

  <section>
    <h2>Knowledge — package bus factor (red = 1, amber = 2) & ownership</h2>
    <table>
      <thead><tr><th>package</th><th class="num">files</th><th class="num">commits</th>
      <th class="num">authors</th><th class="num">bus factor</th><th>top owner</th><th class="num">share</th></tr></thead>
      <tbody>{packages_html}</tbody>
    </table>
  </section>

  <section>
    <h2>Top authors (commit-weighted)</h2>
    <table>
      <thead><tr><th>author</th><th class="num">commits</th><th class="num">files</th><th class="num">share</th></tr></thead>
      <tbody>{authors_html}</tbody>
    </table>
  </section>

  <section>
    <h2>Stale owners (untouched files, {knowledge.get('stale_days', 90):.0f}+ days before HEAD)</h2>
    <table>
      <thead><tr><th>file</th><th>primary owner</th><th class="num">age (days)</th></tr></thead>
      <tbody>{stale_html}</tbody>
    </table>
  </section>

  <section>
    <h2>Dead exports ({dead_stats.get('dead_count', 0)} public names nobody imports; entrypoints excluded)</h2>
    <table>
      <thead><tr><th>file</th><th>export</th></tr></thead>
      <tbody>{dead_html}</tbody>
    </table>
  </section>

  <section>
    <h2>Declared vs imported ({deps.get('total_unused', 0)} unused, {deps.get('total_missing', 0)} missing)</h2>
    <p class="hint">unused = declared but never imported (build tooling lands
    here legitimately); missing = imported but not declared anywhere in the
    repo. Python module→package mapping is ambiguous, so missing is reported
    for node only.</p>
    <table>
      <thead><tr><th>manifest</th><th class="num">declared</th><th class="num">unused</th><th class="num">missing</th></tr></thead>
      <tbody>{dep_rows}</tbody>
    </table>
  </section>

  <section>
    <h2>Top files</h2>
    <input type="search" id="filter" placeholder="filter paths…" oninput="filterRows(this.value)"/>
    <table id="files">
      <thead><tr>
        <th>path</th><th class="num">score</th><th class="num">churn</th>
        <th class="num">complexity</th><th class="num">commits</th><th class="num">authors</th><th class="num">pct</th>
      </tr></thead>
      <tbody>{top_rows}</tbody>
    </table>
  </section>
</main>
<footer>repo-mri v1 · report schema v{report['schemaVersion']} · python: {html.escape(analyzer['modes']['python'])}; typescript: {html.escape(analyzer['modes']['typescript'])} · generated offline</footer>
<script>window.__REPORT__ = {json_blob};</script>
<script>
function filterRows(q) {{
  q = q.toLowerCase();
  document.querySelectorAll('#files tbody tr').forEach((tr) => {{
    tr.style.display = tr.textContent.toLowerCase().includes(q) ? '' : 'none';
  }});
}}
</script>
</body>
</html>
"""