import pytest

from app.main import app


@pytest.mark.parametrize(("method", "path", "operation"), [
    ("get", "/evaluations/{evaluationId}", "getEvaluation"),
    ("post", "/evaluations/{evaluationId}/retry", "retryEvaluation"),
])
def test_evaluation_routes_require_bearer(method, path, operation):
    route = app.openapi()["paths"]["/api/v1" + path][method]
    assert route["operationId"] == operation
    assert route["security"] == [{"BearerAuth": []}]
