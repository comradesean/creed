"""ECDSA verification on the two curves that PSN tickets are signed with: secp224k1 by RPCN, and
secp192r1 by Sony.

Python's standard library has no elliptic curves. The arithmetic is over plain integers and is
not constant time, which is safe here: the public key, the signature and what it covers are all
public. Nothing here signs.

The domain parameters are from SEC 2, version 2.0, sections 2.2.2 (secp192r1) and 2.3.1
(secp224k1). Both curves have the cofactor 1, so every point but infinity is a possible key.
"""

import base64
import re
from dataclasses import dataclass, field

#: A point of a curve; `None` is the point at infinity.
Point = tuple[int, int] | None

_PEM = re.compile(rb"\s*-----BEGIN PUBLIC KEY-----(.*?)-----END PUBLIC KEY-----\s*", re.DOTALL)
_SEQUENCE = 0x30
_INTEGER = 0x02
_BIT_STRING = 0x03
_ID_EC_PUBLIC_KEY = bytes.fromhex("06072a8648ce3d0201")  # 1.2.840.10045.2.1
_UNCOMPRESSED = b"\x04"


@dataclass(frozen=True)
class Curve:
    """y^2 = x^3 + a * x + b over the integers modulo the prime `p`."""

    name: str
    p: int = field(repr=False)
    a: int = field(repr=False)
    b: int = field(repr=False)
    g: tuple[int, int] = field(repr=False)
    n: int = field(repr=False)  # the order of `g`, a prime
    identifier: bytes = field(repr=False)  # the object identifier in DER

    def on_curve(self, point: tuple[int, int]) -> bool:
        x, y = point
        p = self.p
        return 0 <= x < p and 0 <= y < p and (y * y - (x * x + self.a) * x - self.b) % p == 0

    def add(self, a: Point, b: Point) -> Point:
        if a is None:
            return b
        if b is None:
            return a
        p = self.p
        if a[0] != b[0]:
            slope = (b[1] - a[1]) * pow(b[0] - a[0], -1, p)
        elif (a[1] + b[1]) % p == 0:
            return None
        else:
            slope = (3 * a[0] * a[0] + self.a) * pow(2 * a[1], -1, p)
        x = (slope * slope - a[0] - b[0]) % p
        return x, (slope * (a[0] - x) - a[1]) % p

    def multiply(self, k: int, point: Point) -> Point:
        """`k` times the point, for a `k` that is not negative.

        In Jacobian coordinates, where (X, Y, Z) is the point (X / Z^2, Y / Z^3) and Z = 0 is
        infinity. They need one division at the end, instead of a slow one in each step.
        """
        if k < 0:
            raise ValueError("a negative factor")
        if point is None:
            return None
        p = self.p
        px, py = point
        x, y, z = 1, 1, 0
        for bit in bin(k)[2:]:
            x, y, z = self._double(x, y, z)
            if bit == "0":
                continue
            if not z:
                x, y, z = px, py, 1
                continue
            zz = z * z % p
            h = (px * zz - x) % p
            r = (py * zz * z - y) % p
            if not h:  # the same point, or the one opposite to it
                x, y, z = (1, 1, 0) if r else self._double(x, y, z)
                continue
            hh = h * h % p
            hhh = h * hh % p
            v = x * hh % p
            x = (r * r - hhh - 2 * v) % p
            y = (r * (v - x) - y * hhh) % p
            z = z * h % p
        if not z:
            return None
        inverse = pow(z, -1, p)
        square = inverse * inverse % p
        return x * square % p, y * square * inverse % p

    def _double(self, x: int, y: int, z: int) -> tuple[int, int, int]:
        """In Jacobian coordinates. Twice infinity, or a point with y = 0, has Z = 0 again."""
        p = self.p
        yy = y * y % p
        zz = z * z % p
        s = 4 * x * yy % p
        m = (3 * x * x + self.a * zz * zz) % p
        doubled = (m * m - 2 * s) % p
        return doubled, (m * (s - doubled) - 8 * yy * yy) % p, 2 * y * z % p

    def verify(self, key: tuple[int, int], digest: bytes, signature: bytes) -> bool:
        """Whether `signature`, two integers in DER, signs `digest`. It never raises."""
        parsed = parse_signature(signature)
        if parsed is None or not self.on_curve(key):
            return False
        r, s = parsed
        n = self.n
        if not (0 < r < n and 0 < s < n):
            return False
        # SEC 1, 4.1.3: the leftmost bits of the digest, no more than n has.
        e = int.from_bytes(digest) >> max(0, 8 * len(digest) - n.bit_length())
        w = pow(s, -1, n)
        total = self.add(self.multiply(e * w % n, self.g), self.multiply(r * w % n, key))
        return total is not None and total[0] % n == r


SECP192R1 = Curve(
    "secp192r1",
    p=0xFFFFFFFF_FFFFFFFF_FFFFFFFF_FFFFFFFE_FFFFFFFF_FFFFFFFF,
    a=0xFFFFFFFF_FFFFFFFF_FFFFFFFF_FFFFFFFE_FFFFFFFF_FFFFFFFC,
    b=0x64210519_E59C80E7_0FA7E9AB_72243049_FEB8DEEC_C146B9B1,
    g=(
        0x188DA80E_B03090F6_7CBF20EB_43A18800_F4FF0AFD_82FF1012,
        0x07192B95_FFC8DA78_631011ED_6B24CDD5_73F977A1_1E794811,
    ),
    n=0xFFFFFFFF_FFFFFFFF_FFFFFFFF_99DEF836_146BC9B1_B4D22831,
    identifier=bytes.fromhex("06082a8648ce3d030101"),  # 1.2.840.10045.3.1.1
)

SECP224K1 = Curve(
    "secp224k1",
    p=0xFFFFFFFF_FFFFFFFF_FFFFFFFF_FFFFFFFF_FFFFFFFF_FFFFFFFE_FFFFE56D,
    a=0,
    b=5,
    g=(
        0xA1455B33_4DF099DF_30FC28A1_69A467E9_E47075A9_0F7E650E_B6B7A45C,
        0x7E089FED_7FBA3442_82CAFBD6_F7E319F7_C0B0BD59_E2CA4BDB_556D61A5,
    ),
    n=0x01_00000000_00000000_00000000_0001DCE8_D2EC6184_CAF0A971_769FB1F7,
    identifier=bytes.fromhex("06052b81040020"),  # 1.3.132.0.32
)


def read_public_key(pem: bytes, curve: Curve) -> tuple[int, int]:
    """The point of a PEM public key, as `openssl ec -pubout` writes it. `ValueError` for any
    other file, also for a key on another curve."""
    match = _PEM.fullmatch(pem)
    if match is None:
        raise ValueError("not a PEM public key")
    der = base64.b64decode(b"".join(match[1].split()), validate=True)
    # DER writes a key one way only.
    prefix, size = _key_prefix(curve), _coordinate_size(curve)
    if len(der) != len(prefix) + 2 * size or not der.startswith(prefix):
        raise ValueError(f"not an uncompressed {curve.name} key ({len(der)} bytes of DER)")
    x, y = der[len(prefix) : -size], der[-size:]
    point = int.from_bytes(x), int.from_bytes(y)
    if not curve.on_curve(point):
        raise ValueError(f"the key's point is not on {curve.name}")
    return point


def write_public_key(curve: Curve, key: tuple[int, int]) -> bytes:
    """The PEM file that `read_public_key` and OpenSSL read."""
    if not curve.on_curve(key):
        raise ValueError(f"the key's point is not on {curve.name}")
    size = _coordinate_size(curve)
    der = _key_prefix(curve) + key[0].to_bytes(size) + key[1].to_bytes(size)
    text = base64.b64encode(der)
    lines = [text[start : start + 64] for start in range(0, len(text), 64)]
    return b"\n".join(
        [b"-----BEGIN PUBLIC KEY-----", *lines, b"-----END PUBLIC KEY-----", b""],
    )


def _coordinate_size(curve: Curve) -> int:
    return (curve.p.bit_length() + 7) // 8


def _key_prefix(curve: Curve) -> bytes:
    """A SubjectPublicKeyInfo in DER, up to the x of an uncompressed point."""
    algorithm = _ID_EC_PUBLIC_KEY + curve.identifier
    algorithm = bytes([_SEQUENCE, len(algorithm)]) + algorithm
    point = 1 + len(_UNCOMPRESSED) + 2 * _coordinate_size(curve)  # after a count of unused bits
    start = algorithm + bytes([_BIT_STRING, point, 0]) + _UNCOMPRESSED
    return bytes([_SEQUENCE, len(algorithm) + 2 + point]) + start


def parse_signature(signature: bytes) -> tuple[int, int] | None:
    """r and s of a signature in DER, in any range. `None` for anything else."""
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

    Only lengths under 128, which is all that a signature on these curves needs.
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
