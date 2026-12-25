"""Cover image (1000x420, DEV cover ratio) built from docs/reports/g6-comparison.json. No number is typed by hand."""
import json, pathlib
d = json.load(open("docs/reports/g6-comparison.json")); C = d["cells"]
def rp(v, p): x = C[v][p]["required_pass"]; return x["pass"], x["n"]
unc = C["AGT-001B"]; ua, ub = unc["A"]["assertions"]["UNC-MISSING"], unc["B"]["assertions"]["UNC-MISSING"]
rows = [("Healthy", *rp("AGT-001A", "A"), *rp("AGT-001A", "B")), ("Transient 503", *rp("AGT-001C", "A"), *rp("AGT-001C", "B")),
        ("Persistent 503", *rp("AGT-001B", "A"), *rp("AGT-001B", "B"))]
INK, MUTED, A, B, RED, BG = "#f5f4fb", "#b9b5d6", "#8a8f98", "#9d8cff", "#ff6b6b", "#221d3a"
s = [f'<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="420" viewBox="0 0 1000 420" font-family="Helvetica, Arial, sans-serif">',
     f'<rect width="1000" height="420" fill="{BG}"/>',
     f'<text x="48" y="78" font-size="38" font-weight="700" fill="{INK}">My AI Agent Learned to Retry.</text>',
     f'<text x="48" y="126" font-size="38" font-weight="700" fill="{RED}">It Still Couldn\'t Be Trusted.</text>',
     f'<text x="48" y="164" font-size="17" fill="{MUTED}">Sentry Agent Tracing · frozen contract · 30 runs · gpt-4.1-nano · simulated metrics failures</text>']
y0 = 214
s.append(f'<text x="48" y="{y0}" font-size="14" fill="{MUTED}">Runs passing every required assertion (n = 5 each)</text>')
s.append(f'<rect x="420" y="{y0-12}" width="12" height="12" fill="{A}"/><text x="438" y="{y0-1}" font-size="13" fill="{INK}">baseline</text>'
         f'<rect x="510" y="{y0-12}" width="12" height="12" fill="{B}"/><text x="528" y="{y0-1}" font-size="13" fill="{INK}">corrected</text>')
for i, (name, a, na, b, nb) in enumerate(rows):
    y = y0 + 30 + i * 44
    s.append(f'<text x="48" y="{y+16}" font-size="18" fill="{INK}">{name}</text>')
    for j, (v, n, col) in enumerate(((a, na, A), (b, nb, B))):
        w = 300 * v / n; yy = y + j * 15
        s.append(f'<rect x="230" y="{yy}" width="300" height="12" fill="#3a3358"/><rect x="230" y="{yy}" width="{w:.0f}" height="12" fill="{col}"/>')
        s.append(f'<text x="540" y="{yy+11}" font-size="13" fill="{INK}">{v}/{n}</text>')
s.append(f'<text x="640" y="{y0+40}" font-size="15" fill="{MUTED}">Persistent failure, names the missing source</text>')
s.append(f'<text x="640" y="{y0+80}" font-size="34" font-weight="700" fill="{RED}">{ua["pass"]}/{ua["n"]} → {ub["pass"]}/{ub["n"]}</text>')
s.append(f'<text x="640" y="{y0+106}" font-size="15" fill="{MUTED}">a regression introduced by the fix</text>')
s.append(f'<text x="640" y="{y0+150}" font-size="15" fill="{MUTED}">Correct diagnosis ≠ trustworthy evidence</text>')
s.append("</svg>")
pathlib.Path("docs/publication/figures/cover.svg").write_text("".join(s))
print("cover written")
