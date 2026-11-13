"""Do not echo private inputs in validation errors or cache quality evidence."""

from __future__ import annotations

from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute


class QualityRoute(APIRoute):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        responses = dict(kwargs.get("responses") or {})
        responses[422] = {
            "description": "Private validation rejection; input values are never echoed.",
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "properties": {"detail": {"type": "string"}, "code": {"type": "string"}},
                        "required": ["detail"],
                    }
                }
            },
        }
        kwargs["responses"] = responses
        super().__init__(*args, **kwargs)

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def guarded(request: Request) -> Response:
            try:
                response = await handler(request)
            except HTTPException as exc:
                exc.headers = dict(exc.headers or {}) | {"Cache-Control": "no-store", "Vary": "Authorization"}
                raise
            except RequestValidationError:
                response = JSONResponse({"detail": "invalid quality request"}, status_code=422)
            response.headers["Cache-Control"] = "no-store"
            response.headers["Vary"] = "Authorization"
            return response

        return guarded
