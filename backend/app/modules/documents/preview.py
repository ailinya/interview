from uuid import UUID

from sqlalchemy.orm import Session

from app.modules.documents import repository, service
from app.modules.documents.models import Document
from app.modules.documents.parsers.chunks import utf16_length
from app.modules.documents.schemas import (
    CitationPreviewBox,
    CitationPreviewLocation,
    CitationTextPreview,
    CitationUrlPreview,
)


def build_citation_preview(
    db: Session, document: Document, version_id: UUID, chunk_id: UUID
) -> CitationTextPreview | CitationUrlPreview:
    chunk = repository.published_citation_chunk(db, document, version_id, chunk_id)
    metadata = chunk.source_metadata
    citation = CitationPreviewLocation(
        excerpt=chunk.content[:4000],
        page_number=chunk.page_number,
        heading_path=chunk.heading_path or None,
    )
    if document.kind in {"word", "powerpoint"}:
        context, truncated = repository.citation_context(
            db, chunk, same_page=document.kind == "powerpoint"
        )
        pieces = [neighbor.content for neighbor in context]
        target = next(index for index, neighbor in enumerate(context) if neighbor.id == chunk.id)
        offset = sum(utf16_length(piece) + 2 for piece in pieces[:target])
        citation.start_offset = offset
        citation.end_offset = offset + utf16_length(chunk.content)
        return CitationTextPreview(
            text="\n\n".join(pieces), truncated=truncated, citation=citation
        )

    if document.kind in {"text", "markdown"} and "endOffset" in metadata:
        citation.start_offset = metadata["startOffset"]
        citation.end_offset = metadata["endOffset"]
        citation.start_line = metadata["startLine"]
        citation.end_line = metadata["endLine"]
    if document.kind == "pdf" and metadata.get("boxes"):
        citation.boxes = [CitationPreviewBox.model_validate(box) for box in metadata["boxes"]]
    return CitationUrlPreview(url=service.content_url(document, "inline"), citation=citation)
