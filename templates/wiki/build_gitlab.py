# /// script
# requires-python = ">=3.11"
# ///
"""GitLab inventory: every project you are a member of, its stack, and which of your own
packages it requires. Writes wiki/gitlab.md (generated, never edit by hand) and wiki/gitlab.json
(read by build_arch.py for the "Code" view).

Run: uv run wiki/build_gitlab.py [--refresh]
Needs the `glab` CLI, logged in (a read_api token is enough). Read only: lists projects, reads the
root file list and the manifest files (composer.json, package.json, pyproject.toml, requirements.txt)
of each default branch. Answers are cached in ../cache/gitlab/ per project and last activity, so a
second run only asks for projects that changed.
"""
import json
import re
import subprocess
import sys
import tomllib
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path
from urllib.parse import quote

WIKI = Path(__file__).resolve().parent
HOME = WIKI.parent
CACHE = HOME / "cache" / "gitlab"
MANIFESTS = ("composer.json", "package.json", "pyproject.toml", "requirements.txt")
STALE_MONTHS = 24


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


def all_projects() -> list[dict]:
    out, page = [], 1
    while True:
        batch = glab(f"projects?membership=true&per_page=100&order_by=id&sort=asc&page={page}")
        if batch is None:
            sys.exit("glab api failed: is glab installed and logged in? (glab auth status)")
        out += batch
        if len(batch) < 100:
            return out
        page += 1


def project_files(p: dict, refresh: bool) -> dict:
    """{"root": [names], "<manifest>": text} for the default branch, from cache when the project did not change."""
    stamp = re.sub(r"\W", "", p["last_activity_at"])
    f = CACHE / f"{p['id']}-{stamp}.json"
    if f.is_file() and not refresh:
        return json.loads(f.read_text())
    data = {"root": []}
    ref = p.get("default_branch")
    if ref and not p.get("empty_repo"):
        tree = glab(f"projects/{p['id']}/repository/tree?per_page=100&ref={quote(ref, safe='')}") or []
        data["root"] = [t["name"] for t in tree if isinstance(t, dict)]
        for name in MANIFESTS:
            if name in data["root"]:
                text = glab(f"projects/{p['id']}/repository/files/{quote(name, safe='')}/raw?ref={quote(ref, safe='')}", raw=True)
                if text:
                    data[name] = text
    CACHE.mkdir(parents=True, exist_ok=True)
    for old in CACHE.glob(f"{p['id']}-*.json"):
        old.unlink()
    f.write_text(json.dumps(data))
    return data


def norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name.strip().lower())


def major(constraint: str) -> str:
    nums = re.findall(r"\d+", constraint or "")
    return nums[0] if nums else ""


def read_manifests(files: dict) -> dict:
    """names this project publishes, packages it requires, and a short stack label"""
    names, requires, stack = set(), {}, []
    if text := files.get("composer.json"):
        try:
            c = json.loads(text)
        except ValueError:
            c = {}
        if c.get("name"):
            names.add(("composer", c["name"].lower()))
        req = {**c.get("require", {}), **c.get("require-dev", {})} if isinstance(c.get("require", {}), dict) else {}
        for k in req:
            requires[("composer", k.lower())] = "composer"
        core = next((req[k] for k in ("drupal/core-recommended", "drupal/core") if k in req), None)
        kind = c.get("type", "")
        if kind.startswith("drupal-"):
            stack.append(f"Drupal {kind[7:]}")
        elif core:
            stack.append(f"Drupal {major(core)} site".replace("  ", " "))
        elif any(k.startswith("symfony/framework-bundle") for k in req):
            stack.append(f"Symfony {major(req.get('symfony/framework-bundle', ''))}".strip())
        elif "laravel/framework" in req:
            stack.append("Laravel")
        else:
            stack.append("PHP")
    if text := files.get("package.json"):
        try:
            c = json.loads(text)
        except ValueError:
            c = {}
        if c.get("name"):
            names.add(("npm", c["name"].lower()))
        deps = {**(c.get("dependencies") or {}), **(c.get("devDependencies") or {})}
        for k in deps:
            requires[("npm", k.lower())] = "npm"
        fw = next((label for key, label in (("expo", "Expo app"), ("react-native", "React Native"), ("next", "Next.js"),
                                            ("nuxt", "Nuxt"), ("astro", "Astro"), ("@angular/core", "Angular"),
                                            ("svelte", "Svelte"), ("vue", "Vue"), ("lit", "Lit"), ("@stencil/core", "Stencil"),
                                            ("react", "React")) if key in deps), None)
        if fw or not stack:
            stack.append(fw or "Node")
    py_deps = []
    if text := files.get("pyproject.toml"):
        try:
            c = tomllib.loads(text)
        except tomllib.TOMLDecodeError:
            c = {}
        proj = c.get("project", {})
        if proj.get("name"):
            names.add(("pip", norm(proj["name"])))
        py_deps += proj.get("dependencies", [])
    if text := files.get("requirements.txt"):
        py_deps += [l for l in text.splitlines() if l.strip() and not l.lstrip().startswith(("#", "-"))]
    if py_deps or "pyproject.toml" in files:
        dep_names = {norm(re.split(r"[\s<>=!~\[;@]", d.strip(), maxsplit=1)[0]) for d in py_deps}
        for d in dep_names:
            requires[("pip", d)] = "pip"
        fw = next((label for key, label in (("fastapi", "FastAPI"), ("django", "Django"), ("flask", "Flask")) if key in dep_names), None)
        stack.append(f"Python {fw}" if fw else "Python")
    return {"names": names, "requires": requires, "stack": " + ".join(dict.fromkeys(stack))}


def local_clones() -> dict:
    """{"group/project": ["~/path", ...]} from the clones in tickets/repos.md and their sibling folders"""
    dirs = set()
    try:
        text = (HOME / "tickets" / "repos.md").read_text()
    except OSError:
        text = ""
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) > 1 and cells[1][:1] in "~/":
            p = Path(cells[1]).expanduser()
            dirs.add(p)
            if p.parent.is_dir():
                dirs.update(d for d in p.parent.iterdir() if (d / ".git").exists())
    found = {}
    for d in sorted(dirs):
        if not (d / ".git").exists():
            continue
        r = subprocess.run(["git", "-C", str(d), "remote", "get-url", "origin"], capture_output=True, text=True, check=False)
        m = re.search(r"[:/]([^:/][^:]*?/[^/]+?)(?:\.git)?\s*$", r.stdout.strip().split("//")[-1]) if r.returncode == 0 else None
        if m:
            path = m[1].split("/", 1)[1] if "//" in r.stdout and "@" not in r.stdout else m[1]
            found.setdefault(path.lower(), []).append(str(d).replace(str(Path.home()), "~"))
    return found


def main() -> None:
    refresh = "--refresh" in sys.argv
    projects = [p for p in all_projects() if not p.get("archived")]
    with ThreadPoolExecutor(max_workers=4) as pool:
        files = list(pool.map(lambda p: project_files(p, refresh), projects))
    info = [read_manifests(f) for f in files]

    owner = {}  # (kind, package name) -> project path
    for p, i in zip(projects, info):
        for key in i["names"]:
            owner.setdefault(key, p["path_with_namespace"])
    # composer packages are often required as vendor/<project path> without the project declaring that name
    by_path = {}
    for p in projects:
        by_path.setdefault(p["path"].lower(), p["path_with_namespace"])
    vendors = {name.split("/")[0] for kind, name in owner if kind == "composer" and "/" in name}

    clones = local_clones()
    today = date.today()
    rows, edges = [], []
    for p, f, i in zip(projects, files, info):
        me = p["path_with_namespace"]
        deps = {}
        for (kind, name), how in i["requires"].items():
            target = owner.get((kind, name))
            if not target and kind == "composer" and "/" in name and name.split("/")[0] in vendors:
                target = by_path.get(name.split("/")[1])
            if target and target != me:
                deps[target] = how
        for target, how in sorted(deps.items()):
            edges.append({"from": me, "to": target, "how": how})
        last = datetime.fromisoformat(p["last_activity_at"].replace("Z", "+00:00")).date()
        rows.append({"id": p["id"], "path": me, "group": me.rsplit("/", 1)[0], "name": p["path"], "url": p["web_url"],
                     "last": last.isoformat(), "stale": (today - last).days > STALE_MONTHS * 30.5,
                     "stack": i["stack"], "ci": ".gitlab-ci.yml" in f["root"], "branch": p.get("default_branch") or "",
                     "clones": clones.get(me.lower(), []), "requires": sorted(deps)})

    base_count = {}
    for r in rows:
        base_count[r["name"]] = base_count.get(r["name"], 0) + 1

    def label(path):  # short name, with its group when two projects share the name
        name = path.rsplit("/", 1)[1]
        return name if base_count.get(name, 0) < 2 else "/".join(path.split("/")[-2:])

    used_by = {}
    for e in edges:
        used_by.setdefault(e["to"], []).append(e["from"])
    (WIKI / "gitlab.json").write_text(json.dumps(
        {"built": today.isoformat(), "projects": rows,
         "edges": [{**e, "from_label": label(e["from"]), "to_label": label(e["to"])} for e in edges]}, ensure_ascii=False))

    live = [r for r in rows if not r["stale"]]
    out = [
        "# GitLab inventory", "",
        f"Generated {today.isoformat()} by `uv run wiki/build_gitlab.py`; never edit by hand. "
        f"{len(rows)} projects you are a member of (archived ones left out), {len(live)} with activity in the last "
        f"{STALE_MONTHS} months, {sum(bool(r['clones']) for r in rows)} cloned on this machine, "
        f"{len(edges)} dependencies between them (read from composer.json, package.json, pyproject.toml, requirements.txt "
        "on each default branch).", "",
        "## Own packages and who requires them", "",
        "A change in the left column reaches every project on the right at its next update.", "",
        "| Package (project) | Used by | Projects |", "|---|---|---|",
    ]
    for target, users in sorted(used_by.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        out.append(f"| {target} | {len(users)} | {', '.join(sorted(label(u) for u in users))} |")
    out += ["", "## Projects", ""]
    for group in sorted({r["group"] for r in live}):
        out += [f"### {group}", "", "| Project | Stack | Last activity | CI | Local clone | Requires |", "|---|---|---|---|---|---|"]
        for r in sorted((r for r in live if r["group"] == group), key=lambda r: r["last"], reverse=True):
            out.append(f"| [{r['name']}]({r['url']}) | {r['stack'] or '—'} | {r['last']} | {'yes' if r['ci'] else '—'} | "
                       f"{', '.join(f'`{c}`' for c in r['clones']) or '—'} | "
                       f"{', '.join(label(t) for t in r['requires']) or '—'} |")
        out.append("")
    stale = sorted((r for r in rows if r["stale"]), key=lambda r: r["last"], reverse=True)
    if stale:
        out += [f"## No activity for {STALE_MONTHS} months", "",
                ", ".join(f"{r['path']} ({r['last'][:7]})" for r in stale), ""]
    out += ["Sources: GitLab API through `glab` (project list, root file list, manifest files); `tickets/repos.md` and the "
            "clones' `origin` remotes for the local column."]
    (WIKI / "gitlab.md").write_text("\n".join(out) + "\n")
    print(f"gitlab.md: {len(rows)} projects, {len(live)} active, {len(edges)} dependencies, "
          f"{sum(bool(r['clones']) for r in rows)} cloned here")


if __name__ == "__main__":
    main()
