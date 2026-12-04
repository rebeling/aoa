# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml"]
# ///
"""Infrastructure map: which project runs where. Writes wiki/infrastructure.md (generated, never edit
by hand) and wiki/infra.json (read by build_arch.py for the "Infrastructure" view).

Run: uv run wiki/build_gitlab.py && uv run wiki/build_infra.py [--refresh]
Read only, through `glab`. Per active project it reads from the default branch:
  - drush/sites/*.site.yml   site, environment, host, folder, URL
  - config/sites/, config/sync/ sub-folders   the sites one code base serves
  - GitLab environments      name and URL
and from this machine ~/.ssh/config (alias to address) and the wiki pages that mention a server.
Repo aliases can be out of date: when a wiki project page says otherwise, the wiki page is right.
"""
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from urllib.parse import quote

import yaml

WIKI = Path(__file__).resolve().parent
CACHE = WIKI.parent / "cache" / "gitlab"
SITE_DIRS = ("config/sites", "config/sync")
NOT_SITES = {"default", "self", "language", "all", "common", "shared"}


def glab(path: str, raw: bool = False):
    r = subprocess.run(["glab", "api", path], capture_output=True, text=True, check=False)
    if r.returncode != 0:
        return None
    if raw:
        return r.stdout
    try:
        return json.loads(r.stdout)
    except ValueError:
        return None


def tree(pid: int, path: str, ref: str) -> list[dict]:
    got = glab(f"projects/{pid}/repository/tree?path={quote(path, safe='')}&per_page=100&ref={quote(ref, safe='')}")
    return [t for t in got if isinstance(t, dict)] if isinstance(got, list) else []


def read_project(p: dict, refresh: bool) -> dict:
    f = CACHE / f"infra-{p['id']}-{re.sub(r'[^0-9]', '', p['last'])}-{p['branch'] and len(p['branch'])}.json"
    if f.is_file() and not refresh:
        return json.loads(f.read_text())
    data = {"aliases": {}, "site_dirs": [], "envs": []}
    ref = p["branch"]
    if ref:
        for t in tree(p["id"], "drush/sites", ref):
            if t["name"].endswith(".site.yml"):
                text = glab(f"projects/{p['id']}/repository/files/{quote(t['path'], safe='')}/raw?ref={quote(ref, safe='')}", raw=True)
                if text:
                    data["aliases"][t["name"][:-9]] = text
        for d in SITE_DIRS:
            data["site_dirs"] += [t["name"] for t in tree(p["id"], d, ref) if t["type"] == "tree"]
    envs = glab(f"projects/{p['id']}/environments?per_page=100&states=available")
    if isinstance(envs, list):
        data["envs"] = [{"name": e.get("name", ""), "url": e.get("external_url") or ""} for e in envs if isinstance(e, dict)]
    CACHE.mkdir(parents=True, exist_ok=True)
    for old in CACHE.glob(f"infra-{p['id']}-*.json"):
        old.unlink()
    f.write_text(json.dumps(data))
    return data


def ssh_hosts() -> dict:
    """{address or alias: sorted aliases} from ~/.ssh/config"""
    by_addr, alias = {}, []
    try:
        lines = (Path.home() / ".ssh" / "config").read_text().splitlines()
    except OSError:
        return {}
    for line in lines:
        parts = line.split()
        if len(parts) < 2:
            continue
        if parts[0].lower() == "host":
            alias = [a for a in parts[1:] if "*" not in a and "?" not in a]
        elif parts[0].lower() == "hostname":
            for a in alias:
                by_addr.setdefault(parts[1].lower(), set()).add(a)
    return {k: sorted(v) for k, v in by_addr.items()}


def main() -> None:
    refresh = "--refresh" in sys.argv
    try:
        gl = json.loads((WIKI / "gitlab.json").read_text())
    except OSError:
        sys.exit("wiki/gitlab.json is missing: run wiki/build_gitlab.py first")
    projects = [p for p in gl["projects"] if not p["stale"] and "id" in p]
    with ThreadPoolExecutor(max_workers=4) as pool:
        infos = list(pool.map(lambda p: read_project(p, refresh), projects))

    ssh = ssh_hosts()
    alias_addr = {a.lower(): addr for addr, names in ssh.items() for a in names}

    def server(host: str) -> str:
        """one key per machine: its address when ~/.ssh/config knows the name"""
        h = str(host).strip().lower()
        return alias_addr.get(h, h)

    base = {}
    for p in projects:
        base[p["name"]] = base.get(p["name"], 0) + 1

    def label(p):
        return p["name"] if base[p["name"]] < 2 else "/".join(p["path"].split("/")[-2:])

    runs, sites_of = [], {}  # runs: one row per project, site, environment
    for p, info in zip(projects, infos):
        sites = {d.replace("_", "-") for d in info["site_dirs"]}
        for site, text in info["aliases"].items():
            try:
                doc = yaml.safe_load(text) or {}
            except yaml.YAMLError:
                continue
            site = site.replace("_", "-")
            sites.add(site)
            for env, a in doc.items() if isinstance(doc, dict) else []:
                if not isinstance(a, dict) or not (a.get("host") or a.get("uri")):
                    continue
                runs.append({"project": label(p), "site": site, "env": str(env), "url": str(a.get("uri") or ""),
                             "server": server(a["host"]) if a.get("host") else "", "host": str(a.get("host") or ""),
                             "folder": str(a.get("root") or "")})
        sites_of[p["path"]] = sorted(s for s in sites if s not in NOT_SITES)

    pages = {f: f.read_text(errors="replace").lower() for d in ("projects", "repos", "howto")
             for f in sorted((WIKI / d).glob("*.md"))}

    def wiki_pages(*needles):
        needles = [n.lower() for n in needles if n]
        return sorted({f"{f.parent.name}/{f.stem}" for f, text in pages.items()
                       if any(re.search(rf"(?<![\w.-]){re.escape(n)}(?![\w-])", text) for n in needles)})

    servers = {}
    for r in runs:
        if r["server"]:
            servers.setdefault(r["server"], []).append(r)
    for addr, names in ssh.items():  # machines the wiki talks about but no alias file names
        if addr not in servers and wiki_pages(addr, *names):
            servers[addr] = []

    today = date.today().isoformat()
    out = ["# Infrastructure", "",
           f"Generated {today} by `uv run wiki/build_infra.py`; never edit by hand. Where each project runs, read from the "
           "drush site aliases and site folders on each default branch, the GitLab environments, `~/.ssh/config` and the wiki "
           "pages that name a server. Repo aliases can be out of date: when a project page says otherwise, the project page is right.", "",
           "## Servers", "", "| Server | Names | Runs (project: site env) | Wiki pages |", "|---|---|---|---|"]
    for addr in sorted(servers, key=lambda a: (-len(servers[a]), a)):
        names = ssh.get(addr, [])
        what = sorted({f"{r['project']}: {r['site']} {r['env']}" for r in servers[addr]})
        out.append(f"| `{addr}` | {', '.join(names) or '—'} | {'; '.join(what) or '—'} | "
                   f"{', '.join(f'[[{w}]]' for w in wiki_pages(addr, *names)) or '—'} |")
    out += ["", "## Projects and the sites they serve", "",
            "One code base often serves several sites; a change there reaches all of them.", "",
            "| Project | Sites | GitLab environments |", "|---|---|---|"]
    env_rows = []
    for p, info in sorted(zip(projects, infos), key=lambda t: -len(sites_of[t[0]["path"]])):
        envs = [e for e in info["envs"] if e["name"]]
        if not sites_of[p["path"]] and not envs:
            continue
        shown = ", ".join(sites_of[p["path"]][:30]) + (" …" if len(sites_of[p["path"]]) > 30 else "")
        out.append(f"| {label(p)} | {len(sites_of[p['path']]) or '—'}{': ' + shown if shown else ''} | "
                   f"{', '.join(e['name'] + (' → ' + e['url'] if e['url'] else '') for e in envs[:12]) or '—'} |")
        env_rows += [{"project": label(p), "env": e["name"], "url": e["url"]} for e in envs]
    out += ["", "## Site by site", "", "| Project | Site | Env | URL | Server | Folder |", "|---|---|---|---|---|---|"]
    for r in sorted(runs, key=lambda r: (r["project"], r["site"], r["env"])):
        out.append(f"| {r['project']} | {r['site']} | {r['env']} | {r['url'] or '—'} | "
                   f"{('`' + r['server'] + '`') if r['server'] else '—'} | {('`' + r['folder'] + '`') if r['folder'] else '—'} |")

    # how far a change in an own package reaches: the projects that require it and the sites those serve
    users = {}
    for e in gl["edges"]:
        users.setdefault(e["to"], set()).add(e["from"])
    out += ["", "## How far a change in an own package reaches", "",
            "| Package | Projects | Sites | Which sites |", "|---|---|---|---|"]
    reach = []
    for pkg, froms in users.items():
        sites = sorted({f"{f.rsplit('/', 1)[1]}:{s}" for f in froms for s in (sites_of.get(f) or ["(one site)"])})
        reach.append((pkg, sorted(froms), sites))
    for pkg, froms, sites in sorted(reach, key=lambda t: (-len(t[2]), t[0])):
        out.append(f"| {pkg} | {len(froms)} | {len(sites)} | {', '.join(sites[:25])}{' …' if len(sites) > 25 else ''} |")
    out += ["", "Sources: GitLab API through `glab` (drush/sites, config/sites, config/sync, environments), `~/.ssh/config`, "
                "`wiki/gitlab.json`, wiki pages under projects/, repos/, howto/."]
    (WIKI / "infrastructure.md").write_text("\n".join(out) + "\n")

    edges = sorted({(r["project"], r["server"], r["env"]) for r in runs if r["server"]})
    merged = {}
    for a, b, env in edges:
        merged.setdefault((a, b), []).append(env)
    (WIKI / "infra.json").write_text(json.dumps({
        "built": today,
        "edges": [{"from": a, "to": (ssh.get(b) or [b])[0], "label": ", ".join(sorted(set(v)))[:40]} for (a, b), v in merged.items()],
        "hosts": sorted({(ssh.get(b) or [b])[0] for _, b, _ in edges}), "environments": env_rows}, ensure_ascii=False))
    print(f"infrastructure.md: {len(servers)} servers, {len(runs)} site environments in {len({r['project'] for r in runs})} projects, "
          f"{sum(1 for v in sites_of.values() if v)} projects with site folders, {len(env_rows)} GitLab environments")


if __name__ == "__main__":
    main()
