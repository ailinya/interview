import asyncio
import json

import pytest

from app.ai.models.asr import _receive_transcript
from app.main import app


@pytest.mark.parametrize(("method", "path", "operation"), [
    ("get", "/answers/{answerId}/transcription", "getAnswerTranscription"),
    ("post", "/answers/{answerId}/transcription/retry", "retryAnswerTranscription"),
    ("put", "/answers/{answerId}/transcript", "correctAnswerTranscript"),
])
def test_transcription_routes_use_bearer_and_contract_operation_ids(method, path, operation):
    route = app.openapi()["paths"]["/api/v1" + path][method]
    assert route["operationId"] == operation
    assert route["security"] == [{"BearerAuth": []}]


def test_asr_uses_only_final_sentences_and_deduplicates_by_provider_id():
    task_id = "provider-task"

    def event(kind, sentence=None):
        return json.dumps({
            "header": {"task_id": task_id, "event": kind},
            "payload": {"output": {"sentence": sentence}},
        })

    class Socket:
        frames = iter([
            event("result-generated", {"sentence_id": 2, "sentence_end": False, "text": "incomplete"}),
            event("result-generated", {"sentence_id": 2, "sentence_end": True, "text": "Second."}),
            event("result-generated", {"sentence_id": 0, "heartbeat": True}),
            event("result-generated", {"sentence_id": 1, "sentence_end": True, "text": "First."}),
            event("result-generated", {"sentence_id": 2, "sentence_end": True, "text": "Second."}),
            event("task-finished"),
        ])

        async def recv(self):
            return next(self.frames)

    assert asyncio.run(_receive_transcript(Socket(), task_id)) == "First.\nSecond."
