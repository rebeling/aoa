# /// script
# requires-python = ">=3.11"
# ///
"""Architecture map: reads the tables in wiki/connections.md, writes ../arch.html (local page, git-ignored).

Run: uv run wiki/build_arch.py
Source of truth stays connections.md; fix a wrong arrow there, never in the page.
"""
import json
import re
from pathlib import Path

WIKI = Path(__file__).resolve().parent
OUT = WIKI.parent / "arch.html"


def table_rows(text: str, heading: str) -> list[list[str]]:
    part = text.split(f"## {heading}", 1)[1].split("\n## ", 1)[0]
    rows = [[c.strip() for c in line.strip().strip("|").split("|")] for line in part.splitlines() if line.startswith("|")]
    return rows[2:]  # header and separator


def node(cell: str) -> tuple[str, bool, str]:
    """name, is one of our repos, qualifier in brackets"""
    m = re.search(r"\[\[(?:repos|projects)/([^\]]+)\]\]", cell)
    note = " ".join(re.findall(r"\(([^)]*)\)", re.sub(r"\(\[\[[^)]*\)", "", cell)))
    if m:
        return m.group(1), True, note
    return re.sub(r"\s*\(.*", "", cell).replace("`", "").strip(), False, note


def plain(cell: str) -> str:
    cell = re.sub(r"\[\[(?:[^\]/]+/)?([^\]]+)\]\]", r"\1", cell)
    return cell.replace("`", "")


def short(how: str) -> str:
    text = re.split(r"[(:;,]| through | for ", plain(how), maxsplit=1)[0].strip()
    return text if len(text) <= 32 else text[:30].rsplit(" ", 1)[0] + "…"


def main() -> None:
    text = (WIKI / "connections.md").read_text()
    edges, nodes = [], {}
    for frm, to, how, watch in table_rows(text, "Repo to repo"):
        a, a_ours, a_note = node(frm)
        b, b_ours, _ = node(to)
        nodes.setdefault(a, a_ours)
        nodes.setdefault(b, b_ours)
        edges.append({"from": a, "to": b, "label": short(how), "how": plain(how), "watch": plain(watch), "note": a_note})

    projects = {}
    for proj, repos in table_rows(text, "Project to repos"):
        name = node(proj)[0]
        low = repos.lower()
        members = {n for n in nodes if n.lower() in low}
        projects[name] = sorted(members)

    order = [plain(re.sub(r"^\d+\.\s*", "", l)) for l in text.split("## Release order", 1)[1].splitlines() if re.match(r"\d+\.", l)]
    code = []  # dependencies read from the manifests on GitLab, if build_gitlab.py has run
    if (WIKI / "gitlab.json").is_file():
        gl = json.loads((WIKI / "gitlab.json").read_text())
        code = [{"from": e["from_label"], "to": e["to_label"], "label": e["how"], "note": "", "watch": "",
                 "how": f"Requires it through {e['how']} (default branch, read {gl['built']})"} for e in gl["edges"]]
    infra, hosts = [], []  # project to server, if build_infra.py has run
    if (WIKI / "infra.json").is_file():
        inf = json.loads((WIKI / "infra.json").read_text())
        hosts = inf["hosts"]
        infra = [{"from": e["from"], "to": e["to"], "label": e["label"], "note": "", "watch": "",
                  "how": f"Runs there: {e['label']} (drush site aliases, read {inf['built']})"} for e in inf["edges"]]
    data = {"nodes": nodes, "edges": edges, "projects": projects, "order": order, "code": code, "infra": infra, "hosts": hosts}
    OUT.write_text(PAGE.replace("__DATA__", json.dumps(data, ensure_ascii=False).replace("</", "<\\/")))
    print(f"{str(OUT).replace(str(Path.home()), '~')}: {len(nodes)} systems, {len(edges)} connections, {len(projects)} projects")


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Architecture map</title>
<style>
:root{--bg:#fbfaf7;--fg:#1d1d1b;--mut:#6b6a65;--line:#d9d6cc;--card:#fff;--acc:#0b6e69;--ext:#8a5a00}
@media (prefers-color-scheme:dark){:root{--bg:#161715;--fg:#ecebe6;--mut:#a09f98;--line:#3a3b37;--card:#1f201d;--acc:#5fc9c2;--ext:#e0a84a}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 -apple-system,system-ui,sans-serif}
main{max-width:1200px;margin:0 auto;padding:24px 16px 60px}
h1{font-size:22px;margin:0 0 4px}h2{font-size:16px;margin:28px 0 8px}p.sub{color:var(--mut);margin:0 0 16px}
.tabs{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:12px}
button{font:inherit;padding:6px 14px;border:1px solid var(--line);border-radius:999px;background:var(--card);color:var(--fg);cursor:pointer}
button[aria-pressed=true]{background:var(--acc);border-color:var(--acc);color:var(--bg)}
#graph{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px;overflow:auto;min-height:200px}
#graph svg{max-width:none;height:auto}
.legend{color:var(--mut);font-size:13px;margin:8px 0}.legend b{color:var(--ext)}
.cols{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px}.card h3{margin:0 0 6px;font-size:14px}
.card ul,.card ol{margin:0;padding-left:18px}.num{font-variant-numeric:tabular-nums;color:var(--mut)}
table{width:100%;border-collapse:collapse;font-size:14px}th,td{text-align:left;vertical-align:top;padding:8px 10px;border-bottom:1px solid var(--line)}
th{color:var(--mut);font-weight:600}td.a{white-space:nowrap;font-weight:600}.wrap{overflow-x:auto}
</style></head><body><main>
<h1>Architecture map</h1>
<p class="sub">Who talks to whom. An arrow A → B means: A calls or reads B, so a change in B can break A. Built from <code>wiki/connections.md</code>; "Code (GitLab)" shows what each project's manifest requires, "Infrastructure" which project runs on which server.</p>
<div class="tabs" id="tabs"></div>
<div id="graph"></div>
<p class="legend">Boxes: our repos. <b>Rounded, coloured border</b>: systems we do not own.</p>
<h2>What stands out</h2><div class="cols" id="facts"></div>
<h2>Connections in this view</h2><div class="wrap"><table><thead><tr><th>From</th><th>To</th><th>How</th><th>What to watch</th></tr></thead><tbody id="rows"></tbody></table></div>
<h2>Release order</h2><div class="card"><ol id="order"></ol></div>
</main>
<script src="https://cdnjs.cloudflare.com/ajax/libs/mermaid/10.9.1/mermaid.min.js"></script>
<script>
const D = __DATA__;
const dark = matchMedia('(prefers-color-scheme: dark)').matches;
mermaid.initialize({startOnLoad:false, theme: dark ? 'dark' : 'neutral', securityLevel:'strict', flowchart:{useMaxWidth:false, curve:'basis'}});
const esc = s => String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const ids = new Map();
const id = n => { if (!ids.has(n)) ids.set(n, 'n' + ids.size); return ids.get(n); };
const CODE = 'Code (GitLab)', INFRA = 'Infrastructure';
const HOSTS = new Set(D.hosts);
const lab = s => s.replace(/["\[\]{}|<>`]/g, ' ').replace(/\s+/g, ' ').trim();
let view = 'All';

function edgesFor(v){
  if (v === 'All') return D.edges;
  if (v === CODE) return D.code;
  if (v === INFRA) return D.infra;
  const m = new Set(D.projects[v] || []);
  return D.edges.filter(e => m.has(e.from) || m.has(e.to) || e.from === v);
}
async function draw(){
  const es = edgesFor(view), used = new Set(es.flatMap(e => [e.from, e.to]));
  let g = 'flowchart LR\n';
  for (const n of used) g += (D.nodes[n] || view === CODE || (view === INFRA && !HOSTS.has(n))) ? `  ${id(n)}["${lab(n)}"]\n` : `  ${id(n)}(["${lab(n)}"]):::ext\n`;
  for (const e of es) g += `  ${id(e.from)} -->|"${lab(e.label)}"| ${id(e.to)}\n`;
  g += `  classDef ext stroke:${dark ? '#e0a84a' : '#8a5a00'},stroke-width:2px\n`;
  const {svg} = await mermaid.render('g' + Date.now(), g);
  document.getElementById('graph').innerHTML = svg;
  document.getElementById('rows').innerHTML = es.map(e =>
    `<tr><td class="a">${esc(e.from)}${e.note ? `<div class="num">${esc(e.note)}</div>` : ''}</td><td class="a">${esc(e.to)}</td><td>${esc(e.how)}</td><td>${esc(e.watch)}</td></tr>`).join('');
  for (const b of document.querySelectorAll('#tabs button')) b.setAttribute('aria-pressed', b.textContent === view);
}
function facts(){
  const inn = {}, out = {};
  for (const e of D.edges){ (inn[e.to] ??= new Set()).add(e.from); (out[e.from] ??= new Set()).add(e.to); }
  const top = (o, n) => Object.entries(o).map(([k, v]) => [k, v.size]).sort((a, b) => b[1] - a[1]).slice(0, n);
  const shared = Object.keys(D.nodes).filter(n => Object.values(D.projects).filter(m => m.includes(n)).length > 1);
  const ext = Object.keys(D.nodes).filter(n => !D.nodes[n]);
  const card = (t, items) => `<div class="card"><h3>${t}</h3><ul>${items.map(i => `<li>${i}</li>`).join('')}</ul></div>`;
  document.getElementById('facts').innerHTML =
    card('Most others depend on it', top(inn, 4).map(([k, n]) => `${esc(k)} <span class="num">· ${n} users</span>`)) +
    card('Depends on the most', top(out, 4).map(([k, n]) => `${esc(k)} <span class="num">· ${n} systems</span>`)) +
    card('Shared by more than one customer', shared.map(esc)) +
    card('Not ours, but we need it', ext.map(esc));
  document.getElementById('order').innerHTML = D.order.map(o => `<li>${esc(o)}</li>`).join('');
}
document.getElementById('tabs').innerHTML = ['All', ...Object.keys(D.projects), ...(D.code.length ? [CODE] : []), ...(D.infra.length ? [INFRA] : [])].map(p => `<button>${esc(p)}</button>`).join('');
document.getElementById('tabs').addEventListener('click', e => { if (e.target.tagName === 'BUTTON'){ view = e.target.textContent; draw(); } });
facts(); draw();
</script></body></html>
"""

if __name__ == "__main__":
    main()
