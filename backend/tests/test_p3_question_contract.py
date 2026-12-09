from pathlib import Path

import yaml

from app.main import app


def test_p3_question_routes_match_the_published_contract():
    contract_path = Path(__file__).resolve().parents[2] / "docs" / "api" / "openapi.yaml"
    contract = yaml.safe_load(contract_path.read_text(encoding="utf-8"))
    expected = {
        (path, method): operation
        for path, operations in contract["paths"].items()
        if path.startswith(("/questions/", "/saved-questions", "/question-sets"))
        for method, operation in operations.items()
        if isinstance(operation, dict) and operation.get("x-phase") == "P3"
    }
    assert len(expected) == 13

    paths = app.openapi()["paths"]
    for (path, method), operation in expected.items():
        live = paths["/api/v1" + path][method]
        assert live["operationId"] == operation["operationId"]
        assert live["security"] == [{"BearerAuth": []}]
        assert {code for code in live["responses"] if code.startswith("2")} == {
            code for code in operation["responses"] if code.startswith("2")
        }
