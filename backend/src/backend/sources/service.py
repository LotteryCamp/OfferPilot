"""Internal HTTP service that renders public sources for the API."""

from __future__ import annotations

import logging
import os
import secrets

import uvicorn
from fastapi import FastAPI, Header
from fastapi.responses import JSONResponse

from .reader import PublicSourceRequest, SourceReadError, read_public_source

logger = logging.getLogger(__name__)

_TOKEN = os.environ.get("OFFERPILOT_SOURCE_READER_TOKEN", "")
_HOST = os.environ.get("OFFERPILOT_SOURCE_READER_HOST", "0.0.0.0")
_PORT = int(os.environ.get("OFFERPILOT_SOURCE_READER_PORT", "8100"))

app = FastAPI(title="OfferPilot Source Reader", version="0.1.0")


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/read")
def read(
    body: PublicSourceRequest,
    x_offerpilot_reader_token: str = Header(default=""),
) -> JSONResponse:
    if _TOKEN and not secrets.compare_digest(x_offerpilot_reader_token, _TOKEN):
        return JSONResponse(
            status_code=401,
            content={
                "error": "source_read_failed",
                "code": "reader_unauthorized",
                "message": "来源读取服务鉴权失败",
                "retryable": False,
            },
        )
    try:
        result = read_public_source(body)
    except SourceReadError as error:
        return JSONResponse(
            status_code=_status_for(error),
            content=error.as_dict(),
        )
    except Exception:
        logger.exception("source reader failed")
        return JSONResponse(
            status_code=500,
            content={
                "error": "source_read_failed",
                "code": "reader_error",
                "message": "来源读取服务内部错误",
                "retryable": True,
            },
        )
    return JSONResponse(status_code=200, content=result.model_dump(mode="json"))


def _status_for(error: SourceReadError) -> int:
    upstream = error.code in {
        "network_error",
        "incomplete_response",
        "reader_unavailable",
        "reader_busy",
    } or (error.code == "http_error" and error.retryable)
    return 502 if upstream else 422


def main() -> None:
    uvicorn.run(app, host=_HOST, port=_PORT, log_level="info")


if __name__ == "__main__":
    main()
