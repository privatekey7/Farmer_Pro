# app/integrations/rabby_client.py
from __future__ import annotations

import random
import threading
import time
from typing import Any

from app.integrations import http_pool
from app.integrations.api_signer import RABBY_SIGN_PREFIX, sign_request

API_BASE = "https://api.rabby.io"

# Начальный x-api-key из HAR веб-версии Rabby; сервер ротирует через x-set-api-key.
API_KEY_INIT = "7cee6f31-6611-4821-beb8-6ca9e29ed965"

# Время ВЫДАЧИ init-ключа (из HAR расширения). x-api-time должен нести именно
# его, а не время запроса: во всех запросах сессии клиента значение одинаково
# и на ~23 млн секунд старше x-api-ts.
API_KEY_INIT_TIME = 1762656362

# Версия клиента Rabby, под которую записан HAR расширения.
CLIENT_VERSION = "0.94.2"

REQUEST_TIMEOUT = 15.0  # ответ cache_token_list у «заспамленных» кошельков — 150+ КБ

# 429 {"message": "Path rate limit exceeded"} — глобальный лимит пути на
# стороне Rabby (замер 20.12.2026: не зависит ни от IP, ни от ключа, бывает
# даже при одном запросе в 3 с). Повтор через ~1 с с того же прокси проходит
# в 97% случаев за 1–3 попытки. Фейковый 429 анти-бота (пустое тело) не
# повторяется: его лечат заголовки, а не пауза.
PATH_LIMIT_RETRIES = 7
PATH_LIMIT_BASE_SEC = 0.6
PATH_LIMIT_MAX_SEC = 3.0

# Общий на процесс магазин ключа: клиент создаётся на каждую выборку, но при
# ротации сервером ключ терять нельзя — иначе новые клиенты снова начнут с
# init-ключа. Все клиенты продолжают с последнего выданного ключа; время
# выдачи ротированного ключа — момент ротации.
_KEY_LOCK = threading.Lock()
_KEY_STATE: dict[str, object] = {"key": API_KEY_INIT, "time": API_KEY_INIT_TIME}


def _current_key() -> tuple[str, int]:
    with _KEY_LOCK:
        return _KEY_STATE["key"], _KEY_STATE["time"]  # type: ignore[index,return-value]


def _rotate_key(new_key: str) -> int:
    """Обновляет общий ключ; возвращает время выдачи действующего ключа."""
    with _KEY_LOCK:
        if new_key and new_key != _KEY_STATE["key"]:
            _KEY_STATE["key"] = new_key
            _KEY_STATE["time"] = int(time.time())
        return _KEY_STATE["time"]  # type: ignore[return-value]


def _is_core_token(token: dict) -> bool:
    """Фильтр скама/не-core — паритет с is_all=false у /v1/user/token_list."""
    return (
        token.get("is_verified", True)
        and not token.get("is_scam", False)
        and token.get("is_core", True)
    )


def _is_path_limit(resp: Any) -> bool:
    """429 от глобального лимита пути (а не от анти-бота с пустым телом)."""
    try:
        return b"rate limit" in (resp.content or b"").lower()
    except Exception:  # noqa: BLE001
        return False


class RabbyClient:
    """Клиент Rabby API (api.rabby.io). Прокси обязателен.

    Отдаёт ответы эндпоинтов как есть. ВНИМАНИЕ: с 11.09.2026 часть ответов
    Rabby — ЧУЖИЕ данные (агрегат, списки протоколов); проверка — в
    ``balance_verifier``.

    Заголовки идентификации должны ТОЧНО повторять клиент Rabby (сверено с
    HAR браузерного расширения): подписные заголовки — в нижнем регистре,
    ``x-api-time`` — время выдачи ключа, поверх impersonate-фингерпринта
    досылаются браузерные заголовки. Анти-бот API на любое отклонение
    отвечает фейковым 429 с пустым телом при верной подписи (разбор инцидента
    — docs/incident-429-antibot.md в DeBankChecker).

    HTTP идёт через общий пул keep-alive сессий (``http_pool``): клиент
    дешёвый, создаётся на каждую выборку. Здесь повторяется только 429
    «Path rate limit exceeded»; остальные сбои повторяет верификатор через
    другой прокси.
    """

    def __init__(self, proxy: str) -> None:
        if not proxy:
            raise ValueError("Прокси обязателен для Rabby API")
        self._proxy = proxy
        self._api_key, self._key_time = _current_key()

    def _build_headers(self, params: dict, method: str, path: str) -> dict:
        # Состав и кейсинг — строго по HAR расширения Rabby: отклонение
        # карается фейковым 429 с пустым телом.
        sign = sign_request(params, method, path, prefix=RABBY_SIGN_PREFIX)
        return {
            "accept": "application/json, text/plain, */*",
            "accept-language": "ru,ru-RU;q=0.9,en-US;q=0.8,en;q=0.7",
            "dnt": "1",
            "priority": "u=1, i",
            "sec-fetch-dest": "empty",
            "sec-fetch-mode": "cors",
            "sec-fetch-site": "none",
            "sec-fetch-storage-access": "active",
            "x-api-key": self._api_key,
            "x-api-time": str(self._key_time),
            "x-api-ts": str(sign["ts"]),
            "x-api-nonce": sign["nonce"],
            "x-api-ver": sign["version"],
            "x-api-sign": sign["signature"],
            "x-client": "Rabby",
            "x-version": CLIENT_VERSION,
        }

    def _get(self, path: str, params: dict | None = None) -> Any:
        params = params or {}
        for attempt in range(PATH_LIMIT_RETRIES + 1):
            # Подпись (nonce, ts) — новая на каждую попытку.
            headers = self._build_headers(params, "GET", path)
            resp = http_pool.get(
                API_BASE + path,
                self._proxy,
                params=params,
                headers=headers,
                timeout=REQUEST_TIMEOUT,
            )

            # Ротация ключа читается ДО raise_for_status: сервер может выдать
            # новый ключ и вместе с ошибкой (429/403).
            new_key = resp.headers.get("x-set-api-key")
            if new_key and new_key != self._api_key:
                self._key_time = _rotate_key(new_key)
                self._api_key = new_key

            if resp.status_code == 429 and _is_path_limit(resp) and attempt < PATH_LIMIT_RETRIES:
                time.sleep(min(PATH_LIMIT_MAX_SEC, PATH_LIMIT_BASE_SEC * (attempt + 1)) * (0.7 + 0.6 * random.random()))
                continue
            break

        resp.raise_for_status()

        data = resp.json()
        if isinstance(data, dict) and "data" in data and set(data.keys()) <= {"data", "error_code"}:
            return data["data"]
        return data

    def get_cache_token_list(self, address: str) -> list:
        """Токены кошелька по ВСЕМ сетям одним запросом (серверный кэш).

        Расширение Rabby само грузит токены этим эндпоинтом; серийный
        ``/v1/user/token_list`` (по запросу на сеть) — самый строгий пункт
        проверки анти-бота. Ответ отфильтрован от скама/не-core, чтобы состав
        не зависел от того, каким путём получена выборка (кэш или фолбэк).
        """
        result = self._get("/v1/user/cache_token_list", {"id": address.lower()})
        if not isinstance(result, list):
            return []
        return [t for t in result if isinstance(t, dict) and _is_core_token(t)]

    def get_complex_protocol_list(self, address: str) -> list:
        """EVM DeFi-протоколы с позициями по всем сетям (стейкинг, LP, lending…).

        ``complex_app_list`` отдаёт только app-позиции (Hyperliquid и т.п.);
        EVM-протоколы (TitanX, Aave, Pancake…) расширение Rabby грузит этим
        эндпоинтом. Формат элементов тот же (DeBank).
        """
        result = self._get("/v1/user/complex_protocol_list", {"id": address.lower()})
        return result if isinstance(result, list) else []

    def get_protocol(self, address: str, protocol_id: str) -> dict:
        """Позиции адреса в одном протоколе (``portfolio_item_list``).

        Независимый запрос для подтверждения позиций из
        ``complex_protocol_list``: тот отдаёт части ответов чужой портфель.
        """
        result = self._get("/v1/user/protocol", {"id": address.lower(), "protocol_id": protocol_id})
        return result if isinstance(result, dict) else {}

    def get_chain_list(self) -> list:
        """Сети Rabby: ``id`` (строковый), ``community_id`` (EVM chain id), ``native_token_id``."""
        result = self._get("/v1/chain/list")
        return result if isinstance(result, list) else []
