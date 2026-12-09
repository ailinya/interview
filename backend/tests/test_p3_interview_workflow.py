from uuid import uuid4

from langgraph.checkpoint.memory import InMemorySaver

from app.modules.interviews.workflow import advance_interview, compile_interview


def test_interview_waits_in_order_and_uses_only_committed_business_events():
    checkpointer = InMemorySaver()
    config = {"configurable": {"thread_id": "interview:" + str(uuid4())}}
    first, second = str(uuid4()), str(uuid4())
    first_answer, second_answer = str(uuid4()), str(uuid4())
    graph = compile_interview(checkpointer)
    advance_interview(graph, config, [first, second], {second: second_answer}, finish_ready=False)
    snapshot = graph.get_state(config)
    assert snapshot.next == ("await_answer",)
    assert snapshot.interrupts[0].value == {"questionId": first}
    assert snapshot.values["answer_ids"] == []

    graph = compile_interview(checkpointer)
    committed = {first: first_answer, second: second_answer}
    advance_interview(graph, config, [first, second], committed, finish_ready=False)
    snapshot = graph.get_state(config)
    assert snapshot.values["answer_ids"] == [first_answer, second_answer]
    assert snapshot.next == ("await_finish",)
    assert snapshot.interrupts[0].value == {"status": "awaiting_finish"}
    checkpoint_id = snapshot.config["configurable"]["checkpoint_id"]
    advance_interview(graph, config, [first, second], committed, finish_ready=False)
    assert graph.get_state(config).config["configurable"]["checkpoint_id"] == checkpoint_id
    advance_interview(graph, config, [first, second], committed, finish_ready=True)
    assert graph.get_state(config).next == ()
