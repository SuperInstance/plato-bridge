"""Bridge — Telegram/Discord/fleet messaging bridges.
Part of the PLATO framework."""
from .bridge import (
    BridgeMessage,
    MessageDirection,
    Platform,
    PlatformBridge,
    PlatformConnection,
    TransformRule,
)
__version__ = "0.1.0"
__all__ = [
    "BridgeMessage",
    "MessageDirection",
    "Platform",
    "PlatformBridge",
    "PlatformConnection",
    "TransformRule",
]
