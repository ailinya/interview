import re

from pydantic import BaseModel, Field


class Section(BaseModel):
    text: str
    page_number: int | None = None
    heading_path: list[str] = Field(default_factory=list)
    start_ms: int | None = None
    end_ms: int | None = None
    source_metadata: dict = Field(default_factory=dict)


def split_sections(sections: list[Section], *, max_chars: int = 1200) -> list[Section]:
    chunks = []
    for section in sections:
        text = section.text.replace("\0", "").strip()
        while len(text) > max_chars:
            # Prefer a paragraph or sentence boundary within the latter half.
            boundaries = list(
                re.finditer(r"\n\n|[。！？.!?](?:\s|$)|\n", text[:max_chars])
            )
            cutoff = boundaries[-1].end() if boundaries else 0
            if cutoff < max_chars // 2:
                cutoff = max_chars
            chunks.append(section.model_copy(update={"text": text[:cutoff].strip()}))
            text = text[cutoff:].lstrip()
        if text:
            chunks.append(section.model_copy(update={"text": text}))
    return chunks
