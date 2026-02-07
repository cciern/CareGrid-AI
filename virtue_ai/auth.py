from __future__ import annotations

import os
from typing import Optional

from fastapi import HTTPException, Request


class ApiKeyAuth:
    def __init__(self) -> None:
        self.require_api_key = os.getenv("VIRTUE_REQUIRE_API_KEY", "false").strip().lower() == "true"
        self.api_key = os.getenv("VIRTUE_API_KEY")

    def guard(self, request: Request) -> None:
        if not self.require_api_key:
            return
        expected = self.api_key
        if not expected:
            raise HTTPException(status_code=500, detail="API key enforcement enabled but VIRTUE_API_KEY is not set")

        provided = self._extract_api_key(request)
        if provided != expected:
            raise HTTPException(status_code=401, detail="Invalid API key")

    def _extract_api_key(self, request: Request) -> Optional[str]:
        header_key = request.headers.get("x-api-key")
        if header_key:
            return header_key
        auth_header = request.headers.get("authorization")
        if auth_header and auth_header.lower().startswith("bearer "):
            return auth_header.split(" ", 1)[1].strip()
        return None
