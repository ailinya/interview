import json
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.models import qwen
from app.modules.auth.models import User
from app.modules.interviews import evaluation, service as interviews
from app.modules.interviews.models import Interview, InterviewEvaluation, InterviewQuestionSnapshot
from app.modules.jobs.service import JobError, run_job

from test_p0_postgresql import anyio_backend, browser, login, postgres, register  # noqa: F401


@pytest.mark.anyio
async def test_evaluation_resumes_scores_and_retries_with_frozen_input(postgres, monkeypatch):
    for module in (interviews, evaluation):
        monkeypatch.setattr(module, "dispatch_job", lambda _: False)
    responses = []

    def score(schema, messages, **_):
        answer = json.loads(messages[1][1])["text"]
        responses.append(answer)
        if len(responses) == 2:
            raise KeyboardInterrupt()
        if len(responses) == 3:
            raise JobError("MODEL_TIMEOUT", "评审请求超时")
        detail = {"accuracy": 90, "completeness": 80, "clarity": 70} if answer == "作答一" else {
            "accuracy": 60, "completeness": 70, "clarity": 80,
        }
        return schema.model_validate({
            "scoreDetail": detail, "rationale": "按冻结的评分标准判断。",
            "masteredPoints": ["事务"], "missingPoints": ["示例"], "suggestions": ["补充一个实例"],
        })

    monkeypatch.setattr(qwen, "structured_response", score)
    async with browser() as owner, browser() as other:
        for client, name in [(owner, "evaluationowner"), (other, "evaluationother")]:
            assert (await register(client, name)).status_code == 201
            assert (await login(client, name)).status_code == 200
        with Session(postgres) as db, db.begin():
            owner_id = db.scalar(select(User.id).where(User.username == "evaluationowner"))
            interview = Interview(owner_id=owner_id, title="评审实践", question_count=2)
            db.add(interview)
            db.flush()
            interview_id = interview.id
            question_ids = [uuid4(), uuid4()]
            db.add_all(InterviewQuestionSnapshot(
                id=question_id, interview_id=interview_id, source_question_id=uuid4(), position=position,
                content={
                    "prompt": f"解释事务 {position}", "questionType": "简答", "difficulty": "medium",
                    "knowledgePoints": ["事务"], "referenceAnswer": "参考回答",
                    "gradingCriteria": [{"name": "概念", "description": "说明关键点"}],
                    "source": {"type": "topic", "topic": "事务"}, "citations": [],
                },
            ) for position, question_id in enumerate(question_ids, start=1))

        answer_ids = []
        for question_id, text in zip(question_ids, ["作答一", "作答二"], strict=True):
            submitted = await owner.put(
                f"interviews/{interview_id}/questions/{question_id}/answer", json={"mode": "text", "text": text},
            )
            assert submitted.status_code == 201, submitted.text
            answer_ids.append(submitted.json()["id"])

        finish = await owner.post(f"interviews/{interview_id}/finish")
        assert finish.status_code == 202, finish.text
        evaluation_id = UUID(finish.json()["evaluationId"])
        path = f"evaluations/{evaluation_id}"
        assert (await other.get(path)).status_code == 404
        assert (await other.post(f"{path}/retry", headers={"Idempotency-Key": "foreign"})).status_code == 404
        with Session(postgres) as db:
            frozen = db.get(InterviewEvaluation, evaluation_id).frozen_input
        assert [item["text"] for item in frozen["questions"]] == ["作答一", "作答二"]

        with pytest.raises(KeyboardInterrupt):
            run_job(evaluation_id, 1)
        assert (await owner.get(path)).json()["status"] == "running"
        run_job(evaluation_id, 1)
        failed = (await owner.get(path)).json()
        assert failed["status"] == "failed" and failed["failure"]["code"] == "MODEL_TIMEOUT"
        assert failed["report"] is None
        assert (await owner.get(f"interviews/{interview_id}")).json()["status"] == "evaluation_failed"
        assert responses == ["作答一", "作答二", "作答二"]

        retry_headers = {"Idempotency-Key": "retry-evaluation"}
        retried = await owner.post(f"{path}/retry", headers=retry_headers)
        assert retried.status_code == 202 and retried.json()["id"] == str(evaluation_id)
        assert retried.headers["Location"] == f"/api/v1/{path}"
        replay = await owner.post(f"{path}/retry", headers=retry_headers)
        assert replay.json() == retried.json()
        run_job(evaluation_id, 2)
        run_job(evaluation_id, 2)
        result = (await owner.get(path)).json()
        assert result["status"] == "succeeded", result
        report = result["report"]
        assert report["overallScore"] == 75
        assert report["scoreDetail"] == {"accuracy": 75, "completeness": 75, "clarity": 75}
        assert report["suggestions"] == ["补充一个实例"]
        assert [item["score"] for item in report["answers"]] == [80, 70]
        assert [item["answerId"] for item in report["answers"]] == answer_ids
        assert responses == ["作答一", "作答二", "作答二", "作答一", "作答二"]
        with Session(postgres) as db:
            assert db.get(InterviewEvaluation, evaluation_id).frozen_input == frozen
        finished = await owner.post(f"interviews/{interview_id}/finish")
        assert finished.status_code == 200 and finished.json()["status"] == "completed"
        assert (await owner.post(f"{path}/retry", headers={"Idempotency-Key": "finished"})).status_code == 409
