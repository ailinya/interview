from pathlib import Path

import yaml

from app.main import app
from app.modules.jobs.service import _handler_for


def test_p2_routes_match_the_published_contract():
    contract_path = Path(__file__).resolve().parents[2] / "docs" / "api" / "openapi.yaml"
    contract = yaml.safe_load(contract_path.read_text(encoding="utf-8"))
    expected = {
        (path, method): operation
        for path, operations in contract["paths"].items()
        for method, operation in operations.items()
        if isinstance(operation, dict) and operation.get("x-phase") == "P2"
    }
    assert len(expected) == 20

    paths = app.openapi()["paths"]
    for (path, method), operation in expected.items():
        live = paths["/api/v1" + path][method]
        assert live["operationId"] == operation["operationId"]
        assert live["security"] == [{"BearerAuth": []}]
        assert {code for code in live["responses"] if code.startswith("2")} == {
            code for code in operation["responses"] if code.startswith("2")
        }


def test_p2_jobs_have_registered_worker_handlers():
    assert _handler_for("collection").__name__ == "process_collection_job"
    assert _handler_for("organization").__name__ == "process_organization_job"
