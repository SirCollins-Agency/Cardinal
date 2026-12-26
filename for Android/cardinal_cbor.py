"""Canonical CBOR (RFC 8949 deterministic encoding) for Cardinal's internal data plane.

Cardinal uses deterministic CBOR for trust envelopes, graph events, audit records and portable
``.cardinal-thread`` bundles. JSON stays at the model / MCP / UI edges. This module is pure
standard library so it runs inside Chaquopy and in plain CPython tests.

Deterministic encoding rules implemented (RFC 8949 section 4.2.1):

* shortest possible argument encoding for every major type;
* definite-length strings, arrays and maps only;
* map keys sorted bytewise by their own deterministic encoding;
* floats reduced to the shortest IEEE 754 form that preserves the value; all NaNs are ``f97e00``;
* integers wider than 64 bits use bignum tags 2 / 3 with no leading zero bytes.

The Rust crate ``cardinal-core-rust`` implements the same rules and shares golden vectors.
"""

from __future__ import annotations

import hashlib
import math
import struct
from dataclasses import dataclass
from typing import Any

MAX_DEPTH = 64
MAX_ITEMS = 100_000
VERSION = "cardinal-cbor/1"


class CBORError(ValueError):
    """Malformed input or a value that cannot be represented deterministically."""


@dataclass(frozen=True)
class CBORTag:
    tag: int
    value: Any


class _Undefined:
    _instance: "_Undefined | None" = None

    def __repr__(self) -> str:
        return "undefined"


UNDEFINED = _Undefined()


def _head(major: int, argument: int) -> bytes:
    if argument < 0:
        raise CBORError("negative argument")
    prefix = major << 5
    if argument < 24:
        return bytes((prefix | argument,))
    if argument < 0x100:
        return bytes((prefix | 24, argument))
    if argument < 0x10000:
        return bytes((prefix | 25,)) + argument.to_bytes(2, "big")
    if argument < 0x100000000:
        return bytes((prefix | 26,)) + argument.to_bytes(4, "big")
    if argument < 0x10000000000000000:
        return bytes((prefix | 27,)) + argument.to_bytes(8, "big")
    raise CBORError("argument does not fit in 64 bits")


def _float_bytes(value: float) -> bytes:
    if math.isnan(value):
        return b"\xf9\x7e\x00"
    sign = math.copysign(1.0, value)
    try:
        half = struct.pack(">e", value)
        restored = struct.unpack(">e", half)[0]
        if restored == value and math.copysign(1.0, restored) == sign:
            return b"\xf9" + half
    except OverflowError:
        pass
    try:
        single = struct.pack(">f", value)
    except OverflowError:
        single = None
    if single is not None:
        restored = struct.unpack(">f", single)[0]
        if restored == value and math.copysign(1.0, restored) == sign:
            return b"\xfa" + single
    return b"\xfb" + struct.pack(">d", value)


def _encode(value: Any, depth: int, budget: list[int]) -> bytes:
    if depth > MAX_DEPTH:
        raise CBORError("value nested too deeply")
    budget[0] -= 1
    if budget[0] < 0:
        raise CBORError("value has too many items")
    if value is None:
        return b"\xf6"
    if value is True:
        return b"\xf5"
    if value is False:
        return b"\xf4"
    if value is UNDEFINED:
        return b"\xf7"
    if isinstance(value, int):
        if value >= 0:
            if value < 0x10000000000000000:
                return _head(0, value)
            magnitude = value
            raw = magnitude.to_bytes((magnitude.bit_length() + 7) // 8, "big")
            return _head(6, 2) + _head(2, len(raw)) + raw
        magnitude = -1 - value
        if magnitude < 0x10000000000000000:
            return _head(1, magnitude)
        raw = magnitude.to_bytes((magnitude.bit_length() + 7) // 8, "big")
        return _head(6, 3) + _head(2, len(raw)) + raw
    if isinstance(value, float):
        return _float_bytes(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        raw = bytes(value)
        return _head(2, len(raw)) + raw
    if isinstance(value, str):
        raw = value.encode("utf-8")
        return _head(3, len(raw)) + raw
    if isinstance(value, (list, tuple)):
        out = bytearray(_head(4, len(value)))
        for item in value:
            out += _encode(item, depth + 1, budget)
        return bytes(out)
    if isinstance(value, dict):
        encoded_items: list[tuple[bytes, bytes]] = []
        for key, item in value.items():
            if not isinstance(key, (int, str, bytes, bool, type(None), CBORTag)) and key is not UNDEFINED:
                raise CBORError(f"unsupported map key type: {type(key).__name__}")
            encoded_key = _encode(key, depth + 1, budget)
            encoded_value = _encode(item, depth + 1, budget)
            encoded_items.append((encoded_key, encoded_value))
        encoded_items.sort(key=lambda pair: pair[0])
        for index in range(1, len(encoded_items)):
            if encoded_items[index - 1][0] == encoded_items[index][0]:
                raise CBORError("duplicate map key")
        out = bytearray(_head(5, len(encoded_items)))
        for encoded_key, encoded_value in encoded_items:
            out += encoded_key
            out += encoded_value
        return bytes(out)
    if isinstance(value, CBORTag):
        if not 0 <= value.tag <= 0xFFFFFFFFFFFFFFFF:
            raise CBORError("tag out of range")
        return _head(6, value.tag) + _encode(value.value, depth + 1, budget)
    raise CBORError(f"unsupported type: {type(value).__name__}")


def dumps(value: Any) -> bytes:
    """Encode ``value`` using deterministic CBOR."""
    return _encode(value, 0, [MAX_ITEMS])


def dumps_hex(value: Any) -> str:
    return dumps(value).hex()


def encode_int_key_map(value: Any) -> Any:
    """Recursively convert string dict keys that are decimal integers to int keys.

    Used for the integer-keyed CDDL envelopes; ordinary payloads keep their string keys.
    """
    if isinstance(value, dict):
        converted = {}
        for key, item in value.items():
            new_key: Any = key
            if isinstance(key, str) and key.isdigit() and (key == "0" or not key.startswith("0")):
                new_key = int(key)
            converted[new_key] = encode_int_key_map(item)
        return converted
    if isinstance(value, list):
        return [encode_int_key_map(item) for item in value]
    return value


def decode_int_key_map(value: Any) -> Any:
    """Recursively convert integer map keys to decimal strings for JSON-facing callers."""
    if isinstance(value, dict):
        return {
            (str(key) if isinstance(key, int) else key): decode_int_key_map(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [decode_int_key_map(item) for item in value]
    return value


class _Decoder:
    def __init__(self, data: bytes, *, strict: bool) -> None:
        self.data = data
        self.pos = 0
        self.strict = strict
        self.items = 0

    def _take(self, count: int) -> bytes:
        if count < 0 or self.pos + count > len(self.data):
            raise CBORError("truncated CBOR input")
        chunk = self.data[self.pos:self.pos + count]
        self.pos += count
        return chunk

    def _argument(self, additional: int) -> int:
        if additional < 24:
            return additional
        if additional == 24:
            return self._take(1)[0]
        if additional == 25:
            return int.from_bytes(self._take(2), "big")
        if additional == 26:
            return int.from_bytes(self._take(4), "big")
        if additional == 27:
            return int.from_bytes(self._take(8), "big")
        raise CBORError("indefinite or reserved additional information where an argument is required")

    def _float_argument(self, additional: int) -> float:
        if additional == 25:
            return float(struct.unpack(">e", self._take(2))[0])
        if additional == 26:
            return float(struct.unpack(">f", self._take(4))[0])
        if additional == 27:
            return float(struct.unpack(">d", self._take(8))[0])
        raise CBORError("invalid float width")

    def _chunks(self, major: int) -> bytes:
        parts = []
        while True:
            if self.pos >= len(self.data):
                raise CBORError("unterminated indefinite-length item")
            initial = self.data[self.pos]
            self.pos += 1
            if initial == 0xFF:
                break
            if initial >> 5 != major:
                raise CBORError("indefinite-length string contains another major type")
            additional = initial & 0x1F
            if additional == 31:
                raise CBORError("nested indefinite-length strings are not allowed")
            length = self._argument(additional)
            parts.append(self._take(length))
        return b"".join(parts)

    def _item(self, depth: int) -> Any:
        if depth > MAX_DEPTH:
            raise CBORError("value nested too deeply")
        self.items += 1
        if self.items > MAX_ITEMS:
            raise CBORError("value has too many items")
        initial = self._take(1)[0]
        major = initial >> 5
        additional = initial & 0x1F
        if major == 0:
            return self._argument(additional)
        if major == 1:
            return -1 - self._argument(additional)
        if major == 2:
            if additional == 31:
                return self._chunks(2)
            return self._take(self._argument(additional))
        if major == 3:
            raw = self._chunks(3) if additional == 31 else self._take(self._argument(additional))
            try:
                return raw.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise CBORError("invalid UTF-8 text string") from exc
        if major == 4:
            if additional == 31:
                items = []
                while not self._at_break():
                    items.append(self._item(depth + 1))
                return items
            return [self._item(depth + 1) for _ in range(self._argument(additional))]
        if major == 5:
            output: dict[Any, Any] = {}
            previous_key: bytes | None = None
            if additional == 31:
                while not self._at_break():
                    start = self.pos
                    key = self._item(depth + 1)
                    key_bytes = self.data[start:self.pos]
                    self._insert_map_key(output, key, key_bytes, previous_key, None)
                    previous_key = key_bytes
                    output[key] = self._item(depth + 1)
                return output
            count = self._argument(additional)
            for _ in range(count):
                start = self.pos
                key = self._item(depth + 1)
                key_bytes = self.data[start:self.pos]
                self._insert_map_key(output, key, key_bytes, previous_key, None)
                previous_key = key_bytes
                output[key] = self._item(depth + 1)
            return output
        if major == 6:
            tag = self._argument(additional)
            enclosed = self._item(depth + 1)
            if tag == 2 and isinstance(enclosed, bytes):
                return int.from_bytes(enclosed, "big")
            if tag == 3 and isinstance(enclosed, bytes):
                return -1 - int.from_bytes(enclosed, "big")
            return CBORTag(tag, enclosed)
        if major == 7:
            if additional == 20:
                return False
            if additional == 21:
                return True
            if additional == 22:
                return None
            if additional == 23:
                return UNDEFINED
            if additional in (25, 26, 27):
                return self._float_argument(additional)
            raise CBORError(f"unsupported simple value {additional}")
        raise CBORError("unsupported major type")

    def _insert_map_key(
        self,
        output: dict[Any, Any],
        key: Any,
        key_bytes: bytes,
        previous_key: bytes | None,
        _unused: Any,
    ) -> None:
        try:
            hash(key)
        except TypeError as exc:
            raise CBORError("unhashable map key") from exc
        if key in output:
            raise CBORError("duplicate map key")
        if self.strict and previous_key is not None and key_bytes <= previous_key:
            raise CBORError("map keys are not in deterministic order")
        if isinstance(key, float) and math.isnan(key):
            raise CBORError("NaN map key is not allowed")

    def _at_break(self) -> bool:
        if self.pos >= len(self.data):
            raise CBORError("unterminated indefinite-length item")
        if self.data[self.pos] == 0xFF:
            self.pos += 1
            return True
        return False

    def decode(self) -> Any:
        if not self.data:
            raise CBORError("empty CBOR input")
        value = self._item(0)
        if self.pos != len(self.data):
            raise CBORError("trailing bytes after CBOR item")
        return value


def loads(data: bytes | bytearray | memoryview, *, strict: bool = True) -> Any:
    """Decode one CBOR item. ``strict`` enforces deterministic map order."""
    return _Decoder(bytes(data), strict=strict).decode()


def loads_hex(text: str) -> Any:
    try:
        raw = bytes.fromhex(text)
    except ValueError as exc:
        raise CBORError("invalid hex") from exc
    return loads(raw)


def is_canonical(data: bytes) -> bool:
    """Whether ``data`` is the deterministic encoding of its own value."""
    try:
        value = loads(data, strict=True)
    except CBORError:
        return False
    return dumps(value) == data


def digest(value: Any) -> bytes:
    """SHA-256 of the canonical encoding of ``value``."""
    return hashlib.sha256(dumps(value)).digest()


def digest_hex(value: Any) -> str:
    return digest(value).hex()
