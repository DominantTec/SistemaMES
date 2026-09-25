"""Conversão entre registradores Modbus (words de 16 bits / bits) e valores de engenharia.

Função pura, sem I/O — é a parte que mais precisa de teste.
"""
from __future__ import annotations

import struct

from .models import DataType, TagConfig, WordOrder

_DEFAULT_DECIMALS = 6


class CodecError(ValueError):
    pass


def _combine32(regs: list[int], order: WordOrder) -> int:
    lo, hi = (regs[0], regs[1]) if order == WordOrder.low_first else (regs[1], regs[0])
    return ((hi & 0xFFFF) << 16) | (lo & 0xFFFF)


def _split32(raw: int, order: WordOrder) -> list[int]:
    lo, hi = raw & 0xFFFF, (raw >> 16) & 0xFFFF
    return [lo, hi] if order == WordOrder.low_first else [hi, lo]


def decode(tag: TagConfig, raw: list[int] | list[bool]) -> bool | int | float | str:
    """`raw` já vem fatiado com exatamente `tag.words` itens."""
    dt = tag.datatype

    if dt == DataType.bool:
        return bool(raw[0])

    if dt == DataType.string:
        data = b"".join(struct.pack(">H", int(w) & 0xFFFF) for w in raw)
        return data.split(b"\x00", 1)[0].decode("ascii", "replace").rstrip()

    if dt == DataType.u16:
        number: int | float = int(raw[0]) & 0xFFFF
    elif dt == DataType.i16:
        number = struct.unpack(">h", struct.pack(">H", int(raw[0]) & 0xFFFF))[0]
    else:
        word32 = _combine32([int(w) for w in raw], tag.word_order)
        if dt == DataType.u32:
            number = word32
        elif dt == DataType.i32:
            number = struct.unpack(">i", struct.pack(">I", word32))[0]
        else:  # f32
            number = struct.unpack(">f", struct.pack(">I", word32))[0]
            if number != number or number in (float("inf"), float("-inf")):
                raise CodecError("f32 inválido (NaN/Inf)")

    if tag.scale == 1.0 and tag.offset == 0.0:
        scaled = number
    else:
        scaled = number * tag.scale + tag.offset

    if isinstance(scaled, float):
        return round(scaled, tag.decimals if tag.decimals is not None else _DEFAULT_DECIMALS)
    return scaled


def encode(tag: TagConfig, value: bool | int | float | str) -> list[int] | bool:
    """Valor de engenharia → o que vai no fio (lista de words, ou bool para coil)."""
    dt = tag.datatype

    if tag.is_bit:
        return _to_bool(value)

    if dt == DataType.bool:
        return [1 if _to_bool(value) else 0]

    if dt == DataType.string:
        if not isinstance(value, str):
            raise CodecError("esta tag espera texto")
        data = value.encode("ascii", "replace")[: tag.words * 2]
        data = data + b"\x00" * (tag.words * 2 - len(data))
        return [(data[i] << 8) | data[i + 1] for i in range(0, len(data), 2)]

    if isinstance(value, (bool, str)):
        raise CodecError("esta tag espera número")
    bruto = (float(value) - tag.offset) / tag.scale

    if dt == DataType.f32:
        raw32 = struct.unpack(">I", struct.pack(">f", bruto))[0]
        return _split32(raw32, tag.word_order)

    inteiro = int(round(bruto))
    limites = {
        DataType.u16: (0, 0xFFFF), DataType.i16: (-0x8000, 0x7FFF),
        DataType.u32: (0, 0xFFFFFFFF), DataType.i32: (-0x80000000, 0x7FFFFFFF),
    }[dt]
    if not limites[0] <= inteiro <= limites[1]:
        raise CodecError(f"valor fora da faixa de {dt.value} ({limites[0]}..{limites[1]})")

    if dt == DataType.u16:
        return [inteiro]
    if dt == DataType.i16:
        return [inteiro & 0xFFFF]
    return _split32(inteiro & 0xFFFFFFFF, tag.word_order)


def _to_bool(value: bool | int | float | str) -> bool:
    if isinstance(value, str):
        if value.lower() in ("1", "true", "on"):
            return True
        if value.lower() in ("0", "false", "off"):
            return False
        raise CodecError("valor booleano inválido")
    return bool(value)
