from pathlib import Path
import re

from app.modules.documents.parsers.chunks import Section


HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.+?)\s*#*\s*$")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


def parse_markdown(path: Path) -> list[Section]:
    sections = []
    headings: dict[int, str] = {}
    lines = []
    fence = None
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        delimiter = FENCE.match(line)
        if delimiter:
            marker, suffix = delimiter.groups()
            if fence is None:
                fence = marker
            elif marker.startswith(fence) and not suffix.strip():
                fence = None
            lines.append(line)
            continue

        match = HEADING.match(line) if fence is None else None
        if match:
            if "".join(lines).strip():
                sections.append(
                    Section(text="\n".join(lines), heading_path=list(headings.values()))
                )
            lines.clear()
            level = len(match[1])
            headings = {
                depth: title for depth, title in headings.items() if depth < level
            }
            headings[level] = match[2]
        else:
            lines.append(line)
    if "".join(lines).strip():
        sections.append(
            Section(text="\n".join(lines), heading_path=list(headings.values()))
        )
    return sections
