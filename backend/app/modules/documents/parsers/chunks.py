import re

from pydantic import BaseModel, Field


LINE_BREAK = re.compile(r"\r\n?|\n")
CHUNK_BOUNDARY = re.compile(r"(?:\r\n?|\n){2}|[。！？.!?](?:\s|$)|\r\n?|\n")


class Section(BaseModel):
    text: str
    page_number: int | None = None
    heading_path: list[str] = Field(default_factory=list)
    start_ms: int | None = None
    end_ms: int | None = None
    source_metadata: dict = Field(default_factory=dict)


def utf16_length(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def split_sections(sections: list[Section], *, max_chars: int = 1200) -> list[Section]:
    chunks = []
    for section in sections:
        source = section.text.replace("\0", "").rstrip()
        metadata = section.source_metadata
        start_offset = metadata.get("startOffset")
        start_line = metadata.get("startLine")
        anchored = start_offset is not None and start_line is not None and "\0" not in section.text
        cursor = 0
        while cursor < len(source):
            start = cursor
            while start < len(source) and source[start].isspace():
                start += 1
            if start == len(source):
                break
            stop = min(start + max_chars, len(source))
            if stop < len(source):
                # Prefer a paragraph or sentence boundary within the latter half.
                boundaries = list(CHUNK_BOUNDARY.finditer(source, start, stop))
                if boundaries and boundaries[-1].end() - start >= max_chars // 2:
                    stop = boundaries[-1].end()
                if source[stop - 1:stop + 1] == "\r\n":
                    stop += 1
            text = source[start:stop].rstrip()
            if anchored:
                prefix = source[cursor:start]
                offset = start_offset + utf16_length(prefix)
                line = start_line + len(LINE_BREAK.findall(prefix))
                chunk_metadata = {
                    **metadata,
                    "startOffset": offset,
                    "endOffset": offset + utf16_length(text),
                    "startLine": line,
                    "endLine": line + len(LINE_BREAK.findall(text)),
                }
                consumed = source[cursor:stop]
                start_offset += utf16_length(consumed)
                start_line += len(LINE_BREAK.findall(consumed))
            else:
                chunk_metadata = metadata
            chunks.append(
                section.model_copy(update={"text": text, "source_metadata": chunk_metadata})
            )
            cursor = stop
    return chunks
