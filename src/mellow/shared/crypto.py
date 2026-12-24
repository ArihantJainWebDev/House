"""Shared crypto constants and helpers for M02 encryption.

This module is in `mellow.shared` so it can be imported by both
adapters (concrete implementations) and domain services (like backup)
without violating the import layer rules.
"""

from __future__ import annotations

import functools
import struct
from typing import Final

MAGIC: Final[bytes] = b"M02-AESGCM\x01"
NONCE_BYTES: Final[int] = 12
TAG_BYTES: Final[int] = 16
MIN_KEY_BYTES: Final[frozenset[int]] = frozenset({16, 24, 32})

# AES S-box. Keeping this table local avoids a runtime crypto dependency in
# offline installations while using the standard AES primitive.
_SBOX: Final[tuple[int, ...]] = (
    0x63, 0x7C, 0x77, 0x7B, 0xF2, 0x6B, 0x6F, 0xC5, 0x30, 0x01, 0x67, 0x2B, 0xFE, 0xD7, 0xAB, 0x76,
    0xCA, 0x82, 0xC9, 0x7D, 0xFA, 0x59, 0x47, 0xF0, 0xAD, 0xD4, 0xA2, 0xAF, 0x9C, 0xA4, 0x72, 0xC0,
    0xB7, 0xFD, 0x93, 0x26, 0x36, 0x3F, 0xF7, 0xCC, 0x34, 0xA5, 0xE5, 0xF1, 0x71, 0xD8, 0x31, 0x15,
    0x04, 0xC7, 0x23, 0xC3, 0x18, 0x96, 0x05, 0x9A, 0x07, 0x12, 0x80, 0xE2, 0xEB, 0x27, 0xB2, 0x75,
    0x09, 0x83, 0x2C, 0x1A, 0x1B, 0x6E, 0x5A, 0xA0, 0x52, 0x3B, 0xD6, 0xB3, 0x29, 0xE3, 0x2F, 0x84,
    0x53, 0xD1, 0x00, 0xED, 0x20, 0xFC, 0xB1, 0x5B, 0x6A, 0xCB, 0xBE, 0x39, 0x4A, 0x4C, 0x58, 0xCF,
    0xD0, 0xEF, 0xAA, 0xFB, 0x43, 0x4D, 0x33, 0x85, 0x45, 0xF9, 0x02, 0x7F, 0x50, 0x3C, 0x9F, 0xA8,
    0x51, 0xA3, 0x40, 0x8F, 0x92, 0x9D, 0x38, 0xF5, 0xBC, 0xB6, 0xDA, 0x21, 0x10, 0xFF, 0xF3, 0xD2,
    0xCD, 0x0C, 0x13, 0xEC, 0x5F, 0x97, 0x44, 0x17, 0xC4, 0xA7, 0x7E, 0x3D, 0x64, 0x5D, 0x19, 0x73,
    0x60, 0x81, 0x4F, 0xDC, 0x22, 0x2A, 0x90, 0x88, 0x46, 0xEE, 0xB8, 0x14, 0xDE, 0x5E, 0x0B, 0xDB,
    0xE0, 0x32, 0x3A, 0x0A, 0x49, 0x06, 0x24, 0x5C, 0xC2, 0xD3, 0xAC, 0x62, 0x91, 0x95, 0xE4, 0x79,
    0xE7, 0xC8, 0x37, 0x6D, 0x8D, 0xD5, 0x4E, 0xA9, 0x6C, 0x56, 0xF4, 0xEA, 0x65, 0x7A, 0xAE, 0x08,
    0xBA, 0x78, 0x25, 0x2E, 0x1C, 0xA6, 0xB4, 0xC6, 0xE8, 0xDD, 0x74, 0x1F, 0x4B, 0xBD, 0x8B, 0x8A,
    0x70, 0x3E, 0xB5, 0x66, 0x48, 0x03, 0xF6, 0x0E, 0x61, 0x35, 0x57, 0xB9, 0x86, 0xC1, 0x1D, 0x9E,
    0xE1, 0xF8, 0x98, 0x11, 0x69, 0xD9, 0x8E, 0x94, 0x9B, 0x1E, 0x87, 0xE9, 0xCE, 0x55, 0x28, 0xDF,
    0x8C, 0xA1, 0x89, 0x0D, 0xBF, 0xE6, 0x42, 0x68, 0x41, 0x99, 0x2D, 0x0F, 0xB0, 0x54, 0xBB, 0x16,
)
_RCON: Final[tuple[int, ...]] = (0, 1, 2, 4, 8, 16, 32, 64, 128, 27, 54, 108, 216, 171, 77)


def _rot_word(word: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    return word[1], word[2], word[3], word[0]


def _sub_word(word: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    return tuple(_SBOX[value] for value in word)  # type: ignore[return-value]


def _round_keys(key: bytes) -> tuple[bytes, ...]:
    words = [tuple(key[index : index + 4]) for index in range(0, len(key), 4)]
    nk = len(words)
    rounds = nk + 6
    for index in range(nk, 4 * (rounds + 1)):
        word = words[index - 1]
        if index % nk == 0:
            word = _sub_word(_rot_word(word))
            word = (word[0] ^ _RCON[index // nk], word[1], word[2], word[3])
        elif nk > 6 and index % nk == 4:
            word = _sub_word(word)
        words.append(tuple(words[index - nk][part] ^ word[part] for part in range(4)))
    return tuple(bytes(sum((list(words[index]) for index in range(offset, offset + 4)), [])) for offset in range(0, len(words), 4))


def _xtime(value: int) -> int:
    return ((value << 1) & 0xFF) ^ (0x1B if value & 0x80 else 0)


def _build_tables() -> tuple[tuple[int, ...], tuple[int, ...], tuple[int, ...], tuple[int, ...]]:
    t0: list[int] = []
    t1: list[int] = []
    t2: list[int] = []
    t3: list[int] = []
    for value in range(256):
        sbox = _SBOX[value]
        doubled = _xtime(sbox)
        tripled = doubled ^ sbox
        t0.append((doubled << 24) | (sbox << 16) | (sbox << 8) | tripled)
        t1.append((tripled << 24) | (doubled << 16) | (sbox << 8) | sbox)
        t2.append((sbox << 24) | (tripled << 16) | (doubled << 8) | sbox)
        t3.append((sbox << 24) | (sbox << 16) | (tripled << 8) | doubled)
    return tuple(t0), tuple(t1), tuple(t2), tuple(t3)


_T0, _T1, _T2, _T3 = _build_tables()


@functools.lru_cache(maxsize=32)
def _round_key_words(keys: tuple[bytes, ...]) -> tuple[tuple[int, int, int, int], ...]:
    return tuple(struct.unpack(">4I", round_key) for round_key in keys)


def _xor(left: bytes, right: bytes) -> bytes:
    return bytes(a ^ b for a, b in zip(left, right))


def _gmul_byte(value: int, factor: int) -> int:
    result = 0
    for _ in range(8):
        if factor & 1:
            result ^= value
        high = value & 0x80
        value = (value << 1) & 0xFF
        if high:
            value ^= 0x1B
        factor >>= 1
    return result


def _aes_block(block: bytes, keys: tuple[bytes, ...]) -> bytes:
    round_keys = _round_key_words(keys)
    w0, w1, w2, w3 = struct.unpack(">4I", block)
    k0, k1, k2, k3 = round_keys[0]
    w0 ^= k0
    w1 ^= k1
    w2 ^= k2
    w3 ^= k3
    t0, t1, t2, t3 = _T0, _T1, _T2, _T3
    sbox = _SBOX
    rounds = len(round_keys) - 1
    for round_number in range(1, rounds):
        k0, k1, k2, k3 = round_keys[round_number]
        n0 = t0[(w0 >> 24) & 255] ^ t1[(w1 >> 16) & 255] ^ t2[(w2 >> 8) & 255] ^ t3[w3 & 255] ^ k0
        n1 = t0[(w1 >> 24) & 255] ^ t1[(w2 >> 16) & 255] ^ t2[(w3 >> 8) & 255] ^ t3[w0 & 255] ^ k1
        n2 = t0[(w2 >> 24) & 255] ^ t1[(w3 >> 16) & 255] ^ t2[(w0 >> 8) & 255] ^ t3[w1 & 255] ^ k2
        n3 = t0[(w3 >> 24) & 255] ^ t1[(w0 >> 16) & 255] ^ t2[(w1 >> 8) & 255] ^ t3[w2 & 255] ^ k3
        w0, w1, w2, w3 = n0, n1, n2, n3
    k0, k1, k2, k3 = round_keys[rounds]
    o0 = (sbox[(w0 >> 24) & 255] << 24) | (sbox[(w1 >> 16) & 255] << 16) | (sbox[(w2 >> 8) & 255] << 8) | sbox[w3 & 255]
    o1 = (sbox[(w1 >> 24) & 255] << 24) | (sbox[(w2 >> 16) & 255] << 16) | (sbox[(w3 >> 8) & 255] << 8) | sbox[w0 & 255]
    o2 = (sbox[(w2 >> 24) & 255] << 24) | (sbox[(w3 >> 16) & 255] << 16) | (sbox[(w0 >> 8) & 255] << 8) | sbox[w1 & 255]
    o3 = (sbox[(w3 >> 24) & 255] << 24) | (sbox[(w0 >> 16) & 255] << 16) | (sbox[(w1 >> 8) & 255] << 8) | sbox[w2 & 255]
    return struct.pack(">4I", o0 ^ k0, o1 ^ k1, o2 ^ k2, o3 ^ k3)


def _inc32(counter: bytes) -> bytes:
    return counter[:12] + ((int.from_bytes(counter[12:], "big") + 1) & 0xFFFFFFFF).to_bytes(4, "big")


def _gcm_multiply(left: bytes, right: bytes) -> bytes:
    x = int.from_bytes(left, "big")
    y = int.from_bytes(right, "big")
    result = 0
    reduction = 0xE1000000000000000000000000000000
    for _ in range(128):
        if x & (1 << 127):
            result ^= y
        y = (y >> 1) ^ (reduction if y & 1 else 0)
        x = (x << 1) & ((1 << 128) - 1)
    return result.to_bytes(16, "big")


def _pad16(value: bytes) -> bytes:
    return value + b"\0" * ((16 - len(value) % 16) % 16)


def _ghash(hash_subkey: bytes, associated_data: bytes, ciphertext: bytes) -> bytes:
    result = b"\0" * 16
    blocks = _pad16(associated_data) + _pad16(ciphertext)
    blocks += (len(associated_data) * 8).to_bytes(8, "big") + (len(ciphertext) * 8).to_bytes(8, "big")
    for offset in range(0, len(blocks), 16):
        result = _gcm_multiply(_xor(result, blocks[offset : offset + 16]), hash_subkey)
    return result


def _gctr(keys: tuple[bytes, ...], counter: bytes, data: bytes) -> bytes:
    result = bytearray()
    current = counter
    for offset in range(0, len(data), 16):
        block = data[offset : offset + 16]
        result.extend(_xor(block, _aes_block(current, keys)[: len(block)]))
        current = _inc32(current)
    return bytes(result)


def _encrypt_gcm(key: bytes, nonce: bytes, plaintext: bytes, associated_data: bytes) -> tuple[bytes, bytes]:
    keys = _round_keys(key)
    hash_subkey = _aes_block(b"\0" * 16, keys)
    initial_counter = nonce + b"\0\0\0\1"
    ciphertext = _gctr(keys, _inc32(initial_counter), plaintext)
    tag = _xor(_aes_block(initial_counter, keys), _ghash(hash_subkey, associated_data, ciphertext))
    return ciphertext, tag


def _decrypt_gcm(key: bytes, nonce: bytes, ciphertext: bytes, tag: bytes, associated_data: bytes) -> bytes:
    keys = _round_keys(key)
    hash_subkey = _aes_block(b"\0" * 16, keys)
    initial_counter = nonce + b"\0\0\0\1"
    expected = _xor(_aes_block(initial_counter, keys), _ghash(hash_subkey, associated_data, ciphertext))
    if not expected == tag:
        raise ValueError("authentication failed")
    return _gctr(keys, _inc32(initial_counter), ciphertext)


def associated_data(record_id: str, version_id: str, schema_version: int) -> bytes:
    """Return an unambiguous, stable binding for one encrypted content value."""
    if not isinstance(record_id, str) or not record_id or any(char in record_id for char in "\x00\r\n"):
        raise ValueError("record_id must be safe text")
    if not isinstance(version_id, str) or not version_id or any(char in version_id for char in "\x00\r\n"):
        raise ValueError("version_id must be safe text")
    if not isinstance(schema_version, int) or isinstance(schema_version, bool) or schema_version < 1:
        raise ValueError("schema_version must be positive integer")
    fields = (record_id.encode("utf-8"), version_id.encode("utf-8"), str(schema_version).encode("ascii"))
    return b"M02-associated-data\0" + b"".join(struct.pack(">I", len(field)) + field for field in fields)


__all__ = [
    "MAGIC",
    "NONCE_BYTES",
    "TAG_BYTES",
    "MIN_KEY_BYTES",
    "_encrypt_gcm",
    "_decrypt_gcm",
    "associated_data",
]
