from app.main import app


def test_finish_interview_route_is_authenticated():
    operation = app.openapi()["paths"]["/api/v1/interviews/{interviewId}/finish"]["post"]
    assert operation["operationId"] == "finishInterview"
    assert operation["security"] == [{"BearerAuth": []}]
    assert {code for code in operation["responses"] if code.startswith("2")} == {"200", "202"}
