# app/integrations/balance_verifier.py
"""
Проверенный баланс EVM-кошелька через Rabby API.

Как ведёт себя Rabby (замеры 20.12.2026, 40 кошельков × 3–4 выборки через
разные прокси):
  * /v1/user/cache_token_list — состав токенов стабилен (0 расхождений из 160
    выборок), но путь режется глобальным лимитом: 429
    ``{"message": "Path rate limit exceeded"}`` даже при одном запросе в 3 с.
    Повтор через ~1 с проходит (rabby_client повторяет сам).
  * /v1/user/total_balance — чужие суммы у 15 из 40 кошельков (агрегат $0.66 →
    $250 950 у одного адреса). Не используется вовсе.
  * /v1/user/complex_protocol_list и complex_app_list — состав меняется от
    запроса к запросу у 25 и 22 из 40 кошельков (разовые чужие позиции на
    $33k и т.п.). App-позиции берутся только из нативных API.

Итог кошелька =
  токены: объединение двух независимых выборок cache_token_list (разные
          прокси); каждый токен ≥ ONCHAIN_MIN_USD подтверждён on-chain
          (eth_getBalance / balanceOf), количество берётся из сети;
+ EVM DeFi: позиция есть в двух независимых списках протоколов с близкой
          суммой; крупные дополнительно подтверждены /v1/user/protocol через
          третий прокси и активностью кошелька в сети (nonce > 0);
+ Hyperliquid / Lighter / Polymarket: только их собственные API.

Статус OK — всё перечисленное получено и проверено; UNVERIFIED — итог
посчитан, но часть источников не ответила или не подтвердилась (причина в
error, сумма — только подтверждённая часть); ERROR — не получено ни одного
списка токенов.
"""
from __future__ import annotations

import logging
import random
import threading
import time
from collections.abc import Callable
from typing import Any

from app.core import diskcache
from app.core.parallel import Memo, run_parallel, unwrap
from app.integrations.http_pool import ProxyDead
from app.integrations.proxy_utils import ProxyRotator
from app.integrations.rabby_client import RabbyClient

logger = logging.getLogger(__name__)

MIN_VALUE_DISPLAY = 0.01

# On-chain проверка: токены ≥ ONCHAIN_MIN_USD подтверждаются в сети.
ONCHAIN_MIN_USD = 0.5
ONCHAIN_AMOUNT_TOL = 0.01  # 1%

# Выборка токенов «чужая», если on-chain проверка сняла больше
# max(TAINT_ABS_USD, TAINT_REL × её стоимость) — нужна замена.
TAINT_ABS_USD = 5.0
TAINT_REL = 0.10

TOKEN_SAMPLES = 2           # независимых выборок токенов (разные прокси)
EXTRA_SAMPLES_MAX = 2       # замены «чужих» выборок
PROXY_ATTEMPTS = 4          # прокси на один источник, прежде чем сдаться

# DeFi: позиции дешевле PROTOCOL_MIN_USD не учитываются (пыль/скам-фермы);
# дороже PROTOCOL_CONFIRM_MIN_USD — подтверждаются /v1/user/protocol.
PROTOCOL_MIN_USD = 0.10
PROTOCOL_CONFIRM_MIN_USD = 1.0
PROTOCOL_CONFIRM_MAX = 8
PROTOCOL_LISTS_MAX = 6      # списков протоколов на кошелёк (замена чужих, голосование)
POSITION_TOL_ABS = 1.0
POSITION_TOL_REL = 0.05

PROXY_COOLDOWN_SEC = 20     # прокси после сетевой ошибки/антибота
WALLET_DEADLINE_SEC = 90

# Нативные API app-chain: ключ → (подпись, сеть в таблице).
APPCHAIN_LABELS = {
    "hyperliquid": ("Hyperliquid", "hyperliquid"),
    "lighter": ("Lighter", "lighter"),
    "polymarket": ("Polymarket", "matic"),
}

_CHAINS_CACHE = "rabby_chains.json"
_CHAINS_TTL = 24 * 3600
_CHAIN_MEMO = Memo()


class OnchainCheckFailed(RuntimeError):
    """Токен нельзя подтвердить on-chain (нет RPC сети)."""


class SourceFailed(RuntimeError):
    """Источник не ответил ни через один из прокси."""


# ---------------------------------------------------------------- сети Rabby

def _chain_map(client: Any) -> dict[str, dict[str, Any]]:
    """rabby chain id → {"evm": community_id, "native": native_token_id}.

    Кэш на процесс (singleflight) и на диске на сутки.
    """
    return _CHAIN_MEMO.get("chains", lambda: _load_chain_map(client))


def _load_chain_map(client: Any) -> dict[str, dict[str, Any]]:
    chains = diskcache.load(_CHAINS_CACHE, ttl=_CHAINS_TTL)
    fresh = not isinstance(chains, list) or not chains
    if fresh:
        chains = client.get_chain_list()
    m: dict[str, dict[str, Any]] = {}
    for c in chains or []:
        try:
            m[str(c["id"])] = {"evm": int(c["community_id"]), "native": str(c.get("native_token_id") or c["id"])}
        except (KeyError, TypeError, ValueError):
            continue
    if not m:
        raise RuntimeError("пустой список сетей Rabby")
    if fresh:
        diskcache.save(_CHAINS_CACHE, [{"id": k, "community_id": v["evm"], "native_token_id": v["native"]}
                                       for k, v in m.items()])
    return m


# ---------------------------------------------------------------- helpers

def _token_ok(t: dict) -> bool:
    return bool(t.get("is_verified", True) and not t.get("is_scam", False)
                and not t.get("is_suspicious", False) and t.get("is_core", True)
                and t.get("is_wallet", True))


def _token_value(t: dict) -> float:
    try:
        return float(t.get("price") or 0) * float(t.get("amount") or 0)
    except (TypeError, ValueError):
        return 0.0


def _token_key(t: dict) -> tuple[str, str]:
    """Идентификатор токена: (сеть, адрес контракта или символ)."""
    return str(t.get("chain") or ""), str(t.get("id") or t.get("symbol") or "").lower()


def _is_native_asset(token: dict) -> bool:
    """Нативные активы: id == ключ сети (не hex), контракт пустой/нулевой."""
    token_id = str(token.get("id", "") or "").lower()
    contract = str(token.get("contract_address", "") or "").lower()
    if contract and contract != "0x0000000000000000000000000000000000000000":
        return False
    return not token_id.startswith("0x")


def _close(a: float, b: float, abs_tol: float = POSITION_TOL_ABS, rel_tol: float = POSITION_TOL_REL) -> bool:
    return abs(a - b) <= max(abs_tol, rel_tol * max(abs(a), abs(b)))


def _safe_position_value(item: dict) -> float:
    """Стоимость EVM-позиции: min(net_usd_value, пересчёт по asset_token_list
    без скама). Пустой/скамовый asset_token_list → 0."""
    api_value = max(0.0, float((item.get("stats") or {}).get("net_usd_value") or 0))
    recalc = sum(_token_value(t) for t in item.get("asset_token_list") or []
                 if t.get("is_verified", True) and not t.get("is_scam", False))
    if recalc <= 0.0:
        return 0.0
    return min(api_value, recalc)


def _item_chain(item: dict) -> str:
    """Сеть позиции по её токенам; '' для app-chain (Hyperliquid, Lighter, …)."""
    detail = item.get("detail") or {}
    for tk in (detail.get("supply_token_list") or []) + (item.get("asset_token_list") or []):
        if tk.get("chain"):
            return str(tk["chain"])
    return ""


def _positions(protocols: list[dict]) -> dict[tuple[str, str], dict[str, Any]]:
    """EVM-позиции списка протоколов: (protocol_id, сеть) → {name, value}."""
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for proto in protocols or []:
        if not isinstance(proto, dict):
            continue
        pid = str(proto.get("id") or "")
        for item in proto.get("portfolio_item_list") or []:
            ch = _item_chain(item)
            value = _safe_position_value(item)
            if not ch or value <= 0:
                continue
            row = out.setdefault((pid, ch), {"name": proto.get("name") or pid, "value": 0.0})
            row["value"] += value
    return out


def _build_tokens_data(tokens: list[dict]) -> list[dict]:
    """Из токенов Rabby строит tokens_data для таблицы/экспорта."""
    out = []
    for t in tokens:
        value = round(_token_value(t), 2)
        if value < MIN_VALUE_DISPLAY:
            continue
        out.append({"symbol": t.get("symbol", "?"), "chain": t.get("chain", "?"),
                    "amount": t.get("amount", 0), "price": t.get("price", 0), "value": value})
    out.sort(key=lambda x: x["value"], reverse=True)
    return out


def _short_error(e: BaseException) -> str:
    response = getattr(e, "response", None)
    if response is not None and getattr(response, "status_code", None):
        return f"HTTP {response.status_code}"
    text = str(e).strip()
    return (text[:80] if text else type(e).__name__)


# ---------------------------------------------------------------- on-chain

def _onchain_verify_token(token: dict, address: str, chain_map: dict[str, dict[str, Any]],
                          proxy: str | None = None) -> float:
    """Количество токена по данным сети. Бросает OnchainCheckFailed. Тесты подменяют."""
    from app.integrations import onchain

    chain = str(token.get("chain") or "")
    info = chain_map.get(chain)
    if not info:
        raise OnchainCheckFailed(f"сеть {chain!r} не сопоставлена с EVM chain id")
    token_id = str(token.get("id") or "")
    is_native = token_id == chain or token_id == info["native"] or not token_id.startswith("0x")
    try:
        decimals = int(token.get("decimals") or 18)
    except (TypeError, ValueError):
        decimals = 18
    try:
        return onchain.token_amount(info["evm"], token_id, address, decimals, is_native, proxy)
    except onchain.OnchainUnavailable as e:
        raise OnchainCheckFailed(str(e)) from e


def _chain_active(address: str, chain: str, chain_map: dict[str, dict[str, Any]],
                  proxy: str | None) -> bool | None:
    """Отправлял ли адрес транзакции в сети (nonce > 0). None — RPC недоступен."""
    from app.integrations import onchain

    evm = (chain_map.get(chain) or {}).get("evm")
    if not evm:
        return None
    try:
        nonce = onchain._hex_to_int(onchain.call(evm, "eth_getTransactionCount", [address.lower(), "latest"], proxy))
    except Exception:  # noqa: BLE001
        return None
    return nonce > 0


# ---------------------------------------------------------------- прокси

class _Proxies:
    """Выдача прокси кошельку: разные выборки — через разные IP."""

    def __init__(self, rotator: ProxyRotator, stop: Callable[[], bool], deadline: float):
        self._rotator = rotator
        self._stop = stop
        self._deadline = deadline
        self._lock = threading.Lock()
        self._used: set[str] = set()

    def take(self) -> str | None:
        with self._lock:
            proxy = self._rotator.next(self._used, allow_cooldown_fallback=False)
            if proxy is None:  # все уже использованы — по кругу, кроме мёртвых
                proxy = self._rotator.next(allow_cooldown_fallback=True)
            if proxy is None:
                return None
            url = proxy.to_url()
            self._used.add(url)
            return url

    def fail(self, url: str, error: BaseException) -> None:
        if isinstance(error, ProxyDead):
            self._rotator.cooldown(url, float("inf"))
        else:
            self._rotator.cooldown(url, PROXY_COOLDOWN_SEC)

    def call(self, fn: Callable[[str], Any], attempts: int = PROXY_ATTEMPTS) -> tuple[Any, str]:
        """fn(proxy) с переходом на следующий прокси при сбое."""
        last: BaseException | None = None
        for _ in range(attempts):
            if self._stop() or time.monotonic() >= self._deadline:
                break
            url = self.take()
            if url is None:
                break
            try:
                return fn(url), url
            except Exception as e:  # noqa: BLE001
                last = e
                self.fail(url, e)
                logger.debug("source failed via %s: %s", url.split("@")[-1], str(e)[:120])
                time.sleep(0.2 + random.random() * 0.3)
        raise SourceFailed(_short_error(last) if last else "нет доступных прокси")


# ---------------------------------------------------------------- кошелёк

def _verify_tokens(tokens: list[dict], address: str, chain_map: dict[str, dict[str, Any]],
                   proxy_for: Callable[[], str | None], memo: Memo) -> dict[tuple[str, str], Any]:
    """On-chain количества токенов ≥ ONCHAIN_MIN_USD: ключ → amount | OnchainCheckFailed."""
    todo = {_token_key(t): t for t in tokens if _token_value(t) >= ONCHAIN_MIN_USD}
    res = run_parallel({
        key: (lambda t=t, key=key: memo.get(("onchain",) + key,
                                            lambda: _onchain_verify_token(t, address, chain_map, proxy_for())))
        for key, t in todo.items()
    })
    return res


def _sample_rejected_usd(sample: list[dict], onchain: dict[tuple[str, str], Any]) -> float:
    """Стоимость токенов выборки, которых в сети нет вовсе (баланс 0).

    Расхождение количества — не признак чужого списка: так выглядит и
    устаревший кэш Rabby после перевода; количество всё равно берётся из сети.
    """
    rejected = 0.0
    for t in sample:
        got = onchain.get(_token_key(t))
        if got is None or isinstance(got, BaseException) or got > 0:
            continue
        rejected += _token_value(t)
    return rejected


def _is_tainted(sample: list[dict], onchain: dict[tuple[str, str], Any]) -> bool:
    total = sum(_token_value(t) for t in sample)
    return _sample_rejected_usd(sample, onchain) > max(TAINT_ABS_USD, TAINT_REL * total)


def _merge_tokens(samples: list[list[dict]], onchain: dict[tuple[str, str], Any],
                  notes: list[str], problems: list[str]) -> list[dict]:
    """Объединение выборок токенов с поправкой количеств по данным сети."""
    seen: dict[tuple[str, str], dict] = {}
    count: dict[tuple[str, str], int] = {}
    for sample in samples:
        for t in sample:
            key = _token_key(t)
            count[key] = count.get(key, 0) + 1
            seen.setdefault(key, t)
    out: list[dict] = []
    for key, t in seen.items():
        label = f"{t.get('symbol', '?')}@{t.get('chain', '?')}"
        got = onchain.get(key)
        if got is None:  # мелочь < ONCHAIN_MIN_USD: принимается как есть
            out.append(t)
            continue
        if isinstance(got, BaseException):
            # Сеть не ответила: две независимые выборки Rabby с одинаковым
            # количеством — достаточно (список токенов Rabby стабилен).
            if count[key] >= 2:
                out.append(t)
                notes.append(f"{label}: RPC сети недоступен, количество подтверждено двумя выборками Rabby")
            else:
                problems.append(f"{label} ${_token_value(t):.2f} не проверен (RPC сети недоступен)")
            continue
        amount = float(t.get("amount") or 0)
        if got <= 0:
            notes.append(f"{label} ${_token_value(t):.2f}: в сети 0 — фантомный токен отброшен")
            continue
        if abs(got - amount) > ONCHAIN_AMOUNT_TOL * max(abs(amount), abs(got)):
            t = {**t, "amount": got}
            notes.append(f"{label}: количество {amount:.6g} → {got:.6g} по данным сети")
        out.append(t)
    return out


def _votes(lists: list[list[dict]]) -> dict[tuple[str, str], list[float]]:
    out: dict[tuple[str, str], list[float]] = {}
    for p in (_positions(lst) for lst in lists):
        for key, row in p.items():
            if row["value"] >= PROTOCOL_MIN_USD:
                out.setdefault(key, []).append(row["value"])
    return out


def _agreed_value(values: list[float]) -> float | None:
    """Меньшая из двух близких сумм или None, если согласных пар нет."""
    pairs = [min(a, b) for i, a in enumerate(values) for b in values[i + 1:] if _close(a, b)]
    return min(pairs) if pairs else None


def _undecided(lists: list[list[dict]]) -> bool:
    """Есть позиция, которую видели, но без пары согласных голосов."""
    return any(_agreed_value(v) is None for v in _votes(lists).values())


class _DefiCheck:
    """EVM DeFi-позиции с перекрёстной проверкой.

    Rabby подменяет список протоколов ЦЕЛИКОМ, причём чужой список «залипает»
    на адресе: два одновременных запроса через разные прокси могут вернуть
    один и тот же чужой список. Поэтому:
      * позиция принимается, если она есть в двух списках с близкой суммой;
      * список, где хоть одна позиция опровергнута (кошелёк не делал
        транзакций в её сети или отдельный /v1/user/protocol дал другую
        сумму), признаётся чужим целиком и заменяется новым;
      * позиции ≥ PROTOCOL_CONFIRM_MIN_USD подтверждаются /v1/user/protocol.
    """

    def __init__(self, address: str, proxies: _Proxies, chain_map: dict[str, dict[str, Any]],
                 memo: Memo, notes: list[str], problems: list[str], stopped: Callable[[], bool]):
        self.address = address
        self.proxies = proxies
        self.chain_map = chain_map
        self.memo = memo
        self.notes = notes
        self.problems = problems
        self.stopped = stopped
        self.fetched = 0

    def fetch_list(self) -> list[dict] | None:
        if self.fetched >= PROTOCOL_LISTS_MAX or self.stopped():
            return None
        self.fetched += 1
        try:
            return self.proxies.call(
                lambda px: RabbyClient(proxy=px).get_complex_protocol_list(self.address))[0]
        except SourceFailed as e:
            self.problems.append(f"список DeFi-протоколов Rabby недоступен ({e})")
            return None

    def active(self, chain: str) -> bool | None:
        return self.memo.get(("nonce", chain), lambda: _chain_active(
            self.address, chain, self.chain_map, self.proxies.take()))

    def protocol(self, pid: str) -> Any:
        def load() -> Any:
            return self.proxies.call(lambda px: RabbyClient(proxy=px).get_protocol(self.address, pid))[0]
        try:
            return self.memo.get(("protocol", pid), load)
        except SourceFailed as e:
            return e

    def run(self, lists: list[list[dict]]) -> list[dict]:
        self.fetched = len(lists)
        good = list(lists)
        refuted: dict[tuple[str, str], str] = {}
        while True:
            while (len(good) < 2 or _undecided(good)) and (more := self.fetch_list()) is not None:
                good.append(more)
            if len(good) < 2:
                if good and _positions(good[0]):
                    self.problems.append("DeFi-позиции не подтверждены вторым списком Rabby")
                return []
            per_list = [_positions(lst) for lst in good]
            chains = sorted({ch for p in per_list for (_, ch), row in p.items() if row["value"] >= PROTOCOL_MIN_USD})
            active = run_parallel({ch: (lambda ch=ch: self.active(ch)) for ch in chains})
            votes = _votes(good)
            big = sorted((k for k, v in votes.items()
                          if (_agreed_value(v) or 0.0) >= PROTOCOL_CONFIRM_MIN_USD and active.get(k[1]) is not False),
                         key=lambda k: -(_agreed_value(votes[k]) or 0.0))[:PROTOCOL_CONFIRM_MAX]
            answers = run_parallel({pid: (lambda pid=pid: self.protocol(pid)) for pid in sorted({k[0] for k in big})})

            # Крупная позиция в сети, где кошелёк не делал транзакций, — признак
            # чужого списка. Мелочь там же просто не учитывается (ниже).
            for (pid, ch), values in votes.items():
                if active.get(ch) is False and max(values) >= PROTOCOL_CONFIRM_MIN_USD:
                    refuted[(pid, ch)] = "кошелёк не делал транзакций в этой сети"
            for key in big:
                pid, ch = key
                proto = answers[pid]
                if isinstance(proto, BaseException):
                    continue
                got = sum(_safe_position_value(it) for it in (proto or {}).get("portfolio_item_list") or []
                          if _item_chain(it) == ch)
                if not _close(got, _agreed_value(votes[key]) or 0.0):
                    refuted[key] = f"отдельный запрос протокола дал ${got:.2f}"

            # Список с опровергнутой позицией — чужой целиком.
            foreign = [i for i, p in enumerate(per_list) if any(k in refuted for k in p)]
            if not foreign:
                break
            for i in reversed(foreign):
                good.pop(i)
            if self.fetched >= PROTOCOL_LISTS_MAX and len(good) < 2:
                self.problems.append("Rabby отдал чужие списки DeFi-протоколов во всех выборках")
                return []

        for key, reason in sorted(refuted.items()):
            self.notes.append(f"DeFi {key[0]} ({key[1]}) отброшена: {reason}")
        out = []
        per_list = [_positions(lst) for lst in good]
        for key, values in _votes(good).items():
            value = _agreed_value(values)
            name = next(p[key]["name"] for p in per_list if key in p)
            if self.active(key[1]) is False:
                continue
            if value is None:
                if max(values) >= PROTOCOL_CONFIRM_MIN_USD:
                    self.notes.append(f"{name} ({key[1]}): позиция не повторилась в других списках Rabby — отброшена")
                continue
            if value >= PROTOCOL_CONFIRM_MIN_USD:
                proto = self.protocol(key[0])
                if isinstance(proto, BaseException):
                    self.problems.append(f"{name} ({key[1]}) не подтверждена: {_short_error(proto)}")
                    continue
                got = sum(_safe_position_value(it) for it in (proto or {}).get("portfolio_item_list") or []
                          if _item_chain(it) == key[1])
                value = min(value, got)
            if round(value, 2) >= MIN_VALUE_DISPLAY:
                out.append({"name": name, "chain": key[1], "value": round(value, 2)})
        out.sort(key=lambda p: p["value"], reverse=True)
        return out


def _appchain_sources() -> dict[str, Callable[[str, str | None], dict]]:
    from app.integrations import hyperliquid_client, lighter_client, polymarket_client

    return {"hyperliquid": hyperliquid_client.get_positions,
            "lighter": lighter_client.get_positions,
            "polymarket": polymarket_client.get_positions}


def _error_result(address: str, err_msg: str) -> dict[str, Any]:
    return {"address": address, "status": "ERROR", "error": err_msg, "notes": [], "snapshots": 0}


def check_wallet(address: str, rotator: ProxyRotator, stop_event: threading.Event | None = None,
                 with_positions: bool = True, *, timeout: float | None = None) -> dict[str, Any]:
    """Проверенный баланс кошелька (схема — в docstring модуля).

    Возвращает dict: status (OK / UNVERIFIED / ERROR), error, total_usd,
    tokens_usd, protocols_usd, native_usd, tokens (сырые токены Rabby с
    количеством из сети), tokens_data, protocols_data, notes, snapshots.
    with_positions=False — только токены (для сборщика токенов).
    """
    if rotator.is_empty():
        return _error_result(address, "Нет доступных прокси")
    deadline = time.monotonic() + (timeout or WALLET_DEADLINE_SEC)

    def stopped() -> bool:
        return stop_event is not None and stop_event.is_set()

    proxies = _Proxies(rotator, stopped, deadline)
    memo = Memo()
    notes: list[str] = []
    problems: list[str] = []

    def sample(px: str) -> dict[str, Any]:
        """Одна выборка через один прокси: токены (+ список протоколов)."""
        client = RabbyClient(proxy=px)
        calls: dict[str, Callable[[], Any]] = {"tokens": lambda: client.get_cache_token_list(address)}
        if with_positions:
            calls["protocols"] = lambda: client.get_complex_protocol_list(address)
        r = run_parallel(calls)
        return {"tokens": [t for t in unwrap(r["tokens"]) if _token_ok(t)],
                "protocols": r.get("protocols")}

    jobs: dict[Any, Callable[[], Any]] = {
        ("sample", i): (lambda: proxies.call(sample)) for i in range(TOKEN_SAMPLES)
    }
    if with_positions:
        for name, fn in _appchain_sources().items():
            jobs[("app", name)] = (lambda fn=fn: proxies.call(lambda px: fn(address, px))[0])
    first = run_parallel(jobs)
    if stopped():
        return _error_result(address, "Stopped")

    samples = [unwrap(v)[0] for k, v in first.items() if k[0] == "sample" and not isinstance(v, BaseException)]
    if not samples:
        err = next(v for k, v in first.items() if k[0] == "sample")
        return _error_result(address, f"Rabby не ответил: {_short_error(err)}")

    try:
        chain_map = _chain_map(RabbyClient(proxy=proxies.take() or ""))
    except Exception as e:  # noqa: BLE001
        chain_map = {}
        problems.append(f"список сетей Rabby недоступен ({_short_error(e)})")

    # Токены: объединение выборок, каждый ≥ ONCHAIN_MIN_USD — проверка в сети.
    token_lists = [s["tokens"] for s in samples]
    onchain = _verify_tokens([t for lst in token_lists for t in lst], address, chain_map, proxies.take, memo)
    extra = 0
    while extra < EXTRA_SAMPLES_MAX and not stopped():
        clean = [lst for lst in token_lists if not _is_tainted(lst, onchain)]
        if len(clean) >= TOKEN_SAMPLES:
            break
        extra += 1
        try:
            more = proxies.call(sample)[0]
        except SourceFailed:
            break
        samples.append(more)
        token_lists.append(more["tokens"])
        onchain.update(_verify_tokens(more["tokens"], address, chain_map, proxies.take, memo))
    tainted = sum(1 for lst in token_lists if _is_tainted(lst, onchain))
    clean_lists = [lst for lst in token_lists if not _is_tainted(lst, onchain)]
    if tainted:
        notes.append(f"Rabby отдал чужой список токенов в {tainted} из {len(token_lists)} выборок — отброшен")
    if len(clean_lists) < TOKEN_SAMPLES:
        problems.append("список токенов подтверждён одной выборкой Rabby вместо двух" if clean_lists
                        else "все выборки токенов Rabby чужие")
    tokens = _merge_tokens(clean_lists or token_lists, onchain, notes, problems)
    tokens_usd = sum(_token_value(t) for t in tokens)

    protocols_data: list[dict] = []
    if with_positions:
        lists = [s["protocols"] for s in samples if not isinstance(s.get("protocols"), BaseException)]
        protocols_data = _DefiCheck(address, proxies, chain_map, memo, notes, problems, stopped).run(lists)
        for name, (label, chain) in APPCHAIN_LABELS.items():
            if ("app", name) not in first:
                continue
            got = first[("app", name)]
            if isinstance(got, BaseException):
                problems.append(f"{label} не ответил ({_short_error(got)})")
                continue
            value = float((got or {}).get("total_usd") or 0.0)
            if round(value, 2) >= MIN_VALUE_DISPLAY:
                protocols_data.append({"name": label, "chain": chain, "value": round(value, 2)})
        protocols_data.sort(key=lambda p: p["value"], reverse=True)

    protocols_usd = sum(p["value"] for p in protocols_data)
    status = "OK" if not problems else "UNVERIFIED"
    result = {
        "address": address,
        "status": status,
        "error": "; ".join(problems),
        "total_usd": tokens_usd + protocols_usd,
        "tokens_usd": tokens_usd,
        "protocols_usd": protocols_usd,
        "native_usd": sum(_token_value(t) for t in tokens if _is_native_asset(t)),
        "tokens": tokens,
        "tokens_data": _build_tokens_data(tokens),
        "protocols_data": protocols_data,
        "notes": notes,
        "snapshots": len(samples),
        "corroborated": status == "OK",
    }
    for n in notes:
        logger.info("[%s] %s", address[:10], n)
    return result
