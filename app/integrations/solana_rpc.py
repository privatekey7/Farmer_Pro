from __future__ import annotations
import json
import threading
from dataclasses import dataclass
from pathlib import Path

import httpx

from app.core.solana_address import is_solana_address
from app.integrations.http_client import shared_ssl_context

REQUEST_TIMEOUT: float = 15.0
# Живой прокси подключается < 1 с; мёртвый не должен держать кошелёк 15 с.
CONNECT_TIMEOUT: float = 5.0
SOL_DECIMALS: int = 9
# Токен принадлежит одной из двух программ; старая не видит токены Token-2022.
TOKEN_PROGRAM_IDS = (
    "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA",
    "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb",   # Token-2022
)
SOL_MINT = "So11111111111111111111111111111111111111112"
DEXSCREENER_URL = "https://api.dexscreener.com/tokens/v1/solana"
DEXSCREENER_BATCH = 30
# Цена из пула с меньшей ликвидностью ничего не стоит: мусорный токен с пулом на
# несколько долларов давал кошельку сотни тысяч.
MIN_LIQUIDITY_USD = 1000.0

_TOKENS_FILE = Path(__file__).parent.parent / "data" / "solana_tokens.json"

def _load_known_tokens() -> dict[str, str]:
    try:
        return json.loads(_TOKENS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}

KNOWN_TOKENS: dict[str, str] = _load_known_tokens()


@dataclass
class WalletData:
    sol_balance: float
    sol_usd: float
    tokens: list[dict]
    total_usd: float


# HTTP-клиенты на прокси, общие для всех потоков (httpx.Client потокобезопасен).
# Раньше на каждую проверку кошелька создавалось два клиента, а создание
# клиента — ~0.3–0.85 с синхронной работы (SSL-контексты): под нагрузкой это
# было основным тормозом. Теперь SSL-контекст общий, а соединения к RPC и
# DexScreener переиспользуются (keep-alive) между кошельками.
_CLIENTS_LOCK = threading.Lock()
_CLIENTS: dict[str | None, httpx.Client] = {}


def _json(resp: httpx.Response, service: str):
    """Тело ответа; ошибка — короткой фразой, она видна пользователю в Note."""
    if resp.status_code >= 400:
        raise RuntimeError(f"{service}: HTTP {resp.status_code}")
    return resp.json()


def _client_for(proxy: str | None) -> httpx.Client:
    with _CLIENTS_LOCK:
        client = _CLIENTS.get(proxy)
        if client is None:
            client = _CLIENTS[proxy] = httpx.Client(
                proxy=proxy, timeout=httpx.Timeout(REQUEST_TIMEOUT, connect=CONNECT_TIMEOUT),
                verify=shared_ssl_context(),
            )
        return client


class SolanaClient:
    """Stateless sync Solana client. One instance per wallet check."""

    def __init__(self, rpc_url: str, proxy: str | None = None) -> None:
        self._rpc_url = rpc_url
        self._proxy = proxy

    def get_wallet_data(self, address: str) -> WalletData:
        if not is_solana_address(address):
            # Последний рубеж: ключ или сид-фраза не должны уйти в RPC
            raise ValueError("not a Solana address")
        client = _client_for(self._proxy)
        lamports = self._get_balance(client, address)
        spl_accounts = self._get_token_accounts(client, address)

        spl_accounts = [a for a in spl_accounts if a["uiAmount"]]

        mints = list(dict.fromkeys([SOL_MINT, *(a["mint"] for a in spl_accounts)]))
        prices = self._get_prices(client, mints)
        if lamports and SOL_MINT not in prices:
            raise RuntimeError("DexScreener: no SOL price")

        sol_balance = lamports / (10 ** SOL_DECIMALS)
        sol_price, _ = prices.get(SOL_MINT, (0.0, 0.0))
        sol_usd = sol_balance * sol_price

        tokens: list[dict] = []
        for acc in spl_accounts:
            mint = acc["mint"]
            amount = acc["uiAmount"]
            price, liquidity = prices.get(mint, (0.0, 0.0))
            value = amount * price
            if value > liquidity and mint not in KNOWN_TOKENS:
                # Неизвестный токен дороже всего своего пула: продать по такой цене нельзя
                price = value = 0.0
            symbol = KNOWN_TOKENS.get(mint, mint[:6])
            tokens.append({
                "symbol": symbol,
                "mint": mint,
                "amount": amount,
                "price": price,
                "value": round(value, 2),
            })

        total_usd = sol_usd + sum(t["value"] for t in tokens)
        return WalletData(
            sol_balance=sol_balance,
            sol_usd=round(sol_usd, 2),
            tokens=tokens,
            total_usd=round(total_usd, 2),
        )

    def _get_balance(self, client: httpx.Client, address: str) -> int:
        return self._rpc(client, "getBalance", [address])["value"]

    def _rpc(self, client: httpx.Client, method: str, params: list) -> dict:
        resp = client.post(self._rpc_url, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
        body = _json(resp, "Solana RPC")
        if "result" not in body:
            raise RuntimeError(f"Solana RPC: {(body.get('error') or {}).get('message') or 'empty reply'}")
        return body["result"]

    def _get_token_accounts(self, client: httpx.Client, address: str) -> list[dict]:
        accounts = []
        for program_id in TOKEN_PROGRAM_IDS:
            result = self._rpc(client, "getTokenAccountsByOwner",
                               [address, {"programId": program_id}, {"encoding": "jsonParsed"}])
            for entry in result["value"]:
                info = entry["account"]["data"]["parsed"]["info"]
                ui_amount = info["tokenAmount"]["uiAmount"]
                accounts.append({"mint": info["mint"], "uiAmount": ui_amount or 0.0})
        return accounts

    def _get_prices(self, client: httpx.Client, mints: list[str]) -> dict[str, tuple[float, float]]:
        """{mint: (цена, ликвидность пула в USD)} по самой ликвидной паре."""
        prices: dict[str, tuple[float, float]] = {}
        for i in range(0, len(mints), DEXSCREENER_BATCH):
            batch = mints[i:i + DEXSCREENER_BATCH]
            resp = client.get(f"{DEXSCREENER_URL}/{','.join(batch)}")
            for pair in _json(resp, "DexScreener"):
                mint = pair.get("baseToken", {}).get("address", "")
                try:
                    price = float(pair.get("priceUsd") or 0)
                    liquidity = float((pair.get("liquidity") or {}).get("usd") or 0)
                except (ValueError, TypeError):
                    continue
                if price and liquidity >= MIN_LIQUIDITY_USD and liquidity > prices.get(mint, (0.0, 0.0))[1]:
                    prices[mint] = (price, liquidity)
        return prices
