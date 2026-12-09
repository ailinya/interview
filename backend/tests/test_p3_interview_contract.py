from pathlib import Path

import yaml

from app.main import app


def test_p3_interview_routes_require_authentication_and_match_contract():
    paths = app.openapi()["paths"]
    operations = (
        ("/api/v1/interviews", "post", "createInterview", "201"),
        ("/api/v1/interviews", "get", "listInterviews", "200"),
        ("/api/v1/interviews/{interviewId}", "get", "getInterview", "200"),
    )
    for url, method, operation_id, status in operations:
        operation = paths[url][method]
        assert operation["operationId"] == operation_id
        assert operation["security"] == [{"BearerAuth": []}]
        assert status in operation["responses"]


def test_p3_answer_routes_match_the_published_contract():
    contract_path = Path(__file__).resolve().parents[2] / "docs" / "api" / "openapi.yaml"
    contract = yaml.safe_load(contract_path.read_text(encoding="utf-8"))
    routes = (
        ("/interviews/{interviewId}/questions/{interviewQuestionId}/answer", "put"),
        ("/answers/{answerId}", "get"),
    )

    for url, method in routes:
        expected = contract["paths"][url][method]
        live = app.openapi()["paths"]["/api/v1" + url][method]
        assert live["operationId"] == expected["operationId"]
        assert live["security"] == [{"BearerAuth": []}]
        assert {code for code in live["responses"] if code.startswith("2")} == {
            code for code in expected["responses"] if code.startswith("2")
        }


def test_p3_completion_and_evaluation_routes_match_the_published_contract():
    contract_path = Path(__file__).resolve().parents[2] / "docs" / "api" / "openapi.yaml"
    contract = yaml.safe_load(contract_path.read_text(encoding="utf-8"))
    routes = (
        ("/interviews/{interviewId}/finish", "post"),
        ("/evaluations/{evaluationId}", "get"),
        ("/evaluations/{evaluationId}/retry", "post"),
    )
    paths = app.openapi()["paths"]
    for url, method in routes:
        expected = contract["paths"][url][method]
        live = paths["/api/v1" + url][method]
        assert live["operationId"] == expected["operationId"]
        assert live["security"] == [{"BearerAuth": []}]
        assert {code for code in live["responses"] if code.startswith("2")} == {
            code for code in expected["responses"] if code.startswith("2")
        }
