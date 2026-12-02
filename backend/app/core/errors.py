from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DisconnectionError, OperationalError, TimeoutError
from starlette.exceptions import HTTPException


class Problem(Exception):
    def __init__(
        self, status: int, code: str, title: str, *, errors: list | None = None
    ):
        super().__init__(code)
        self.status = status
        self.code = code
        self.title = title
        self.errors = errors

    def response(self, headers: dict | None = None) -> JSONResponse:
        payload = {
            "type": f"urn:zhiyu:problem:{self.code.lower().replace('_', '-')}",
            "title": self.title,
            "status": self.status,
            "code": self.code,
        }
        if self.errors:
            payload["errors"] = self.errors
        if self.status == 401:
            headers = {**(headers or {}), "Cache-Control": "no-store"}
            if self.code == "AUTH_REQUIRED":
                headers["WWW-Authenticate"] = "Bearer"
        return JSONResponse(
            payload,
            status_code=self.status,
            headers=headers,
            media_type="application/problem+json",
        )


def validation_problem(errors: list) -> Problem:
    return Problem(422, "VALIDATION_FAILED", "请求参数不合法", errors=errors)


def resource_not_found() -> Problem:
    return Problem(404, "RESOURCE_NOT_FOUND", "资源不存在或当前账号不可见")


def database_unavailable() -> Problem:
    return Problem(503, "SERVICE_UNAVAILABLE", "服务暂时不可用")


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(Problem)
    async def handle_problem(request: Request, problem: Problem) -> JSONResponse:
        return problem.response()

    @app.exception_handler(HTTPException)
    async def handle_http_error(request: Request, exc: HTTPException) -> JSONResponse:
        title, code = {
            404: ("资源不存在", "RESOURCE_NOT_FOUND"),
            405: ("请求方法不受支持", "METHOD_NOT_ALLOWED"),
        }.get(exc.status_code, ("请求失败", "HTTP_ERROR"))
        return Problem(exc.status_code, code, title).response(exc.headers)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        errors = []
        for error in exc.errors():
            location, *field = error["loc"]
            errors.append(
                {
                    "location": location,
                    "field": ".".join(map(str, field)),
                    "message": error["msg"][:256],
                }
            )
        return validation_problem(errors).response()

    async def handle_database_unavailable(
        request: Request, exc: Exception
    ) -> JSONResponse:
        return database_unavailable().response()

    for error_type in (DisconnectionError, OperationalError, TimeoutError):
        app.add_exception_handler(error_type, handle_database_unavailable)

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        return Problem(500, "INTERNAL_ERROR", "服务处理失败").response()
