from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from app.modules.jobs.service import JobError


class InterviewState(TypedDict):
    question_ids: list[str]
    answer_ids: list[str]


def _invalid_checkpoint() -> JobError:
    return JobError("INTERVIEW_CHECKPOINT_INVALID", "面试进度与场次记录不一致", retryable=False)


def compile_interview(checkpointer):
    def next_node(state: InterviewState):
        return "await_answer" if len(state["answer_ids"]) < len(state["question_ids"]) else "await_finish"

    def await_answer(state: InterviewState):
        question_id = state["question_ids"][len(state["answer_ids"])]
        response = interrupt({"questionId": question_id})
        if response["questionId"] != question_id:
            raise _invalid_checkpoint()
        return {"answer_ids": [*state["answer_ids"], response["answerId"]]}

    def await_finish(_: InterviewState):
        interrupt({"status": "awaiting_finish"})
        return {}

    graph = StateGraph(InterviewState)
    graph.add_node("await_answer", await_answer)
    graph.add_node("await_finish", await_finish)
    graph.add_conditional_edges(START, next_node, ["await_answer", "await_finish"])
    graph.add_conditional_edges("await_answer", next_node, ["await_answer", "await_finish"])
    graph.add_edge("await_finish", END)
    return graph.compile(checkpointer=checkpointer)


def advance_interview(graph, config, question_ids: list[str], answers: dict[str, str], *, finish_ready: bool) -> None:
    snapshot = graph.get_state(config)
    if not snapshot.values:
        graph.invoke({"question_ids": question_ids, "answer_ids": []}, config, durability="sync")
        snapshot = graph.get_state(config)
    if snapshot.values["question_ids"] != question_ids:
        raise _invalid_checkpoint()

    answer_ids = snapshot.values["answer_ids"]
    if answer_ids != [answers.get(question_id) for question_id in question_ids[:len(answer_ids)]]:
        raise _invalid_checkpoint()
    # A worker can stop after saving a step, before the next node records its interrupt.
    if snapshot.next and not snapshot.interrupts:
        graph.invoke(None, config, durability="sync")
        snapshot = graph.get_state(config)

    while snapshot.next:
        if len(snapshot.interrupts) != 1:
            raise _invalid_checkpoint()
        pending = snapshot.interrupts[0]
        index = len(snapshot.values["answer_ids"])
        if index < len(question_ids):
            question_id = question_ids[index]
            if snapshot.next != ("await_answer",) or pending.value != {"questionId": question_id}:
                raise _invalid_checkpoint()
            answer_id = answers.get(question_id)
            if answer_id is None:
                return
            response = {"questionId": question_id, "answerId": answer_id}
        else:
            if snapshot.next != ("await_finish",) or pending.value != {"status": "awaiting_finish"}:
                raise _invalid_checkpoint()
            if not finish_ready:
                return
            response = {"threadId": config["configurable"]["thread_id"]}
        graph.invoke(Command(resume={pending.id: response}), config, durability="sync")
        snapshot = graph.get_state(config)
