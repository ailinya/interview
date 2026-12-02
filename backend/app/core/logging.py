import logging
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI, Request


def register_request_logging(app: FastAPI) -> None:
    logger = logging.getLogger("uvicorn.error")

    @app.middleware("http")
    async def log_request(request: Request, call_next):
        request_id = uuid4().hex
        request.state.request_id = request_id
        started = perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["X-Request-ID"] = request_id
            return response
        finally:
            route = request.scope.get("route")
            logger.info("request_id=%s method=%s route=%s status=%s elapsed_ms=%d",
                        request_id, request.method, getattr(route, "path", "unmatched"),
                        status, (perf_counter() - started) * 1000)
