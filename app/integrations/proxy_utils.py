from __future__ import annotations
from math import inf
import threading
import time
from typing import AbstractSet

import httpx

from app.core.models import ProxyConfig

PROXY_CHECK_URL = "https://api.relay.link/"
PROXY_CHECK_TIMEOUT = 8.0


def is_proxy_alive(proxy_url: str, timeout: float = PROXY_CHECK_TIMEOUT) -> bool:
    """Работает ли прокси: любой HTTP-ответ через него = жив.

    Мёртвый — 407 / не подключается / таймаут: такой прокси не годится для
    отправки транзакций, где обрыв хуже отказа.
    """
    from app.integrations.http_client import shared_ssl_context

    try:
        with httpx.Client(proxy=proxy_url, timeout=timeout, verify=shared_ssl_context()) as client:
            client.get(PROXY_CHECK_URL)
        return True
    except Exception:
        return False


class ProxyRotator:
    """Round-robin ротатор прокси. Thread-safe. Возвращает None если список пустой.

    ``cooldown(url, seconds)`` временно исключает прокси из выдачи (429/таймаут,
    ``inf`` — исключает до конца прогона). Если все доступные прокси на паузе,
    выдаётся тот, что освободится раньше остальных.
    """

    def __init__(self, proxies: list[ProxyConfig]) -> None:
        self._proxies = proxies
        self._index = 0
        self._lock = threading.Lock()
        self._cooldown_until: dict[str, float] = {}
        self._rejected: dict[str, str] = {}

    def next(self, exclude: AbstractSet[str] = frozenset(), *,
             allow_cooldown_fallback: bool = True) -> ProxyConfig | None:
        if not self._proxies:
            return None
        with self._lock:
            now = time.monotonic()
            for _ in range(len(self._proxies)):
                proxy = self._proxies[self._index % len(self._proxies)]
                self._index += 1
                url = proxy.to_url()
                if url not in exclude and self._cooldown_until.get(url, 0.0) <= now:
                    return proxy
            if not allow_cooldown_fallback:
                return None
            return min(
                (p for p in self._proxies if p.to_url() not in exclude and self._cooldown_until.get(p.to_url(), 0.0) < inf),
                key=lambda p: self._cooldown_until.get(p.to_url(), 0.0),
                default=None,
            )

    def cooldown(self, proxy_url: str, seconds: float) -> None:
        with self._lock:
            until = time.monotonic() + seconds
            self._cooldown_until[proxy_url] = max(self._cooldown_until.get(proxy_url, 0.0), until)

    def is_empty(self) -> bool:
        with self._lock:
            return all(self._cooldown_until.get(p.to_url(), 0.0) == inf for p in self._proxies)

    def reject(self, proxy_url: str, reason: str) -> None:
        with self._lock:
            self._cooldown_until[proxy_url] = inf
            self._rejected[proxy_url] = reason

    def rejection_reason(self) -> str | None:
        with self._lock:
            reasons = {self._rejected.get(p.to_url()) for p in self._proxies}
            return next(iter(reasons)) if len(reasons) == 1 else None

    def cooldown_remaining(self, exclude: AbstractSet[str]) -> float:
        with self._lock:
            earliest = min((self._cooldown_until.get(p.to_url(), 0.0)
                            for p in self._proxies if p.to_url() not in exclude), default=inf)
            return max(0.0, earliest - time.monotonic())

    def __len__(self) -> int:
        return len(self._proxies)
