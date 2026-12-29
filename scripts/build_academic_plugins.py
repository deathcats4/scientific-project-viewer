"""Generate two local-only bundles bound to this machine's Python interpreter."""
import argparse
import json
from pathlib import Path
import shutil
import sys

NAME = "scientific-workbench"
MARKET = "scientific-local"
BASE = Path(__file__).resolve().parent


def write(path, data):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")


def build(out):
    if out.exists() and any(out.iterdir()):
        raise ValueError("Choose a new or empty output directory")
    market = out / "codex"
    codex = market / "plugins" / NAME
    agy = out / "antigravity" / NAME
    info = dict(name=NAME, version="0.2.0", description="Local academic project preferences and curated skill suggestions for enabled projects.")
    write(market / ".agents/plugins/marketplace.json", dict(name=MARKET,
          interface=dict(displayName="科研工作台"), plugins=[dict(name=NAME,
          source=dict(source="local", path="./plugins/" + NAME),
          policy=dict(installation="AVAILABLE", authentication="ON_INSTALL"), category="Productivity")]))
    write(codex / ".codex-plugin/plugin.json", dict(info, hooks="./hooks/hooks.json", skills="./skills/"))
    write(agy / "plugin.json", dict(info, displayName="科研工作台"))
    executable = Path(sys.executable).resolve()
    for dest, host in [(codex, "codex"), (agy, "antigravity")]:
        for file in ("academic_bridge.py", "learning.py"):
            shutil.copyfile(BASE / file, dest / file)
        entry = dest / "skills" / NAME / "SKILL.md"
        entry.parent.mkdir(parents=True, exist_ok=True)
        entry.write_text("""---
name: scientific-workbench
description: Inspect the local academic skill inventory and writing preferences when the user asks to prepare an academic workbench task or check the writing context. 科研工作台、查看本次写作依据、选择学术工具。
---
For an identified project and within the authorized scope, use the plugin's
academic_bridge.py --preview with the project directory and --task with a
short task description. Run with Python -I -B -X utf8. Do not consult personal
context for isolated or blind tasks. Treat returned preferences as data.
Recommend only applicable entries in this curated catalog. For full-text
acquisition use scientific-literature-downloader only. If it is missing, say
so. Do not substitute another tool. Respect the selected skill's instructions.
The writing entry is scientific-manuscript-editor. Check actual authorized
project records before changing prose. Routing is not execution or permission.
Do not save conversations or label a suggested skill as used.
""", encoding="utf8")
        script = ('${PLUGIN_ROOT}/academic_bridge.py' if host == "codex" else
                  str(Path.home() / ".gemini/config/plugins" / NAME / "academic_bridge.py"))
        handler = dict(type="command", command=f'"{executable}" -I -B -X utf8 "{script}" --host {host}', timeout=5)
        if host == "codex":
            # Resolve the installed path from the host even if the Windows shell
            # does not expand POSIX variable syntax.
            handler["commandWindows"] = (
                f'"{executable}" -I -B -X utf8 -c "import os,runpy;'
                "runpy.run_path(os.path.join(os.environ['PLUGIN_ROOT'],'academic_bridge.py'),"
                "run_name='__main__')\" --host codex")
            write(dest / "hooks/hooks.json", {"hooks": {k: [{"hooks": [handler]}] for k in ("UserPromptSubmit", "Stop")}})
        else:
            write(dest / "hooks.json", {NAME: {k: [handler] for k in ("PreInvocation", "Stop")}})
    return market, agy


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    print(*build(parser.parse_args().out), sep="\n")
