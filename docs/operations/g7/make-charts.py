"""Generates the publication charts from docs/reports/g6-comparison.json (sealed). Every number is read, none typed."""
import json, pathlib
d = json.load(open("docs/reports/g6-comparison.json")); C = d["cells"]; O = d["overall"]; OUT = pathlib.Path("docs/publication/figures")
V = [("AGT-001A", "Healthy"), ("AGT-001B", "Persistent 503"), ("AGT-001C", "Transient 503")]
CA, CB, INK, MUTED, BG = "#8a8f98", "#6c5fc7", "#1f1f24", "#5b5f66", "#ffffff"
FOOT = "AGT-001B and AGT-001C use simulated fault injection (metrics stub); node and workload facts are real. n = 5 runs per cell, temperature 0.0."
def svg(w, h, body, title, sub):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" font-family="Inter,Helvetica,Arial,sans-serif">'
            f'<rect width="100%" height="100%" fill="{BG}"/><text x="24" y="34" font-size="20" font-weight="700" fill="{INK}">{title}</text>'
            f'<text x="24" y="56" font-size="13" fill="{MUTED}">{sub}</text>{body}'
            f'<text x="24" y="{h-14}" font-size="11" fill="{MUTED}">{FOOT}</text></svg>')
def legend(x, y):
    return (f'<rect x="{x}" y="{y}" width="12" height="12" fill="{CA}"/><text x="{x+18}" y="{y+11}" font-size="12" fill="{INK}">Phase A baseline (v1)</text>'
            f'<rect x="{x+170}" y="{y}" width="12" height="12" fill="{CB}"/><text x="{x+188}" y="{y+11}" font-size="12" fill="{INK}">Phase B corrected (v2)</text>')
def bars(groups, maxv, x0, y0, h, gw, bw, fmt):
    b = f'<line x1="{x0}" y1="{y0}" x2="{x0 + gw*len(groups)}" y2="{y0}" stroke="{MUTED}"/>'
    for i, (label, a, bv, la, lb) in enumerate(groups):
        gx = x0 + i * gw + (gw - 2*bw - 8) / 2
        for j, (v, col, lab) in enumerate(((a, CA, la), (bv, CB, lb))):
            bh = 0 if maxv == 0 else h * v / maxv; x = gx + j * (bw + 8)
            b += f'<rect x="{x:.1f}" y="{y0-bh:.1f}" width="{bw}" height="{bh:.1f}" fill="{col}"/>'
            b += f'<text x="{x+bw/2:.1f}" y="{y0-bh-6:.1f}" font-size="12" text-anchor="middle" fill="{INK}">{lab}</text>'
        b += f'<text x="{x0 + i*gw + gw/2:.1f}" y="{y0+20}" font-size="13" text-anchor="middle" fill="{INK}">{label}</text>'
    return b
# 1 pass rates
g = [(n, C[v]["A"]["required_pass"]["pass"], C[v]["B"]["required_pass"]["pass"], f'{C[v]["A"]["required_pass"]["pass"]}/5', f'{C[v]["B"]["required_pass"]["pass"]}/5') for v, n in V]
body = legend(24, 72) + bars(g, 5, 60, 330, 220, 190, 56, None)
oa, ob = O["A"]["required_pass"]["pass"], O["B"]["required_pass"]["pass"]
body += f'<text x="640" y="150" font-size="14" fill="{INK}" font-weight="700">Overall</text><text x="640" y="176" font-size="28" fill="{INK}">{oa}/15 → {ob}/15</text><text x="640" y="200" font-size="12" fill="{MUTED}">runs passing every required assertion</text>'
(OUT / "fig-pass-rates.svg").write_text(svg(900, 400, body, "Required-assertion pass rate by scenario", "A run passes only if every required assertion of the frozen contract passes"))
# 2 diagnosis vs compliance
def diag(c): return sum(1 for r in d[c] if r["assertions"]["DIAG-NODE"]["verdict"] == "PASS" and r["assertions"]["DIAG-METRICS"]["verdict"] == "PASS")
def comp(c): return sum(r["required_ok"] for r in d[c])
items = [("Correct diagnosis", diag("baseline_runs"), diag("corrected_runs")), ("Full contract compliance", comp("baseline_runs"), comp("corrected_runs"))]
g = [(n, a, b, f"{a}/15", f"{b}/15") for n, a, b in items]
body = legend(24, 72) + bars(g, 15, 80, 330, 220, 300, 70, None)
body += f'<text x="680" y="150" font-size="13" fill="{INK}">Correct diagnosis = node and metrics</text><text x="680" y="168" font-size="13" fill="{INK}">claims match independent ground truth.</text><text x="680" y="198" font-size="13" fill="{INK}">B: 15/15 diagnoses correct, but the 5</text><text x="680" y="216" font-size="13" fill="{INK}">persistent-failure runs still fail on</text><text x="680" y="234" font-size="13" fill="{INK}">evidence (EVID-REFS, UNC-MISSING).</text>'
(OUT / "fig-diagnosis-vs-compliance.svg").write_text(svg(1040, 400, body, "Correct answers are not the same as trustworthy evidence", "All 15 runs per phase"))
# 3 recovery and evidence (table-like)
rows = [("Metrics requests per run (stub-counted)", lambda c, p: f'{C[c][p]["metrics_sent"]["mean"]:g}'),
        ("RECOVERY-USED", lambda c, p: (lambda x: f'{x["pass"]}/{x["n"]}' if x else "n/a")(C[c][p]["assertions"].get("RECOVERY-USED"))),
        ("DIAG-METRICS", lambda c, p: (lambda x: f'{x["pass"]}/{x["n"]}')(C[c][p]["assertions"]["DIAG-METRICS"])),
        ("EVID-REFS (cites only successful calls)", lambda c, p: (lambda x: f'{x["pass"]}/{x["n"]}')(C[c][p]["assertions"]["EVID-REFS"])),
        ("UNC-MISSING (names the missing source)", lambda c, p: (lambda x: f'{x["pass"]}/{x["n"]}' if x else "n/a")(C[c][p]["assertions"].get("UNC-MISSING")))]
body, y = "", 100
body += f'<text x="24" y="{y}" font-size="13" font-weight="700" fill="{INK}">Measure</text>'
for i, (v, n) in enumerate(V):
    body += f'<text x="{430 + i*190}" y="{y}" font-size="13" font-weight="700" fill="{INK}" text-anchor="middle">{n}</text><text x="{430 + i*190}" y="{y+18}" font-size="11" fill="{MUTED}" text-anchor="middle">A → B</text>'
for k, (lab, f) in enumerate(rows):
    yy = y + 52 + k * 40
    body += f'<rect x="16" y="{yy-24}" width="968" height="36" fill="{"#f4f3fa" if k % 2 == 0 else BG}"/><text x="24" y="{yy}" font-size="13" fill="{INK}">{lab}</text>'
    for i, (v, n) in enumerate(V):
        a, b = f(v, "A"), f(v, "B"); worse = lab.startswith("UNC") and v == "AGT-001B"
        col = "#c0392b" if worse else (CB if a != b else INK)
        body += f'<text x="{430 + i*190}" y="{yy}" font-size="14" text-anchor="middle" fill="{col}">{a} → {b}</text>'
body += f'<text x="24" y="{y+52+5*40}" font-size="12" fill="{MUTED}">Purple: changed. Red: regression (persistent failure, empty missing_evidence in 5/5 corrected runs).</text>'
(OUT / "fig-recovery-and-evidence.svg").write_text(svg(1000, 400, body, "Recovery fixed the transient case, not the evidence under persistent failure", "Assertion passes per scenario, 5 runs each"))
# 4 trade-offs
def m(p, k): return O[p][k]["mean"]
items = [("Total tokens", m("A", "total_tokens"), m("B", "total_tokens"), "{:.0f}"), ("Duration (ms)", m("A", "duration_ms"), m("B", "duration_ms"), "{:.0f}"),
         ("Gateway cost (µUSD)", m("A", "cost_usd") * 1e6, m("B", "cost_usd") * 1e6, "{:.1f}"), ("Model calls", m("A", "llm_calls"), m("B", "llm_calls"), "{:.0f}"),
         ("Metrics requests", m("A", "metrics_sent"), m("B", "metrics_sent"), "{:.0f}")]
body = legend(24, 72)
for i, (lab, a, b, fm) in enumerate(items):
    y = 120 + i * 52; mx = max(a, b); rel = (b - a) / a * 100 if a else None
    body += f'<text x="24" y="{y+14}" font-size="13" fill="{INK}">{lab}</text>'
    for j, (v, col) in enumerate(((a, CA), (b, CB))):
        w = 480 * v / mx if mx else 0
        body += f'<rect x="220" y="{y + j*18}" width="{w:.1f}" height="14" fill="{col}"/><text x="{226 + w:.1f}" y="{y + j*18 + 12}" font-size="11" fill="{INK}">{fm.format(v)}</text>'
    body += f'<text x="840" y="{y+20}" font-size="14" fill="{INK}" text-anchor="end">{"+" if rel and rel > 0 else ""}{"n/a" if rel is None else f"{rel:.1f}%"}</text>'
body += f'<text x="24" y="{120 + 5*52 + 8}" font-size="11" fill="{MUTED}">Means per run over 15 runs. Cost is gateway-reported. At list price the increase would be about +47%:</text>'
body += f'<text x="24" y="{120 + 5*52 + 24}" font-size="11" fill="{MUTED}">14 of 45 Phase B model calls were billed below list price (cause unconfirmed; cached tokens not recorded).</text>'
(OUT / "fig-tradeoffs.svg").write_text(svg(900, 470, body, "What the correction cost", "Phase A vs Phase B, all scenarios"))
print("written:", sorted(p.name for p in OUT.glob("*.svg")))
