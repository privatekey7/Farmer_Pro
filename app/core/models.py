from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable
from urllib.parse import quote


class ResultStatus(Enum):
    OK = "ok"
    ERROR = "error"
    SKIP = "skip"
    UNVERIFIED = "unverified"  # выборки не сошлись — значение не подтверждено


@dataclass
class ProxyConfig:
    host: str
    port: int
    user: str | None = None
    password: str | None = None
    protocol: str = "http"

    def to_url(self) -> str:
        """Возвращает прокси URL для httpx."""
        host = f"[{self.host}]" if ":" in self.host else self.host
        if self.user is not None and self.password is not None:
            auth = f"{quote(self.user, safe='')}:{quote(self.password, safe='')}"
            return f"{self.protocol}://{auth}@{host}:{self.port}"
        return f"{self.protocol}://{host}:{self.port}"


@dataclass
class RunContext:
    items: list[str]
    proxies: list[ProxyConfig]
    rpc_urls: list[str]
    concurrency: int
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class ColumnDef:
    """Defines how a column is displayed in ResultsTable."""
    key: str                          # key in result.data (or "item"/"status")
    label: str = ""                   # human-readable header; falls back to key
    fmt: str = ""                     # Python format string, e.g. "${:.2f}", "{:.0f} ms"
    width: int = 0                    # hint width in px (0 = stretch)
    sort_type: str = "text"           # "text" | "numeric"
    visible: bool = True              # False = only in export, hidden from table
    align: str = "center"             # "left" | "center" | "right"
    optional: bool = False            # True = скрыта, пока ни в одной строке нет значения
    # Короткий вид ячейки из всей строки; полное значение остаётся в подсказке,
    # поиске, копировании и экспорте.
    view: Callable[[dict[str, Any]], str] | None = None

    def __post_init__(self) -> None:
        if not self.label:
            self.label = self.key


@dataclass
class Result:
    item: str
    status: ResultStatus
    data: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    order: int | None = None          # позиция во входном файле; None = по мере поступления
