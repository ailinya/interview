from uuid import uuid4

import pytest
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage

from app.ai.agents import knowledge_qa


class ToolCallingModel(FakeMessagesListChatModel):
    calls: int = 0
    inputs: list = []

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, **kwargs):
        self.calls += 1
        self.inputs.append(messages)
        return super()._generate(messages, **kwargs)


def tools(*calls):
    return AIMessage(content="", tool_calls=[
        {"name": name, "args": args, "id": str(uuid4())} for name, args in calls
    ])


def search(name, query):
    return (name, {"query": query})


def turn(monkeypatch, responses, structured):
    model = ToolCallingModel(responses=responses)
    monkeypatch.setattr(knowledge_qa, "chat_model", lambda: model)
    monkeypatch.setattr(knowledge_qa, "structured_response", structured)
    monkeypatch.setattr(knowledge_qa, "filter_current_evidence", lambda _owner, _scope, items: items)
    return model


def ask(*, allow_web=True, history=(), question="对照 Python 技术笔记与官方文档"):
    return knowledge_qa.generate_answer(
        uuid4(), question=question, scope={"type": "document", "documentId": str(uuid4())},
        allow_web=allow_web, history=list(history),
    )


def test_direct_answer_uses_one_model_call_and_no_search(monkeypatch):
    model = turn(
        monkeypatch, [tools(("direct_answer", {"content": "你好"}))],
        lambda *_: pytest.fail("unexpected auxiliary model call"),
    )
    monkeypatch.setattr(knowledge_qa, "knowledge_search", lambda *_: pytest.fail("unexpected knowledge search"))
    monkeypatch.setattr(knowledge_qa, "web_search", lambda *_: pytest.fail("unexpected web search"))
    result = ask(question="你好", history=[{"role": "assistant", "content": "另一个资料范围的私有回答"}])
    assert result["content"] == "你好"
    assert result["evidenceStatus"] == "not_needed"
    assert result["citations"] == []
    assert model.calls == 1


def test_agent_caps_real_searches_and_primary_model_calls(monkeypatch):
    knowledge_queries = []
    web_queries = []
    helper_calls = []

    def structured(schema, messages):
        helper_calls.append(messages)
        if schema.__name__ == "SearchQuery":
            assert "保密" not in str(messages)
            return schema(query=f"公开查询 {len(helper_calls)}")
        pytest.fail("empty evidence requires no final model call")

    model = turn(monkeypatch, [
        tools(search("knowledge_search", "资料一"), search("web_search", "保密")),
        tools(search("knowledge_search", "资料二"), search("knowledge_search", "资料三")),
        tools(search("web_search", "保密 2")),
        tools(search("web_search", "保密 3")),
        tools(search("web_search", "保密 4")),
    ], structured)
    monkeypatch.setattr(knowledge_qa, "knowledge_search", lambda _, __, query: knowledge_queries.append(query) or [])
    monkeypatch.setattr(knowledge_qa, "web_search", lambda query: web_queries.append(query) or [])
    result = ask(history=[{"role": "user", "content": "保密笔记"}])
    assert knowledge_queries == ["资料一", "资料二"]
    assert web_queries == ["公开查询 1", "公开查询 2", "公开查询 3"]
    assert result["evidenceStatus"] == "insufficient"
    assert model.calls + len(helper_calls) <= 8


def test_disabled_web_tool_is_blocked_even_if_model_requests_it(monkeypatch):
    turn(monkeypatch, [
        tools(search("web_search", "秘密")), AIMessage(content=""),
    ], lambda *_: pytest.fail("unexpected auxiliary model call"))
    monkeypatch.setattr(knowledge_qa, "web_search", lambda *_: pytest.fail("unexpected web search"))
    result = ask(allow_web=False)
    assert result["evidenceStatus"] == "insufficient"


def test_public_query_rejects_private_values_even_if_sanitizer_returns_them(monkeypatch):
    def structured(schema, messages):
        assert "owner@example.com" not in str(messages)
        assert "pasted confidential paragraph" not in str(messages)
        return schema(query="Python docs token:secret-value")

    turn(monkeypatch, [tools(search("web_search", "Python")), AIMessage(content="")], structured)
    monkeypatch.setattr(knowledge_qa, "web_search", lambda *_: pytest.fail("private web query"))
    result = ask(question="Python 公共文档 owner@example.com\npasted confidential paragraph")
    assert result["evidenceStatus"] == "insufficient"


def test_followup_excludes_other_scope_and_passes_current_scope_context(monkeypatch):
    def structured(schema, messages):
        assert "上轮第二点" in str(messages)
        assert "其他范围的回答" not in str(messages)
        return schema(paragraphs=[{"content": "展开后有本轮证据", "citations": [1]}])

    model = turn(monkeypatch, [
        tools(search("knowledge_search", "按上轮第二点定位")), AIMessage(content=""),
    ], structured)
    monkeypatch.setattr(knowledge_qa, "knowledge_search", lambda *_: [
        {"id": str(uuid4()), "sourceType": "document", "title": "笔记", "excerpt": "当前片段"},
    ])
    result = ask(allow_web=False, question="展开第二点", history=[
        {"role": "assistant", "content": "上轮第二点", "sameScope": True},
        {"role": "assistant", "content": "其他范围的回答", "sameScope": False},
    ])
    assert "上轮第二点" in str(model.inputs[0])
    assert "其他范围的回答" not in str(model.inputs[0])
    assert result["content"] == "展开后有本轮证据 [1]"


def test_web_followup_only_uses_prior_public_query(monkeypatch):
    queries = []

    def structured(schema, messages):
        assert "Python 官方文档" in str(messages)
        assert "私有回答" not in str(messages)
        return schema(query="Python 官方文档 最新版本")

    turn(monkeypatch, [tools(search("web_search", "官网怎么说")), AIMessage(content="")], structured)
    monkeypatch.setattr(knowledge_qa, "web_search", lambda query: queries.append(query) or [])
    ask(question="那官网怎么说？", history=[
        {"role": "assistant", "content": "私有回答", "sameScope": True},
        {"role": "public_search", "content": "Python 官方文档"},
    ])
    assert queries == ["Python 官方文档 最新版本"]


def test_explicit_document_question_cannot_bypass_retrieval(monkeypatch):
    turn(monkeypatch, [
        tools(("direct_answer", {"content": "I cannot see the selected file"})),
        AIMessage(content=""),
    ], lambda *_: pytest.fail("empty evidence requires no synthesis"))
    calls = []
    monkeypatch.setattr(knowledge_qa, "knowledge_search", lambda _, __, query: calls.append(query) or [])
    result = ask(allow_web=False, question="What reference code appears in the selected file?")
    assert calls == ["What reference code appears in the selected file?"]
    assert result["evidenceStatus"] == "insufficient"


def test_model_budget_preserves_final_call_when_agent_repeats_a_query(monkeypatch):
    def structured(schema, _):
        return schema(paragraphs=[{"content": "已有证据支持", "citations": [1]}])

    model = turn(monkeypatch, [tools(search("knowledge_search", "同一个查询"))], structured)
    searches = []

    def knowledge(_owner, _scope, query):
        searches.append(query)
        return [{"id": str(uuid4()), "sourceType": "document", "title": "笔记", "excerpt": "片段"}]

    monkeypatch.setattr(knowledge_qa, "knowledge_search", knowledge)
    result = ask(allow_web=False)
    assert searches == ["同一个查询"]
    assert model.calls == 7
    assert result["retrievalRecords"][-1]["modelCalls"] == 8
    assert result["content"] == "已有证据支持 [1]"


def test_combined_intent_finishes_both_first_searches_before_a_rewrite(monkeypatch):
    ordered = []

    def structured(schema, _):
        return schema(query="Python 官方")

    turn(monkeypatch, [
        tools(search("knowledge_search", "资料首查"), search("knowledge_search", "资料重查")),
        tools(search("knowledge_search", "资料重查")),
        AIMessage(content=""),
    ], structured)
    monkeypatch.setattr(knowledge_qa, "knowledge_search", lambda _, __, query: ordered.append(query) or [])
    monkeypatch.setattr(knowledge_qa, "web_search", lambda query: ordered.append(query) or [])
    ask()
    assert ordered == ["资料首查", "Python 官方", "资料重查"]


def test_partial_answer_numbers_verified_citations_in_first_appearance_order(monkeypatch):
    candidates = [
        {"id": str(uuid4()), "sourceType": "document", "title": f"笔记 {index}", "excerpt": f"证据 {index}"}
        for index in range(6)
    ]

    def structured(schema, _):
        if schema.__name__ == "SearchQuery":
            return schema(query="Python 官方文档")
        return schema(paragraphs=[
            {"content": "第二条在前", "citations": [2, 9]},
            {"content": "再次引用，补充第一条 [99]", "citations": [2, 1]},
        ], missing="缺少官方资料")

    model = turn(monkeypatch, [
        tools(search("knowledge_search", "笔记"), search("web_search", "官网")), AIMessage(content=""),
    ], structured)
    monkeypatch.setattr(knowledge_qa, "knowledge_search", lambda *_: candidates)
    monkeypatch.setattr(knowledge_qa, "web_search", lambda *_: [])
    result = ask()
    assert result["evidenceStatus"] == "insufficient"
    assert "第二条在前 [1]" in result["content"]
    assert "再次引用，补充第一条 [1] [2]" in result["content"]
    assert "[99]" not in result["content"]
    assert "公开资料缺少足够证据" in result["content"]
    assert result["citations"] == [{**candidates[1], "number": 1}, {**candidates[0], "number": 2}]
    assert next(record for record in result["retrievalRecords"] if record["source"] == "knowledge")["count"] == 5
    assert model.calls == 2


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


def test_legacy_citation_without_number_preserves_other_null_fields():
    from app.modules.knowledge_chat.schemas import DocumentCitation

    citation = DocumentCitation.model_validate({
        "id": uuid4(), "title": "旧资料", "excerpt": "旧摘录", "sourceType": "document",
        "documentId": uuid4(), "documentVersionId": uuid4(), "chunkId": uuid4(),
        "pageNumber": None, "headingPath": [],
    })
    assert "number" not in citation.model_dump(mode="json", by_alias=True)
    assert citation.model_dump(mode="json", by_alias=True)["pageNumber"] is None
