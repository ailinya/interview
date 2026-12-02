from uuid import UUID


def process_document_job(job_id: UUID, attempt: int) -> None:
    from app.modules.documents.ingestion import run_ingestion

    run_ingestion(job_id, attempt)
