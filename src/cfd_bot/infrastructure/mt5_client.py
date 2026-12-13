from __future__ import annotations

import os
from typing import Any, Optional

try:
    import MetaTrader5 as _native_mt5  # type: ignore[import-not-found]
except ImportError:
    _native_mt5 = None


# Standard MetaTrader 5 timeframe constants so Linux containers can import
# without requiring the Windows-only MetaTrader5 wheel at module load time.
MT5_TIMEFRAME_MAP: dict[str, int] = {
    "M1": getattr(_native_mt5, "TIMEFRAME_M1", 1),
    "M2": getattr(_native_mt5, "TIMEFRAME_M2", 2),
    "M3": getattr(_native_mt5, "TIMEFRAME_M3", 3),
    "M4": getattr(_native_mt5, "TIMEFRAME_M4", 4),
    "M5": getattr(_native_mt5, "TIMEFRAME_M5", 5),
    "M6": getattr(_native_mt5, "TIMEFRAME_M6", 6),
    "M10": getattr(_native_mt5, "TIMEFRAME_M10", 10),
    "M12": getattr(_native_mt5, "TIMEFRAME_M12", 12),
    "M15": getattr(_native_mt5, "TIMEFRAME_M15", 15),
    "M20": getattr(_native_mt5, "TIMEFRAME_M20", 20),
    "M30": getattr(_native_mt5, "TIMEFRAME_M30", 30),
    "H1": getattr(_native_mt5, "TIMEFRAME_H1", 16385),
    "H2": getattr(_native_mt5, "TIMEFRAME_H2", 16386),
    "H3": getattr(_native_mt5, "TIMEFRAME_H3", 16387),
    "H4": getattr(_native_mt5, "TIMEFRAME_H4", 16388),
    "H6": getattr(_native_mt5, "TIMEFRAME_H6", 16390),
    "H8": getattr(_native_mt5, "TIMEFRAME_H8", 16392),
    "H12": getattr(_native_mt5, "TIMEFRAME_H12", 16396),
    "D1": getattr(_native_mt5, "TIMEFRAME_D1", 16408),
    "W1": getattr(_native_mt5, "TIMEFRAME_W1", 32769),
    "MN1": getattr(_native_mt5, "TIMEFRAME_MN1", 49153),
}


class _MT5ClientProxy:
    """
    Transparent proxy selecting native Windows `MetaTrader5` or Linux `mt5linux` RPC.

    Set `MT5_RPC_HOST` (and optional `MT5_RPC_PORT`, default 8001) when running in a
    Linux Docker container talking to an MT5-on-Wine RPC container.
    """

    def __init__(self) -> None:
        self._rpc_host: Optional[str] = None
        self._rpc_port: int = 8001
        self._rpc_client: Any = None

    def configure_rpc(self, host: Optional[str], port: int = 8001) -> None:
        clean_host = host.strip() if isinstance(host, str) and host.strip() else None
        clean_port = int(port or 8001)
        if clean_host != self._rpc_host or clean_port != self._rpc_port:
            self._rpc_host = clean_host
            self._rpc_port = clean_port
            self._rpc_client = None

    def _resolve_backend(self) -> Any:
        host = self._rpc_host or (os.getenv("MT5_RPC_HOST") or "").strip() or None
        port = self._rpc_port if self._rpc_host else int(os.getenv("MT5_RPC_PORT", "8001") or "8001")
        if host:
            if self._rpc_client is None:
                try:
                    from mt5linux import MetaTrader5 as MT5LinuxClient  # type: ignore[import-not-found]
                except ImportError as exc:
                    raise RuntimeError(
                        "MT5_RPC_HOST is set but `mt5linux` is not installed. Run `pip install mt5linux`."
                    ) from exc
                self._rpc_client = MT5LinuxClient(host=host, port=port)
            return self._rpc_client

        if _native_mt5 is None:
            raise RuntimeError(
                "Native `MetaTrader5` package is unavailable on this OS. "
                "Set `MT5_RPC_HOST` and install `mt5linux` to connect over RPC."
            )
        return _native_mt5

    def __getattr__(self, name: str) -> Any:
        return getattr(self._resolve_backend(), name)


mt5_client = _MT5ClientProxy()
