#!/usr/bin/env python3
"""Проверка и сборка релиза TokenSaver (только stdlib).

  release.py check            проверить согласованность версий и манифестов
  release.py build <dir>      собрать tokensaver-<версия>.zip / .tar.gz и SHA256SUMS в <dir>
  release.py version          напечатать версию
"""

import hashlib
import json
import re
import sys
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INCLUDE = [".claude-plugin", ".codex-plugin", "hooks", "skills", "tokensaver", "integrations",
           "docs", "README.md", "pyproject.toml"]
SEMVER = re.compile(r"^\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?$")


def load(rel):
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def versions():
    init = re.search(r'__version__\s*=\s*"([^"]+)"', (ROOT / "tokensaver/__init__.py").read_text(encoding="utf-8"))
    pyproj = re.search(r'^version\s*=\s*"([^"]+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.M)
    return {
        ".claude-plugin/plugin.json": load(".claude-plugin/plugin.json").get("version"),
        ".codex-plugin/plugin.json": load(".codex-plugin/plugin.json").get("version"),
        "tokensaver/__init__.py": init and init.group(1),
        "pyproject.toml": pyproj and pyproj.group(1),
    }


def check():
    errors = []
    vs = versions()
    if len(set(vs.values())) != 1:
        errors.append(f"версии расходятся: {vs}")
    ver = next(iter(vs.values()))
    if not ver or not SEMVER.match(str(ver)):
        errors.append(f"версия не semver: {ver!r}")
    for rel in (".claude-plugin/plugin.json", ".codex-plugin/plugin.json"):
        if not load(rel).get("name"):
            errors.append(f"{rel}: нет name")
    mk = load(".claude-plugin/marketplace.json")
    if not mk.get("name") or not mk.get("owner") or not mk.get("plugins"):
        errors.append("marketplace.json: нужны name, owner, plugins")
    for pl in mk.get("plugins", []):
        src = pl.get("source")
        if isinstance(src, str) and (".." in src or not (ROOT / src).is_dir()):
            errors.append(f"marketplace.json: неверный source {src!r}")
    for rel in ("hooks/hooks.json", "integrations/codex/hooks.json", "integrations/codex/plugin-hooks.json"):
        if not isinstance(load(rel).get("hooks"), dict):
            errors.append(f"{rel}: нет объекта hooks")
    hook_ref = load(".codex-plugin/plugin.json").get("hooks")
    if isinstance(hook_ref, str) and not (ROOT / hook_ref).is_file():
        errors.append(f".codex-plugin/plugin.json: нет файла {hook_ref}")
    if not (ROOT / "hooks/tokensaver.py").is_file():
        errors.append("нет hooks/tokensaver.py")
    for skill in ("stats", "status"):
        if not (ROOT / "skills" / skill / "SKILL.md").is_file():
            errors.append(f"нет skills/{skill}/SKILL.md (команда /tokensaver:{skill})")
    if (ROOT / "bin").exists():
        errors.append("в корне не должно быть bin/ (claude.ai не принимает плагины с bin/)")
    for e in errors:
        print("ERROR:", e, file=sys.stderr)
    if not errors:
        print(f"OK: версия {ver}")
    return 1 if errors else 0


def files():
    for item in INCLUDE:
        p = ROOT / item
        if p.is_file():
            yield p
        elif p.is_dir():
            for f in sorted(p.rglob("*")):
                if f.is_file() and "__pycache__" not in f.parts and f.suffix != ".pyc":
                    yield f


def build(out):
    if check():
        return 1
    ver = next(iter(versions().values()))
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    base = f"tokensaver-{ver}"
    zpath, tpath = out / f"{base}.zip", out / f"{base}.tar.gz"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z, tarfile.open(tpath, "w:gz") as t:
        for f in files():
            rel = f.relative_to(ROOT).as_posix()
            arc = f"{base}/{rel}"  # tar.gz: с папкой-обёрткой
            mode = 0o755 if f.relative_to(ROOT).as_posix() == "hooks/tokensaver.py" else 0o644
            info = zipfile.ZipInfo(rel,  # zip: плоский, манифест в корне (требование claude.ai)
                                    date_time=(2020, 1, 1, 0, 0, 0))
            info.external_attr = (mode | 0o100000) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, f.read_bytes())
            ti = t.gettarinfo(str(f), arc)
            ti.mode, ti.uid, ti.gid, ti.uname, ti.gname, ti.mtime = mode, 0, 0, "", "", 0
            with open(f, "rb") as fh:
                t.addfile(ti, fh)
    with zipfile.ZipFile(zpath) as z:
        names = z.namelist()
        top = {n.split("/", 1)[0] for n in names}
        if "bin" in top:
            print(f"ERROR: в архиве есть bin/: {sorted(top)}", file=sys.stderr)
            return 1
        if ".claude-plugin/plugin.json" not in names:
            print("ERROR: нет .claude-plugin/plugin.json", file=sys.stderr)
            return 1
    sums = "".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in (zpath, tpath))
    (out / "SHA256SUMS").write_text(sums, encoding="utf-8")
    print(sums, end="")
    return 0


def main(argv):
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "check":
        return check()
    if cmd == "build" and len(argv) > 2:
        return build(argv[2])
    if cmd == "version":
        print(next(iter(versions().values())))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
