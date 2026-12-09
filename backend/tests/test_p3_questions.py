import json

import pytest

from app.main import app
from app.modules.question_generation import workflow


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
