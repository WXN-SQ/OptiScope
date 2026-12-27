"""Errors shared by the OptiScope core engine."""

from __future__ import annotations

from collections.abc import Mapping
from enum import Enum
from typing import Any


class ErrorCode(str, Enum):
    """Frozen OptiScope error-code strings."""

    ERR_FILE_NOT_FOUND = "ERR_FILE_NOT_FOUND"
    ERR_FILE_EMPTY = "ERR_FILE_EMPTY"
    ERR_INVALID_NUMERIC = "ERR_INVALID_NUMERIC"
    ERR_ODD_SAMPLE_COUNT = "ERR_ODD_SAMPLE_COUNT"
    ERR_SAMPLE_COUNT_MISMATCH = "ERR_SAMPLE_COUNT_MISMATCH"
    ERR_INVALID_CHANNEL_ORDER = "ERR_INVALID_CHANNEL_ORDER"
    ERR_UNSUPPORTED_FORMAT = "ERR_UNSUPPORTED_FORMAT"
    ERR_INSUFFICIENT_SAMPLES = "ERR_INSUFFICIENT_SAMPLES"
    ERR_NO_VISIBLE_CURVES = "ERR_NO_VISIBLE_CURVES"
    ERR_EXPORT_FAILED = "ERR_EXPORT_FAILED"
    ERR_BRIDGE_DISABLED = "ERR_BRIDGE_DISABLED"
    ERR_BRIDGE_NOT_CONNECTED = "ERR_BRIDGE_NOT_CONNECTED"
    ERR_BRIDGE_CONNECT_FAILED = "ERR_BRIDGE_CONNECT_FAILED"
    ERR_BRIDGE_TIMEOUT = "ERR_BRIDGE_TIMEOUT"
    ERR_BRIDGE_PROCESS_EXITED = "ERR_BRIDGE_PROCESS_EXITED"
    ERR_BRIDGE_PROTOCOL_ERROR = "ERR_BRIDGE_PROTOCOL_ERROR"
    ERR_SYMBOL_NOT_FOUND = "ERR_SYMBOL_NOT_FOUND"
    ERR_TYPE_MISMATCH = "ERR_TYPE_MISMATCH"
    ERR_VALUE_OUT_OF_RANGE = "ERR_VALUE_OUT_OF_RANGE"
    ERR_SYMBOL_READ_ONLY = "ERR_SYMBOL_READ_ONLY"
    ERR_WRITE_CONFIRMATION_REQUIRED = "ERR_WRITE_CONFIRMATION_REQUIRED"
    ERR_UPDATE_INVALID_URL = "ERR_UPDATE_INVALID_URL"
    ERR_UPDATE_CHECK_FAILED = "ERR_UPDATE_CHECK_FAILED"
    ERR_UPDATE_MANIFEST_INVALID = "ERR_UPDATE_MANIFEST_INVALID"
    ERR_UPDATE_DOWNLOAD_FAILED = "ERR_UPDATE_DOWNLOAD_FAILED"
    ERR_UPDATE_HASH_MISMATCH = "ERR_UPDATE_HASH_MISMATCH"
    ERR_UPDATE_CANCELLED = "ERR_UPDATE_CANCELLED"
    ERR_UPDATE_LAUNCH_FAILED = "ERR_UPDATE_LAUNCH_FAILED"


class OptiScopeError(Exception):
    """Structured core-engine exception."""

    def __init__(
        self,
        code: ErrorCode | str,
        message: str,
        details: Mapping[str, Any] | None = None,
        recoverable: bool = False,
    ) -> None:
        self.code = code.value if isinstance(code, ErrorCode) else str(code)
        self.message = str(message)
        self.details = dict(details or {})
        self.recoverable = bool(recoverable)
        super().__init__(self.message)

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "details": self.details.copy(),
            "recoverable": self.recoverable,
        }
