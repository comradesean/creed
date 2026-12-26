import zlib
from hashlib import sha1
from pathlib import Path
from random import Random

import pytest

from acb.formats.deflate import compress


def lcg(size: int) -> bytes:
    """The pseudo-random input of the Go server's `zlibexact_test.go`."""
    state = 12345
    out = bytearray()
    for _ in range(size):
        state = (state * 1103515245 + 12345) & 0x7FFFFFFF
        out.append((state >> 16) & 0xFF)
    return bytes(out)


def two_letter_text(size: int) -> bytes:
    return bytes(Random(size).choice(b"ab") for _ in range(size))


INPUTS = {
    "empty": b"",
    "hello": b"hello world",
    "repetitive": b"abcdefgh" * 10000,
    "pseudo": lcg(100000),
    "zeros": bytes(65536),
    "text": b"The quick brown fox jumps over the lazy dog. " * 2000,
}

# What stock C zlib produces, copied from the Go server's `zlibexact_test.go`.
HASHES = {
    "empty": {
        1: "1f1bd25b2b81dd5a4446ac2d4b872de1291b0913",
        6: "e8ec3d88b62ebf526e4e5a4ff6162a3aa48a6b78",
        9: "9a39f2dd186749fea11b84e53cfa77194eed88d3",
    },
    "hello": {
        1: "bd05bad886e904a490d22d91f72fc261687c3004",
        6: "2ace97a6b5982a40e0570659a848dc43205b860d",
        9: "39e6e7ee37f85d2c6738196271b3410884c7e0a1",
    },
    "repetitive": {
        1: "3731a2513c1f7a12a9968ab8272dc326716b232a",
        6: "511cf828ff8618baace61941dd99918ac3786cb8",
        9: "a7b324f6e883d23986b6402025cdf5bcd2e76c09",
    },
    "pseudo": {
        1: "3b6864966a1cb32922b036cc3d40ef03aa67fec5",
        6: "2ddebcea3dbd21eb775aa578bd6eeb923f6fb593",
        9: "a05a7aea5b17605dc1c4d96f5309dcad2be717e5",
    },
    "zeros": {
        1: "e0b20e640e8731c6fbbc51ab83c42308212495b1",
        6: "7636d0ffe6860784af92c3e0351c17de133a9271",
        9: "ce5bed1a0da1ef8aa4a9c124e5057876d85a0f01",
    },
    "text": {
        1: "69296b06dcc16ffea9cb1ed547b0bdef6ecd03c8",
        6: "c52e57e9303eb2d60f8d4d73f61fd3065e413b17",
        9: "c1846c6502b49b43fbcf02f9ca2156f325a4d361",
    },
}

# Level 6 output of the Go server's `zlibexact` for `two_letter_text(size)`.
EDGE_HASHES = {
    1: "8f1e63171597fc9f8c9f7325a2c25adb7a61d3e6",
    2: "e4b167da950a5e22d19d001e86fd7cc11419f863",
    3: "65e87024e44ff95d3aa982ed3bfbac7b2599b5f1",
    257: "dddec8ffbe4ebed2ad4c7698662c6600a512afa9",
    258: "8c4ee2a04f55e0258ffaf16de8c39424e3030493",
    259: "158915a2f689c7a8db15a1379ec13fb064f5c1b5",
    261: "4ca96880c15e6d89e426aa4a3168bb6bf3dfc8a8",
    262: "3f30db3bfae652542214fd6a0c1184561c478db9",
    263: "a943937dc409b495501e32a82eff2d3368ed2cd1",
    16382: "3bf68d39646ea682c4437ed5084f3c73881b9307",
    16383: "0884831c64560bf87a068ba7ab72410914c46217",
    16384: "1be8582179e4d7225df4dd464efa05272cf4c0cf",
    32505: "720e58606b67e41c625c20296f7e9c7bfdf3da1e",
    32506: "5f9fed6d8059687cd832ed919d086901c1bf6073",
    32507: "5eae90001183e610e03f14e4d74d763826043ac2",
    65274: "78660bf06d7e11825a30074e1cd4ad747c621889",
    65275: "3f92be25000c54f7819d390e6b6d01f3e5e407be",
    65536: "bd4758741543831f18cca02a4de6f3c044445f5d",
}

# Output of the Go server's `zlibexact` for 60,000 letters on which all nine levels differ, so that
# no level can pass with the settings of another.
LETTERS = bytes(b"ab"[byte >> 7] for byte in lcg(60000))
LEVEL_HASHES = {
    2: "2e088f3f2346fa2de9d49bd3abae02d1fbcff41f",
    3: "d6cb71adcd3b016766ecb8bcb9d76dbb20dfde2e",
    4: "5eec4be3d4d3990eba1a99221ae5c39b986e725f",
    5: "0faf0ae609c5c4ccac6765afd30e1a2bf740ef32",
    7: "b53a79dc2a2cb14019ddd1ebe17f988976f3c244",
    8: "4a23350eb3e46fcb93336ac20ad13b84f3e4e5fe",
}

PACKAGE = Path(__file__).parents[2] / "runtime/assets/uplay/package-original/Main.pkz.cpf"


@pytest.mark.parametrize(("name", "level"), [(n, lv) for n in HASHES for lv in HASHES[n]])
def test_matches_stock_zlib(name: str, level: int) -> None:
    assert sha1(compress(INPUTS[name], level)).hexdigest() == HASHES[name][level]


@pytest.mark.parametrize("size", list(EDGE_HASHES))
def test_matches_the_go_reference_at_edges(size: int) -> None:  # window, match and block limits
    assert sha1(compress(two_letter_text(size), 6)).hexdigest() == EDGE_HASHES[size]


@pytest.mark.parametrize("level", list(LEVEL_HASHES))
def test_the_other_levels_match_the_go_reference(level: int) -> None:
    assert sha1(compress(LETTERS, level)).hexdigest() == LEVEL_HASHES[level]


@pytest.mark.skipif(not PACKAGE.exists(), reason=f"no original package at {PACKAGE}")
def test_rebuilds_the_original_package() -> None:
    packed = PACKAGE.read_bytes()
    assert sha1(packed).hexdigest() == "8414b692172d214638f382cae2429a60e60eef51"
    assert compress(zlib.decompress(packed), 6) == packed


@pytest.mark.parametrize("level", [0, 10])
def test_rejects_levels_outside_1_to_9(level: int) -> None:
    with pytest.raises(ValueError):
        compress(b"x", level)
