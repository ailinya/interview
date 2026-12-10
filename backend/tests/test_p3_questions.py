import json
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.main import app
from app.modules.question_generation import workflow
from app.modules.question_generation.schemas import QuestionGenerationCreate


def test_new_generation_requires_position_candidate_and_knowledge_scope():
    payload = {"count": 1, "difficulty": "medium", "source": {"type": "topic", "topic": "数据库"}}
    with pytest.raises(ValidationError):
        QuestionGenerationCreate.model_validate(payload)
    payload.update(positionId=str(uuid4()), candidateId=str(uuid4()),
                   source={"type": "document", "documentId": str(uuid4())})
    assert QuestionGenerationCreate.model_validate(payload).model_dump(mode="json", by_alias=True)["candidateId"] == payload["candidateId"]
    with pytest.raises(ValidationError):
        QuestionGenerationCreate.model_validate({**payload, "source": {"type": "topic", "topic": "数据库"}})


def test_directed_prompt_uses_three_sources_without_internal_ids(monkeypatch):
    def respond(_schema, messages, **_):
        prompt, payload = messages[0][1], json.loads(messages[1][1])
        assert "岗位" in prompt and "简历" in prompt and "评分标准" in prompt
        assert payload["position"] == {"name": "后端工程师", "requirements": "掌握事务", "responsibilities": "维护订单"}
        assert payload["resume"] == "在订单项目中实现事务回滚"
        assert payload["evidence"][0]["excerpt"] == "事务提供原子性。"
        assert payload["configuration"] == {"difficulty": "medium", "focus": "故障恢复", "count": 1}
        return {"questions": [{
            "prompt": "订单事务回滚后如何恢复？", "questionType": "场景题", "knowledgePoints": ["事务"],
            "referenceAnswer": "说明原子性。", "gradingCriteria": [{"name": "完整性", "description": "说明回滚边界"}],
            "citationNumbers": [1],
        }]}

    monkeypatch.setattr(workflow.qwen, "structured_response", respond)
    context = {"position": {"name": "后端工程师", "requirements": "掌握事务", "responsibilities": "维护订单"},
               "resume": "在订单项目中实现事务回滚"}
    configuration = {"positionId": str(uuid4()), "candidateId": str(uuid4()), "count": 1,
                     "difficulty": "medium", "focus": "故障恢复", "source": {"type": "document"}}
    evidence = [{"title": "数据库", "excerpt": "事务提供原子性。"}]
    assert workflow._draft_batch(configuration, evidence, [], 1, None, context=context)[0]["citationNumbers"] == [1]


@pytest.mark.parametrize(("method", "path", "operation"), [
    ("post", "/questions/generations", "createQuestionGeneration"),
    ("get", "/questions/generations/{generationId}", "getQuestionGeneration"),
    ("post", "/questions/generations/{generationId}/retry", "retryQuestionGeneration"),
    ("get", "/saved-questions", "listSavedQuestions"),
    ("post", "/saved-questions", "saveQuestion"),
    ("get", "/saved-questions/{questionId}", "getSavedQuestion"),
    ("patch", "/saved-questions/{questionId}", "updateSavedQuestion"),
    ("delete", "/saved-questions/{questionId}", "deleteSavedQuestion"),
    ("get", "/question-sets", "listQuestionSets"),
    ("post", "/question-sets", "createQuestionSet"),
    ("get", "/question-sets/{questionSetId}", "getQuestionSet"),
    ("patch", "/question-sets/{questionSetId}", "updateQuestionSet"),
    ("delete", "/question-sets/{questionSetId}", "deleteQuestionSet"),
])
def test_question_route_contract(method, path, operation):
    route = app.openapi()["paths"]["/api/v1" + path][method]
    assert route["operationId"] == operation
    assert route["security"] == [{"BearerAuth": []}]


@pytest.mark.parametrize(("count", "expected_batches"), [(5, [3, 2]), (30, [3] * 10)])
def test_question_generation_limits_model_batch_size_and_waits_longer(monkeypatch, count, expected_batches):
    model_calls = []
    published = []
    evidence = [{"title": "事务隔离", "excerpt": "不同隔离级别约束事务可见性。"}]

    def respond(_schema, messages, *, method, timeout=45):
        payload = json.loads(messages[1][1])
        batch_count = payload["configuration"]["count"]
        offset = len(payload["previousPrompts"])
        model_calls.append((batch_count, timeout))
        return {"questions": [{
            "prompt": f"请解释事务隔离问题 {offset + number + 1}",
            "questionType": "概念题",
            "knowledgePoints": ["事务隔离"],
            "referenceAnswer": "说明事务可以看到哪些已提交的数据。",
            "gradingCriteria": [{"name": "可见性", "description": "说明快照可见性。"}],
            "citationNumbers": [1],
        } for number in range(batch_count)]}

    monkeypatch.setattr(workflow.qwen, "structured_response", respond)
    graph = workflow.compile_generation(
        {"count": count, "difficulty": "medium", "source": {"type": "knowledge_base"}},
        None, lambda: evidence, lambda _: None,
        lambda questions, _: published.extend(questions),
    )
    graph.invoke({"attempt": 1}, {"recursion_limit": 32})

    assert model_calls == [(size, 90) for size in expected_batches]
    assert len(published) == count
    assert all(item["citations"] == evidence for item in published)
