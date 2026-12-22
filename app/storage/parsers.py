from __future__ import annotations
from ipaddress import IPv4Address, IPv6Address
import logging
from pathlib import Path
import re
from urllib.parse import unquote
from app.core.models import ProxyConfig
from app.core.exceptions import ParseError
from app.core.solana_address import is_solana_address

logger = logging.getLogger(__name__)
_SCHEME = re.compile(r"^([a-z][a-z\d+.-]*)://", re.IGNORECASE | re.ASCII)
_SUPPORTED_SCHEMES = {"http", "https", "socks5", "socks5h"}
_ENDPOINT = r"(\[[^\]]+\]|[^:\s@]+)\s*:\s*([0-9]{1,5})"
_HOST_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", re.IGNORECASE | re.ASCII)


def parse_lines(filepath: str) -> list[str]:
    """Читает файл, удаляет пустые строки и комментарии (#)."""
    path = Path(filepath)
    if not path.exists():
        raise FileNotFoundError(f"File not found: {filepath}")
    lines = []
    # utf-8-sig: «Блокнот» ставит в начало файла BOM, с ним терялась первая строка
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            lines.append(line)
    return lines


def parse_proxies(filepath: str) -> tuple[list[ProxyConfig], int]:
    proxies = []
    rejected = 0
    for number, line in enumerate(Path(filepath).read_text(encoding="utf-8-sig").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            proxies.append(_parse_proxy_line(line))
        except ParseError as e:
            rejected += 1
            logger.warning("Skipping proxy on line %d: %s", number, e)
    return proxies, rejected


def _parse_endpoint(value: str) -> tuple[str, int] | None:
    match = re.fullmatch(_ENDPOINT, value.strip())
    if not match:
        return None
    host, port_text = match.groups()
    port = int(port_text)
    if not 1 <= port <= 65535:
        return None
    try:
        if host.startswith("[") and host.endswith("]") and "%" not in host:
            return str(IPv6Address(host[1:-1])), port
        if "." in host and re.fullmatch(r"[0-9.]+", host):
            return str(IPv4Address(host)), port
        hostname = host.encode("idna").decode("ascii").lower()
    except ValueError:
        return None
    name = hostname.removesuffix(".")
    if len(name) <= 253 and all(_HOST_LABEL.fullmatch(label) for label in name.split(".")):
        return hostname, port
    return None


def _parse_credentials(value: str, escaped: bool) -> tuple[str, str] | None:
    user, separator, password = value.partition(":")
    user, password = user.strip(), password.strip()
    if escaped:
        try:
            user, password = unquote(user, errors="strict"), unquote(password, errors="strict")
        except UnicodeDecodeError:
            return None
    if separator and user and password and user.isprintable() and password.isprintable():
        return user, password
    return None


def _parse_proxy_line(line: str) -> ProxyConfig:
    scheme = _SCHEME.match(line)
    protocol = scheme[1].lower() if scheme else "http"
    if protocol == "socks4" or protocol == "socks4a":
        raise ParseError("SOCKS4 is not supported; use SOCKS5 or an HTTP proxy")
    if protocol not in _SUPPORTED_SCHEMES:
        raise ParseError("unsupported proxy scheme")
    value = line[scheme.end():].strip() if scheme else line
    endpoint = _parse_endpoint(value)
    if endpoint:
        return ProxyConfig(*endpoint, protocol=protocol)

    candidates: list[ProxyConfig] = []

    def add(endpoint_text: str, credential_text: str, escaped: bool = False) -> None:
        address = _parse_endpoint(endpoint_text)
        credentials = _parse_credentials(credential_text, escaped)
        if address and credentials:
            candidate = ProxyConfig(*address, *credentials, protocol=protocol)
            if candidate not in candidates:
                candidates.append(candidate)

    before, at, after = value.rpartition("@")
    if at:
        add(after, before, escaped=scheme is not None)
        before, _, after = value.partition("@")
        add(before, after, escaped=scheme is not None)

    if not candidates:
        prefix = re.match(_ENDPOINT + r"\s*:", value)
        if prefix:
            add(value[:prefix.end() - 1], value[prefix.end():])
        suffix = re.search(r":\s*" + _ENDPOINT + r"$", value)
        if suffix:
            add(value[suffix.start() + 1:], value[:suffix.start()])

    if len(candidates) == 1:
        return candidates[0]
    if len(candidates) > 1:
        qualified = [p for p in candidates if "." in p.host or ":" in p.host]
        if len(qualified) == 1:
            return qualified[0]
        raise ParseError("ambiguous proxy address; use user:password@host:port")
    raise ParseError("invalid proxy address or credentials (port must be 1–65535)")


def parse_wallets(filepath: str) -> list[dict]:
    """
    Определяет тип каждого кошелька:
    - private_key: 64 hex символа (0x добавляется, если его нет)
    - mnemonic: 12 или 24 слова
    - address: 0x + 40 hex символа
    """
    result = []
    for line in parse_lines(filepath):
        if re.fullmatch(r"[0-9a-fA-F]{64}", line):
            line = "0x" + line
        result.append({"raw": line, "type": _detect_wallet_type(line)})
    return result


def parse_solana_addresses(filepath: str) -> tuple[list[str], int]:
    """(адреса, сколько строк пропущено). Пропущенная строка может быть ключом,
    поэтому её текст никуда не выводится."""
    lines = parse_lines(filepath)
    addresses = [line for line in lines if is_solana_address(line)]
    return addresses, len(lines) - len(addresses)


def _detect_wallet_type(value: str) -> str:
    import re
    if re.fullmatch(r"0x[0-9a-fA-F]{64}", value):
        return "private_key"
    if re.fullmatch(r"0x[0-9a-fA-F]{40}", value):
        return "address"
    word_count = len(value.split())
    if word_count in (12, 24):
        return "mnemonic"
    return "unknown"
