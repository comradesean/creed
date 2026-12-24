"""ECDSA verification on secp224k1, the curve RPCN signs its tickets with.

Python's standard library has no elliptic curves. The arithmetic is double-and-add over plain
integers and is not constant time, which is safe here: the public key, the signature and what it
covers are all public. Nothing here signs.

The domain parameters are from SEC 2, version 2.0, section 2.3.1: y^2 = x^3 + 5 over F_P.
"""

import base64
import re

P = 0xFFFFFFFF_FFFFFFFF_FFFFFFFF_FFFFFFFF_FFFFFFFF_FFFFFFFE_FFFFE56D
N = 0x01_00000000_00000000_00000000_0001DCE8_D2EC6184_CAF0A971_769FB1F7
G = (
    0xA1455B33_4DF099DF_30FC28A1_69A467E9_E47075A9_0F7E650E_B6B7A45C,
    0x7E089FED_7FBA3442_82CAFBD6_F7E319F7_C0B0BD59_E2CA4BDB_556D61A5,
)
#: A point of the curve; `None` is the point at infinity.
Point = tuple[int, int] | None

_COORDINATE = 28  # bytes
# A SubjectPublicKeyInfo in DER, up to the x of an uncompressed point: id-ecPublicKey
# (1.2.840.10045.2.1) on secp224k1 (1.3.132.0.32). DER writes a key one way only.
_KEY_PREFIX = bytes.fromhex("304e301006072a8648ce3d020106052b81040020033a0004")
_PEM = re.compile(rb"\s*-----BEGIN PUBLIC KEY-----(.*?)-----END PUBLIC KEY-----\s*", re.DOTALL)
_SEQUENCE = 0x30
_INTEGER = 0x02


def on_curve(point: tuple[int, int]) -> bool:
    x, y = point
    return 0 <= x < P and 0 <= y < P and (y * y - x * x * x - 5) % P == 0


def add(a: Point, b: Point) -> Point:
    if a is None:
        return b
    if b is None:
        return a
    if a[0] != b[0]:
        slope = (b[1] - a[1]) * pow(b[0] - a[0], -1, P)
    elif (a[1] + b[1]) % P == 0:
        return None
    else:  # a doubling; the curve has no term in x to add
        slope = 3 * a[0] * a[0] * pow(2 * a[1], -1, P)
    x = (slope * slope - a[0] - b[0]) % P
    return x, (slope * (a[0] - x) - a[1]) % P


def multiply(k: int, point: Point) -> Point:
    result: Point = None
    for bit in bin(k)[2:]:
        result = add(result, result)
        if bit == "1":
            result = add(result, point)
    return result


def parse_public_key(pem: bytes) -> tuple[int, int]:
    """The point of a PEM public key, as `openssl ec -pubout` writes it."""
    match = _PEM.fullmatch(pem)
    if match is None:
        raise ValueError("not a PEM public key")
    der = base64.b64decode(b"".join(match[1].split()), validate=True)
    if len(der) != len(_KEY_PREFIX) + 2 * _COORDINATE or not der.startswith(_KEY_PREFIX):
        raise ValueError(f"not an uncompressed secp224k1 key ({len(der)} bytes of DER)")
    coordinates = der[len(_KEY_PREFIX) :]
    point = (
        int.from_bytes(coordinates[:_COORDINATE]),
        int.from_bytes(coordinates[_COORDINATE:]),
    )
    if not on_curve(point):
        raise ValueError("the key's point is not on secp224k1")
    return point


def verify(public_key: tuple[int, int], digest: bytes, signature: bytes) -> bool:
    """Whether `signature`, two integers in DER, signs `digest`."""
    parsed = _parse_signature(signature)
    if parsed is None:
        return False
    r, s = parsed
    if not (0 < r < N and 0 < s < N):
        return False
    # SEC 1, 4.1.3: the leftmost bits of the digest, no more than N has.
    e = int.from_bytes(digest) >> max(0, 8 * len(digest) - N.bit_length())
    w = pow(s, -1, N)
    total = add(multiply(e * w % N, G), multiply(r * w % N, public_key))
    return total is not None and total[0] % N == r


def _parse_signature(signature: bytes) -> tuple[int, int] | None:
    content = _element(signature, _SEQUENCE)
    if content is None or content[1]:
        return None
    first = _element(content[0], _INTEGER)
    if first is None:
        return None
    second = _element(first[1], _INTEGER)
    if second is None or second[1]:
        return None
    r, s = _positive(first[0]), _positive(second[0])
    return None if r is None or s is None else (r, s)


def _element(data: bytes, tag: int) -> tuple[bytes, bytes] | None:
    """The content of the DER element at the start of `data`, and what follows it.

    Only lengths under 128, which is all that a signature on this curve needs.
    """
    if len(data) < 2 or data[0] != tag or data[1] >= 0x80 or 2 + data[1] > len(data):
        return None
    return data[2 : 2 + data[1]], data[2 + data[1] :]


def _positive(content: bytes) -> int | None:
    """A DER integer that is not negative, written in the fewest bytes."""
    if not content or content[0] >= 0x80:
        return None
    if len(content) > 1 and content[0] == 0 and content[1] < 0x80:
        return None
    return int.from_bytes(content)
