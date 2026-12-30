"""Install only this skill into a local skills directory, without overwriting anything."""
import argparse
import os
from pathlib import Path
import shutil
import sys

NAME = "galgame-sprite-extractor"
FILES = ["SKILL.md", "agents/openai.yaml", "references/cli.md", "references/english.md",
         "scripts/aliases.json", "scripts/sources.py", "scripts/yolksprite.py",
         "scripts/compose.py", "scripts/native.py", "scripts/sprite.tjs"]


def install(parent):
    source = Path(__file__).resolve().parent / "skills" / NAME
    for rel in FILES:
        if not (source / rel).is_file() or (source / rel).is_symlink():
            raise ValueError(f"Missing or linked file {rel}")
    target = parent.expanduser().resolve() / NAME
    if target.exists() or target.is_symlink():
        raise ValueError(f"Existing skill left untouched. Choose another --skills-dir or inspect {target}")
    target.mkdir(parents=True, exist_ok=False)
    for rel in FILES:
        dst = target / rel
        dst.parent.mkdir(exist_ok=True)
        with (source / rel).open("rb") as orig, dst.open("xb") as copy:
            shutil.copyfileobj(orig, copy)
        if (source / rel).read_bytes() != dst.read_bytes():
            raise OSError(f"Copy verification failed for {dst}")
    return target


def main():
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--skills-dir", type=Path, default=home / "skills",
                   help="Parent directory where the agent discovers skills")
    args = p.parse_args()
    try:
        target = install(args.skills_dir)
    except (ValueError, OSError) as error:
        sys.exit(str(error))
    print(f"Installed {target}\nOpen a new agent session and invoke $galgame-sprite-extractor.")


if __name__ == "__main__":
    main()
