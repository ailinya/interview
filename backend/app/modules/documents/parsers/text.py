from pathlib import Path

from app.modules.documents.parsers.chunks import Section


def read_source_text(path: Path) -> str:
    with path.open(encoding="utf-8-sig", newline="") as source:
        return source.read()


def parse_text(path: Path) -> list[Section]:
    text = read_source_text(path)
    if "\0" in text:
        raise ValueError("Plain text contains a null character")
    if not text.strip():
        return []
    return [Section(text=text, source_metadata={"startOffset": 0, "startLine": 1})]
