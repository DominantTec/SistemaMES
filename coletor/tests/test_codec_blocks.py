import struct

import pytest

from coletor import codec
from coletor.blocks import plan_blocks, split_block
from coletor.models import DataType, RegisterKind, TagConfig, WordOrder


def tag(**kw) -> TagConfig:
    base = dict(name="t", address=0, datatype=DataType.u16)
    base.update(kw)
    return TagConfig(**base)


# ── codec ─────────────────────────────────────────────────────────────────────

def test_i16_negativo():
    assert codec.decode(tag(datatype=DataType.i16), [0xFFFF]) == -1
    assert codec.decode(tag(datatype=DataType.u16), [0xFFFF]) == 65535


def test_escala_e_offset():
    # como o AS300: deslocamento guardado x100
    assert codec.decode(tag(scale=0.01), [400]) == 4.0
    assert codec.decode(tag(scale=0.1, offset=-40), [650]) == 25.0


def test_f32_word_baixa_primeiro_e_reverso():
    b = struct.pack(">f", 23.5)
    hi, lo = struct.unpack(">HH", b)
    assert codec.decode(tag(datatype=DataType.f32), [lo, hi]) == 23.5
    assert codec.decode(tag(datatype=DataType.f32, word_order=WordOrder.high_first), [hi, lo]) == 23.5


def test_f32_arredonda_ruido_de_precisao():
    b = struct.pack(">f", 23.1)                      # 23.100000381...
    hi, lo = struct.unpack(">HH", b)
    assert codec.decode(tag(datatype=DataType.f32), [lo, hi]) == 23.1


def test_f32_nan_vira_erro():
    hi, lo = struct.unpack(">HH", struct.pack(">f", float("nan")))
    with pytest.raises(codec.CodecError):
        codec.decode(tag(datatype=DataType.f32), [lo, hi])


@pytest.mark.parametrize("dt,valor", [
    (DataType.u16, 1234), (DataType.i16, -321), (DataType.u32, 3_000_000_000),
    (DataType.i32, -2_000_000_000), (DataType.f32, -12.5),
])
@pytest.mark.parametrize("ordem", list(WordOrder))
def test_ida_e_volta(dt, valor, ordem):
    t = tag(datatype=dt, word_order=ordem)
    assert codec.decode(t, codec.encode(t, valor)) == valor


def test_ida_e_volta_com_escala():
    t = tag(scale=0.1)
    assert codec.encode(t, 12.3) == [123]
    assert codec.decode(t, [123]) == 12.3


def test_string_ida_e_volta():
    t = tag(datatype=DataType.string, length=4)
    assert codec.encode(t, "Turno A") == [0x5475, 0x726E, 0x6F20, 0x4100]
    assert codec.decode(t, codec.encode(t, "Turno A")) == "Turno A"
    assert codec.decode(t, codec.encode(t, "Turno ABC")) == "Turno AB"      # trunca em 8 chars


def test_encode_fora_da_faixa():
    with pytest.raises(codec.CodecError):
        codec.encode(tag(datatype=DataType.u16), 70000)
    with pytest.raises(codec.CodecError):
        codec.encode(tag(datatype=DataType.u16), -1)


# ── validação do modelo ───────────────────────────────────────────────────────

def test_nome_precisa_ser_slug():
    with pytest.raises(ValueError):
        tag(name="Temperatura Zona 1")
    with pytest.raises(ValueError):
        tag(name="a/b")


def test_coerencia_do_modelo():
    with pytest.raises(ValueError):
        tag(kind=RegisterKind.coil, datatype=DataType.u16)
    with pytest.raises(ValueError):
        tag(kind=RegisterKind.input, access="rw")
    with pytest.raises(ValueError):
        tag(datatype=DataType.string)                     # sem length
    with pytest.raises(ValueError):
        tag(address=65535, datatype=DataType.f32)         # estoura 65535
    with pytest.raises(ValueError):
        tag(scale=0)


# ── blocos ────────────────────────────────────────────────────────────────────

def test_funde_tags_vizinhas():
    tags = [tag(name="a", address=10), tag(name="b", address=11),
            tag(name="c", address=12, datatype=DataType.f32)]
    (b,) = plan_blocks(tags, max_gap=0, max_block=100)
    assert (b.start, b.count) == (10, 4)


def test_max_gap_controla_a_fusao():
    tags = [tag(name="a", address=10), tag(name="b", address=15)]
    assert len(plan_blocks(tags, max_gap=3, max_block=100)) == 2
    (b,) = plan_blocks(tags, max_gap=4, max_block=100)
    assert (b.start, b.count) == (10, 6)


def test_max_block_limita_o_tamanho():
    tags = [tag(name=f"t{i}", address=i) for i in range(10)]
    blocos = plan_blocks(tags, max_gap=0, max_block=4)
    assert [b.count for b in blocos] == [4, 4, 2]


def test_areas_diferentes_nao_se_misturam():
    tags = [tag(name="a", address=0), tag(name="b", address=0, kind=RegisterKind.input),
            tag(name="c", address=0, kind=RegisterKind.coil, datatype=DataType.bool)]
    assert {b.kind for b in plan_blocks(tags, 4, 100)} == {
        RegisterKind.holding, RegisterKind.input, RegisterKind.coil}


def test_tag_dentro_de_outra_nao_encolhe_o_bloco():
    grande = tag(name="s", address=0, datatype=DataType.string, length=10)
    dentro = tag(name="x", address=3)
    (b,) = plan_blocks([grande, dentro], 0, 100)
    assert (b.start, b.count) == (0, 10)


def test_split_block():
    tags = [tag(name="a", address=10), tag(name="b", address=12)]
    (b,) = plan_blocks(tags, max_gap=4, max_block=100)
    partes = split_block(b)
    assert [(p.start, p.count) for p in partes] == [(10, 1), (12, 1)]
