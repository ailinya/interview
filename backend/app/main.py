from fastapi import FastAPI

from app.api.v1.router import router
from app.core.errors import register_error_handlers
from app.core.logging import register_request_logging

app = FastAPI(title="知屿 API", version="0.1.0")
register_request_logging(app)
register_error_handlers(app)
app.include_router(router, prefix="/api/v1")
