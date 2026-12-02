from uuid import uuid4

import pytest


def test_public_search_uses_opt_in_and_only_the_user_question(monkeypatch):
    from app.ai.agents import knowledge_qa

    calls = []
    monkeypatch.setattr(knowledge_qa, "choose_sources", lambda *_: "both")
    monkeypatch.setattr(knowledge_qa, "knowledge_search", lambda *_: [])
    monkeypatch.setattr(knowledge_qa, "web_search", lambda query: calls.append(query) or [])
    monkeypatch.setattr(knowledge_qa, "public_query", lambda question: question)
    monkeypatch.setattr(knowledge_qa, "rewrite_query", lambda *_: "公开资料检索")
    monkeypatch.setattr(knowledge_qa, "compose_answer", lambda *_, **__: ("缺少证据", []))
    values = {
        "question": "Python 官方文档在哪里",
        "scope": {"type": "knowledge_base", "knowledgeBaseId": str(uuid4())},
        "history": [{"role": "assistant", "content": "保密资料"}],
    }
    result = knowledge_qa.generate_answer(uuid4(), **values, allow_web=False)
    assert result["evidenceStatus"] == "insufficient"
    assert calls == []
    knowledge_qa.generate_answer(uuid4(), **values, allow_web=True)
    assert calls == ["Python 官方文档在哪里", "公开资料检索"]


def test_citations_are_selected_from_existing_evidence(monkeypatch):
    from app.ai.agents import knowledge_qa

    citation = {"id": str(uuid4()), "sourceType": "document", "title": "笔记", "excerpt": "证据"}
    monkeypatch.setattr(knowledge_qa, "choose_sources", lambda *_: "knowledge")
    monkeypatch.setattr(knowledge_qa, "knowledge_search", lambda *_: [citation])
    monkeypatch.setattr(knowledge_qa, "compose_answer", lambda *_, **__: ("回答", [1, 1, 9]))
    result = knowledge_qa.generate_answer(
        uuid4(), question="问题", scope={"type": "document", "documentId": str(uuid4())},
        allow_web=False, history=[],
    )
    assert result["citations"] == [citation]
    assert result["evidenceStatus"] == "supported"


def test_followup_composer_only_receives_current_scope_evidence(monkeypatch):
    from app.ai.agents import knowledge_qa

    monkeypatch.setattr(knowledge_qa, "choose_sources", lambda *_: "direct")

    def compose(question, evidence, *, direct):
        assert evidence == []
        return "请明确要查询的内容。", []

    monkeypatch.setattr(knowledge_qa, "compose_answer", compose)
    result = knowledge_qa.generate_answer(
        uuid4(), question="再念一次上轮答复",
        scope={"type": "document", "documentId": str(uuid4())}, allow_web=False,
        history=[
            {"role": "user", "content": "另一个范围中的问题"},
            {"role": "assistant", "content": "只在另一个范围中授权的内容"},
        ],
    )
    assert result["citations"] == []


def test_embedding_validates_provider_dimensions_and_order(monkeypatch):
    from app.ai.models import qwen
    from app.modules.jobs.service import JobError

    monkeypatch.setattr(qwen, "embedding_dimensions", lambda: 2)
    monkeypatch.setattr(qwen, "embedding_batch", lambda _: [
        {"index": 1, "embedding": [0.1, 0.2]}, {"index": 0, "embedding": [0.4, 0.5]},
    ])
    assert qwen.embed(["甲", "乙"]) == [[0.4, 0.5], [0.1, 0.2]]
    with pytest.raises(JobError, match="MODEL_RESPONSE_INVALID"):
        qwen.embed(["甲"])
