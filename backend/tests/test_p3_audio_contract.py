from app.main import app


def test_audio_routes_use_the_published_methods_statuses_and_bearer_security():
    operations = (
        ("/api/v1/audio", "post", "uploadAnswerAudio", "201"),
        ("/api/v1/audio/{audioId}", "get", "getAnswerAudio", "200"),
        ("/api/v1/audio/{audioId}/content", "get", "openAnswerAudio", "303"),
    )
    paths = app.openapi()["paths"]
    for path, method, operation_id, status in operations:
        endpoint = paths[path][method]
        assert endpoint["operationId"] == operation_id
        assert endpoint["security"] == [{"BearerAuth": []}]
        assert status in endpoint["responses"]
