import re
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import Problem
from app.infrastructure.database.checkpoints import postgres_checkpointer
from app.modules.jobs.models import Job
from app.modules.jobs.service import JobError, worker_engine
from app.modules.question_generation.models import GeneratedQuestion, QuestionGeneration
from app.modules.question_generation.schemas import QuestionContent
from app.modules.question_generation.service import (
    DIRECTED_PROMPT_VERSION, JOB_KIND, PROMPT_VERSION, resolve_directed_context, validate_source,
)
from app.modules.question_generation.workflow import compile_generation
from app.modules.retrieval import service as retrieval


RESUME_CONTEXT_LIMIT = 12000
EMAIL_ADDRESS = re.compile(r"[\w.!#$%&'*+/=?^_`{|}~-]+@[\w.-]+\.[\w-]+")


def process_question_generation_job(job_id: UUID, attempt: int) -> None:
    engine = worker_engine()
    settings = get_settings()
    with Session(engine) as db:
        job = db.get(Job, job_id)
        if job is None or job.kind != JOB_KIND or job.status != "running" or job.attempt != attempt or job.result_ref:
            return
        generation = db.get(QuestionGeneration, job_id)
        if generation is None:
            raise JobError("RELATED_RESOURCE_NOT_FOUND", "出题任务配置不存在", retryable=False)
        owner_id, configuration = job.owner_id, generation.configuration
        try:
            directed = resolve_directed_context(db, owner_id, configuration)
        except Problem as problem:
            if problem.status not in (404, 409):
                raise
            raise JobError(problem.code, "岗位或候选人简历已不可用于出题", retryable=False) from None

    source = configuration["source"]
    prompt_version = DIRECTED_PROMPT_VERSION if directed else PROMPT_VERSION
    context = None
    if directed:
        context = {
            "position": {"name": directed.position_name, "requirements": directed.requirements,
                         "responsibilities": directed.responsibilities},
            "resume": EMAIL_ADDRESS.sub("[邮箱已隐藏]", directed.resume_text)[:RESUME_CONTEXT_LIMIT],
        }

    def verify_evidence(db, evidence, *, lock=False):
        try:
            validate_source(db, owner_id, source)
            active = retrieval.current_evidence_ids(db, owner_id, source, evidence, lock=lock)
        except Problem as problem:
            if problem.status != 404:
                raise
            raise JobError("RELATED_RESOURCE_NOT_FOUND", "关联资料已删除或不可访问", retryable=False) from None
        if active != {reference["chunkId"] for reference in evidence}:
            raise JobError("EVIDENCE_CHANGED", "出题期间资料版本发生变更，请重试")

    def prepare_evidence():
        with Session(engine) as db, db.begin():
            verify_evidence(db, [])
            job = db.get(Job, job_id, with_for_update=True)
            job.stage, job.progress = "preparing_questions", 20
            generation = db.get(QuestionGeneration, job_id)
            generation.model = settings.qwen_chat_model
            generation.prompt_version = prompt_version
        if source["type"] == "topic":
            return []
        if directed:
            query = " ".join(filter(None, (directed.position_name, configuration["focus"],
                                           directed.requirements, directed.responsibilities)))
        else:
            query = " ".join(filter(None, (configuration["focus"], configuration["role"], configuration["instructions"])))
        try:
            evidence = retrieval.knowledge_search(owner_id, source, query or "资料主要概念 原理 实践案例 常见问题")
        except Problem as problem:
            if problem.status != 404:
                raise
            raise JobError("RELATED_RESOURCE_NOT_FOUND", "关联资料已删除或不可访问", retryable=False) from None
        if not evidence:
            raise JobError("INSUFFICIENT_EVIDENCE", "所选资料未检索到可用内容，请确认文档已完成索引")
        return evidence

    def verify_for_generation(evidence):
        with Session(engine) as db, db.begin():
            verify_evidence(db, evidence)
            generation = db.get(QuestionGeneration, job_id)
            if generation.model != settings.qwen_chat_model or generation.prompt_version != prompt_version:
                raise JobError("MODEL_CONFIGURATION_CHANGED", "出题模型或提示词已更新，请重试")
            job = db.get(Job, job_id, with_for_update=True)
            job.stage, job.progress = "generating_questions", 45

    def persist(questions, evidence):
        with Session(engine) as db, db.begin():
            job = db.get(Job, job_id, with_for_update=True)
            if job is None or job.attempt != attempt or job.status != "running" or job.result_ref:
                return
            verify_evidence(db, evidence, lock=True)
            db.add_all(
                GeneratedQuestion(
                    generation_id=job_id, position=position,
                    content=QuestionContent.model_validate(question).model_dump(mode="json", by_alias=True),
                )
                for position, question in enumerate(questions, start=1)
            )
            job.result_ref = str(job_id)
            job.stage = "questions_saved"

    graph_config = {"configurable": {"thread_id": f"question_generation:{job_id}"}, "recursion_limit": 32}
    with postgres_checkpointer(settings.database_url) as checkpointer:
        graph = compile_generation(
            configuration, checkpointer, prepare_evidence, verify_for_generation, persist, context=context,
        )
        snapshot = graph.get_state(graph_config)
        if snapshot.values.get("attempt") != attempt:
            graph.invoke({"attempt": attempt}, graph_config, durability="sync")
        elif snapshot.next:
            graph.invoke(None, graph_config, durability="sync")
