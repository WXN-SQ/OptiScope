"""Parser and analyzer registries."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from core.errors import ErrorCode, OptiScopeError

if TYPE_CHECKING:
    from core.analyzers.base import BaseAnalyzer
    from core.parsers.base import BaseParser

_PARSERS: dict[str, type[BaseParser]] = {}
_ANALYZERS: dict[str, type[BaseAnalyzer]] = {}


def register_parser(name: str) -> Callable[[type[BaseParser]], type[BaseParser]]:
    def decorator(parser_type: type[BaseParser]) -> type[BaseParser]:
        from core.parsers.base import BaseParser

        if not issubclass(parser_type, BaseParser):
            raise TypeError("registered parser must inherit BaseParser")
        _PARSERS[name] = parser_type
        return parser_type

    return decorator


def register_analyzer(name: str) -> Callable[[type[BaseAnalyzer]], type[BaseAnalyzer]]:
    def decorator(analyzer_type: type[BaseAnalyzer]) -> type[BaseAnalyzer]:
        from core.analyzers.base import BaseAnalyzer

        if not issubclass(analyzer_type, BaseAnalyzer):
            raise TypeError("registered analyzer must inherit BaseAnalyzer")
        _ANALYZERS[name] = analyzer_type
        return analyzer_type

    return decorator


def get_parser(name: str) -> BaseParser:
    try:
        return _PARSERS[name]()
    except KeyError as exc:
        raise OptiScopeError(
            ErrorCode.ERR_UNSUPPORTED_FORMAT,
            f"Parser is not registered: {name}",
            {"parser_name": name},
        ) from exc


def get_analyzer(name: str) -> BaseAnalyzer:
    try:
        return _ANALYZERS[name]()
    except KeyError as exc:
        raise OptiScopeError(
            ErrorCode.ERR_UNSUPPORTED_FORMAT,
            f"Analyzer is not registered: {name}",
            {"analyzer_name": name},
        ) from exc


def list_parsers() -> list[str]:
    return sorted(_PARSERS)


def list_analyzers() -> list[str]:
    return sorted(_ANALYZERS)
