"""Проверка адреса Solana до того, как строка из файла уйдёт в сеть."""
from __future__ import annotations

_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
_DIGITS = {char: value for value, char in enumerate(_ALPHABET)}
_ADDRESS_BYTES = 32


def is_solana_address(value: str) -> bool:
    """True — base58, который декодируется ровно в 32 байта.

    Приватный ключ Solana — тоже base58, но на 64 байта; сид-фразы и ключи EVM
    содержат символы вне алфавита или дают другую длину.
    """
    if not 32 <= len(value) <= 44:
        return False
    number = 0
    for char in value:
        digit = _DIGITS.get(char)
        if digit is None:
            return False
        number = number * 58 + digit
    leading_zeros = len(value) - len(value.lstrip("1"))
    return leading_zeros + (number.bit_length() + 7) // 8 == _ADDRESS_BYTES
