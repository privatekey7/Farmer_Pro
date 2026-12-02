from __future__ import annotations
import asyncio
import time
from app.core.models import ProxyConfig
from app.integrations.http_client import build_client

PIXELSCAN_URL = "https://212133867.extension.pixelscan.net/"
# Оригинальный URL содержит фрагмент (#212133867), который HTTP-клиенты
# отбрасывают согласно RFC 3986.
TIMEOUT = 8.0         # на фазу (connect / read); живые прокси отвечают за ~2.5 с
TOTAL_TIMEOUT = 10.0  # на весь запрос: мёртвый прокси не держит проверку дольше

PIXELSCAN_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:145.0) Gecko/20100101 Firefox/145.0",
    "Accept": "*/*",
    "Accept-Language": "ru-RU,ru;q=0.8,en-US;q=0.5,en;q=0.3",
    "Accept-Encoding": "gzip, deflate, br, zstd",
    "Connection": "keep-alive",
}


async def check_quality(proxy: ProxyConfig) -> dict:
    """
    GET pixelscan.net через прокси.
    Возвращает качество и задержку; если Pixelscan не отдал данные,
    качество остаётся unknown, но подключение через прокси состоялось.
    Бросает исключение при недоступности прокси.
    """
    async with build_client(proxy, timeout=TIMEOUT) as client:
        # Замер — только сам запрос через прокси, без создания клиента.
        t0 = time.monotonic()
        resp = await asyncio.wait_for(
            client.get(PIXELSCAN_URL, headers=PIXELSCAN_HEADERS), TOTAL_TIMEOUT
        )
        latency_ms = round((time.monotonic() - t0) * 1000)
        if not resp.is_success:
            return {"quality": "unknown", "latency_ms": latency_ms, "detail": f"Pixelscan HTTP {resp.status_code}"}
        try:
            data = resp.json()
            quality = data.get("quality", "unknown")
        except Exception:
            quality = "unknown"
    return {"quality": quality, "latency_ms": latency_ms}
