from __future__ import annotations

import json
import logging
import os
import threading
import urllib.request
from typing import Optional

logger = logging.getLogger("cfd_bot")


class TelegramNotifier:
    """Non-blocking Telegram Bot API push notifier (sendMessage only; zero polling conflicts)."""

    def __init__(
        self,
        bot_token: Optional[str] = None,
        chat_id: Optional[str] = None,
        enabled: bool = True,
        timeout_seconds: float = 6.0,
    ) -> None:
        self._token = (bot_token or "").strip()
        self._chat_id = (chat_id or "").strip()
        self._enabled = bool(enabled)
        self._timeout = float(timeout_seconds)

    @property
    def is_configured(self) -> bool:
        return self._enabled and bool(self._token) and bool(self._chat_id)

    @classmethod
    def from_env(cls) -> "TelegramNotifier":
        raw_enabled = (os.getenv("TELEGRAM_ALERTS_ENABLED", "true") or "true").strip().lower()
        enabled = raw_enabled in {"1", "true", "yes", "on"}
        return cls(
            bot_token=os.getenv("TELEGRAM_BOT_TOKEN"),
            chat_id=os.getenv("TELEGRAM_CHAT_ID"),
            enabled=enabled,
        )

    def notify(self, title: str, message: str) -> None:
        if not self.is_configured:
            return
        text = f"*{title}*\n{message}" if title else message
        thread = threading.Thread(target=self._send_sync, args=(text,), daemon=True)
        thread.start()

    def _send_sync(self, text: str) -> None:
        url = f"https://api.telegram.org/bot{self._token}/sendMessage"
        payload = json.dumps(
            {
                "chat_id": self._chat_id,
                "text": text,
                "parse_mode": "Markdown",
                "disable_web_page_preview": True,
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self._timeout) as resp:
                resp.read()
        except Exception as exc:
            logger.warning("[Telegram] Failed to send alert: %s", exc)
