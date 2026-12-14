"""Offline checks for Spyboxd's skill routing, metadata and local references."""
from pathlib import Path
import re
import sys

import yaml


def check(root: Path) -> int:
    guide = root / "AGENTS.md"
    routes = guide.read_text(encoding="utf-8")
    agents = root / ".agents"
    skills = sorted(p for p in (agents / "skills").iterdir() if p.is_dir())
    if not skills:
        raise ValueError("No project skills found.")
    documents = [guide, agents / "README.md"]
    for folder in skills:
        name = folder.name
        entry = folder / "SKILL.md"
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name) or len(name) > 64:
            raise ValueError(f"{name}: invalid skill directory name")
        if f"]({entry.relative_to(root).as_posix()})" not in routes:
            raise ValueError(f"{name}: not linked in AGENTS.md")
        front = re.match(r"^---\n(.+?)\n---\n", entry.read_text(encoding="utf-8"), re.S)
        meta = yaml.safe_load(front[1]) if front else None
        if not isinstance(meta, dict) or meta.get("name") != name:
            raise ValueError(f"{name}: missing or mismatched frontmatter")
        description = meta.get("description")
        if not isinstance(description, str) or not description.strip() or len(description) > 1024:
            raise ValueError(f"{name}: invalid description")
        ui = yaml.safe_load((folder / "agents/openai.yaml").read_text(encoding="utf-8"))
        interface = ui.get("interface") if isinstance(ui, dict) else None
        fields = ("display_name", "short_description", "default_prompt")
        if not isinstance(interface, dict) or not all(
            isinstance(interface.get(k), str) and interface[k].strip() for k in fields
        ):
            raise ValueError(f"{name}: incomplete UI metadata")
        if not 25 <= len(interface["short_description"]) <= 64:
            raise ValueError(f"{name}: short description must be 25–64 characters")
        if not re.search(rf"\${re.escape(name)}(?![\w-])", interface["default_prompt"]):
            raise ValueError(f"{name}: default prompt must invoke this skill")
        documents.extend(folder.rglob("*.md"))

    for doc in documents:
        for link in re.findall(r"\]\(([^)]+)\)", doc.read_text(encoding="utf-8")):
            target = link.partition("#")[0]
            if not target or target.startswith(("https://", "http://localhost:")):
                continue
            path = (doc.parent / target).resolve()
            if not path.is_relative_to(root) or not path.is_file():
                raise ValueError(f"{doc.relative_to(root)}: broken or external local link: {target}")
    return len(skills)


if __name__ == "__main__":
    try:
        print(f"Verified {check(Path(__file__).resolve().parents[1])} Spyboxd skills.")
    except (OSError, ValueError, yaml.YAMLError) as exc:
        sys.exit(str(exc))
