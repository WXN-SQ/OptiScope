"""Keep frozen MCP startup from importing Qt through PyInstaller's Qt hook."""

import sys

if "--mcp" in sys.argv[1:]:
    try:
        from _pyi_rth_utils import qt as _qt_rth_utils
    except ImportError:
        _qt_rth_utils = None

    if _qt_rth_utils is not None and hasattr(_qt_rth_utils, "create_embedded_qt_conf"):

        def _skip_embedded_qt_conf(qt_bindings: str, prefix_path: str) -> None:
            del qt_bindings, prefix_path

        _qt_rth_utils.create_embedded_qt_conf = _skip_embedded_qt_conf
