"""Hardware bridge interfaces for OptiScope."""

from .base_bridge import (
    BaseTargetBridge,
    BridgeError,
    BridgeStatus,
    SymbolLimitSpec,
    SymbolReadResult,
    SymbolWriteResult,
)
from .factory import create_bridge

__all__ = [
    "BaseTargetBridge",
    "BridgeError",
    "BridgeStatus",
    "SymbolLimitSpec",
    "SymbolReadResult",
    "SymbolWriteResult",
    "create_bridge",
]
