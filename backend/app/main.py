"""FastAPI app: the API under /api and the built frontend at /."""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app import config
from app.errors import ApiError
from app.models import ErrorBody
from app.prompts import PromptLibrary
from app.routes import ask, check, script
from app.script_store import ScriptStore

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

settings = config.load_settings()
prompts = PromptLibrary.load(config.PROMPTS_DIR)
scripts = ScriptStore.load(config.SCRIPTS_DIR)

app = FastAPI(title="Sidekick")
app.state.settings = settings
app.state.prompts = prompts
app.state.scripts = scripts
app.include_router(script.router)
app.include_router(check.router)
app.include_router(ask.router)


@app.exception_handler(ApiError)
async def handle_api_error(_: Request, exc: ApiError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content=exc.body.model_dump())


@app.exception_handler(RequestValidationError)
async def handle_validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
    body = ErrorBody(error="bad_input", message=str(exc.errors()[0].get("msg", "Invalid input")))
    return JSONResponse(status_code=400, content=body.model_dump())


@app.get("/api/health")
def health() -> dict[str, bool]:
    return {"ok": True}


# The event's Cloud Run guide asks for /healthz as well.
@app.get("/healthz")
def healthz() -> dict[str, bool]:
    return {"ok": True}


if config.STATIC_DIR.is_dir():
    app.mount("/", StaticFiles(directory=config.STATIC_DIR, html=True), name="frontend")
