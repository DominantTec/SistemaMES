"""Planejamento de leitura: agrupa tags em blocos contíguos.

O coletor antigo fazia UMA requisição Modbus por registrador. Aqui, tags próximas
viram uma única leitura — menos carga no CLP e ciclo bem mais curto.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .models import RegisterKind, TagConfig

# Limites do protocolo por requisição
_MAX_BITS = 2000


@dataclass
class Block:
    kind: RegisterKind
    start: int
    count: int
    tags: list[TagConfig] = field(default_factory=list)

    @property
    def end(self) -> int:
        return self.start + self.count


def plan_blocks(tags: list[TagConfig], max_gap: int, max_block: int) -> list[Block]:
    """Agrupa por área de memória, ordena por endereço e funde tags vizinhas.

    Duas tags entram no mesmo bloco se o vão entre elas é <= `max_gap` e o bloco
    resultante não passa de `max_block` registradores (ou 2000 bits).
    """
    blocks: list[Block] = []
    for kind in RegisterKind:
        do_kind = sorted((t for t in tags if t.kind == kind), key=lambda t: (t.address, t.name))
        limite = _MAX_BITS if kind in (RegisterKind.coil, RegisterKind.discrete) else max_block
        atual: Block | None = None
        for tag in do_kind:
            fim_tag = tag.address + tag.words
            if (
                atual is not None
                and tag.address - atual.end <= max_gap
                and max(atual.end, fim_tag) - atual.start <= limite
            ):
                atual.count = max(atual.end, fim_tag) - atual.start
                atual.tags.append(tag)
            else:
                atual = Block(kind=kind, start=tag.address, count=tag.words, tags=[tag])
                blocks.append(atual)
    return blocks


def split_block(block: Block) -> list[Block]:
    """Desfaz a fusão: um bloco por tag (usado quando o CLP rejeita um vão não mapeado)."""
    return [Block(kind=block.kind, start=t.address, count=t.words, tags=[t]) for t in block.tags]
