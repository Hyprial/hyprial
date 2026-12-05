"""Check the source and portability of the project-installable mobe skill."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SKILL = ROOT / "skills/mobe"


def test_readme_selects_the_public_skill_from_the_public_repository():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "](skills/mobe/SKILL.md)" in readme
    source = re.search(r"^git clone https://github\.com/([^/]+/mobe)\.git$", readme, re.M)
    assert source
    assert f"npx skills add {source[1]} --skill mobe" in readme


def test_public_skill_has_a_distinct_name_and_a_portable_reference_tree():
    entry = SKILL / "SKILL.md"
    frontmatter = entry.read_text(encoding="utf-8").split("---\n", 2)
    assert len(frontmatter) == 3 and not frontmatter[0]
    assert "name: mobe" in frontmatter[1].splitlines()
    assert re.search(r"^description: \S", frontmatter[1], re.MULTILINE)
    other_entries = [
        path
        for root in (ROOT / ".agents/skills", ROOT / "src/mobe/skills")
        for path in root.glob("*/SKILL.md")
    ]
    assert other_entries
    assert all(
        not re.search(r"^name: mobe$", path.read_text(encoding="utf-8"), re.MULTILINE)
        for path in other_entries
    )

    pending = [entry]
    visited = set()
    while pending:
        path = pending.pop()
        if path in visited:
            continue
        visited.add(path)
        text = path.read_text(encoding="utf-8")
        for destination in re.findall(r"\]\(([^)\s]+)\)", text):
            if destination.startswith(("https://", "#")):
                continue
            target = (path.parent / destination.split("#", 1)[0]).resolve()
            assert target.is_relative_to(SKILL), (path, destination)
            assert target.is_file(), (path, destination)
            if target.suffix == ".md":
                pending.append(target)
    references = set((SKILL / "references").glob("*.md"))
    assert references
    assert visited == {entry, *references}
