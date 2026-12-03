from pathlib import Path
import re

from app.modules.documents.parsers.chunks import LINE_BREAK, Section, utf16_length
from app.modules.documents.parsers.text import read_source_text


HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.+?)\s*#*\s*$")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


def parse_markdown(path: Path) -> list[Section]:
    sections = []
    headings: dict[int, str] = {}
    lines = []
    fence = None
    start_offset = 0
    start_line = 1
    offset = 0
    line_number = 1

    def finish_section():
        text = "".join(lines)
        if text.strip():
            # Older Markdown uploads may contain nulls past the upload signature.
            metadata = {"startOffset": start_offset, "startLine": start_line}
            if "\0" in text:
                metadata = {}
            sections.append(
                Section(text=text, heading_path=list(headings.values()), source_metadata=metadata)
            )

    for raw_line in read_source_text(path).splitlines(keepends=True):
        line = raw_line.rstrip("\r\n")
        if not lines:
            start_offset = offset
            start_line = line_number
        offset += utf16_length(raw_line)
        line_number += len(LINE_BREAK.findall(raw_line))
        delimiter = FENCE.match(line)
        if delimiter:
            marker, suffix = delimiter.groups()
            if fence is None:
                fence = marker
            elif marker.startswith(fence) and not suffix.strip():
                fence = None
            lines.append(raw_line)
            continue

        match = HEADING.match(line) if fence is None else None
        if match:
            finish_section()
            lines.clear()
            level = len(match[1])
            headings = {
                depth: title for depth, title in headings.items() if depth < level
            }
            headings[level] = match[2]
        else:
            lines.append(raw_line)
    finish_section()
    return sections
