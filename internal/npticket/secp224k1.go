package npticket

import (
	"encoding/asn1"
	"errors"
	"fmt"
	"math/big"
)

// This file is ECDSA verification on secp224k1, which the standard library
// cannot do: crypto/elliptic implements only the NIST prime curves, whose a
// parameter is -3, and secp224k1 is a Koblitz curve with a = 0.
// x509.ParsePKIXPublicKey therefore answers "unsupported elliptic curve" for
// the key RPCN publishes, so both the key parsing and the curve arithmetic
// have to live here.
//
// Verification only. There is no signing and no private key anywhere in this
// package: this server checks tickets, it never issues them.
//
// The arithmetic is plain textbook double-and-add over math/big and is
// deliberately not constant time. That is safe here, and worth saying rather
// than leaving a reader to wonder: every input is public. The public key is
// published in RPCN's repository, and the signature and the body it covers
// both arrive on the wire in the clear. There is no secret whose timing could
// leak.

// secp224k1 domain parameters, from SEC 2: Recommended Elliptic Curve Domain
// Parameters, version 2.0 (Certicom, 2010), section 2.3.1. The curve is
// y^2 = x^3 + 5 over F_p, with cofactor 1.
var (
	curveP  = mustCurveInt("FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEFFFFE56D")
	curveB  = big.NewInt(5)
	curveGx = mustCurveInt("A1455B334DF099DF30FC28A169A467E9E47075A90F7E650EB6B7A45C")
	curveGy = mustCurveInt("7E089FED7FBA344282CAFBD6F7E319F7C0B0BD59E2CA4BDB556D61A5")
	curveN  = mustCurveInt("010000000000000000000000000001DCE8D2EC6184CAF0A971769FB1F7")
)

// coordBytes is the width of one field element, and so of each half of an
// uncompressed point. The field is 224 bits wide even though the group order
// above needs 225.
const coordBytes = 28

// curveOIDsecp224k1 is 1.3.132.0.32, the named-curve identifier that must
// appear in the key's algorithm parameters. It is checked rather than assumed:
// a PKIX key names its curve, and a key on some other curve fed to this
// arithmetic would produce answers that mean nothing.
var curveOIDsecp224k1 = asn1.ObjectIdentifier{1, 3, 132, 0, 32}

// oidECPublicKey is 1.2.840.10045.2.1, id-ecPublicKey.
var oidECPublicKey = asn1.ObjectIdentifier{1, 2, 840, 10045, 2, 1}

func mustCurveInt(hex string) *big.Int {
	v, ok := new(big.Int).SetString(hex, 16)
	if !ok {
		panic("npticket: malformed curve parameter " + hex)
	}
	return v
}

// point is an affine curve point. The point at infinity is a nil x, which no
// real point can have.
type point struct{ x, y *big.Int }

func infinity() point     { return point{} }
func (p point) inf() bool { return p.x == nil }

// onCurve reports whether p satisfies the curve equation and lies in the
// field. Checking a parsed key against this is what stops an operator pointing
// the server at an arbitrary pair of numbers and getting meaningless
// arithmetic out of it.
func (p point) onCurve() bool {
	if p.inf() {
		return false
	}
	if p.x.Sign() < 0 || p.x.Cmp(curveP) >= 0 || p.y.Sign() < 0 || p.y.Cmp(curveP) >= 0 {
		return false
	}

	lhs := new(big.Int).Mul(p.y, p.y)
	lhs.Mod(lhs, curveP)

	rhs := new(big.Int).Mul(p.x, p.x)
	rhs.Mul(rhs, p.x)
	rhs.Add(rhs, curveB)
	rhs.Mod(rhs, curveP)

	return lhs.Cmp(rhs) == 0
}

func addPoints(a, b point) point {
	if a.inf() {
		return b
	}
	if b.inf() {
		return a
	}
	if a.x.Cmp(b.x) == 0 {
		// Same x: either b is a's inverse, and the sum is infinity, or the two
		// are the same point and this is a doubling.
		sum := new(big.Int).Add(a.y, b.y)
		if sum.Mod(sum, curveP).Sign() == 0 {
			return infinity()
		}
		return doublePoint(a)
	}

	den := new(big.Int).Sub(b.x, a.x)
	den.Mod(den, curveP)
	lambda := new(big.Int).Sub(b.y, a.y)
	lambda.Mul(lambda, new(big.Int).ModInverse(den, curveP))
	lambda.Mod(lambda, curveP)

	return chord(lambda, a, b.x)
}

func doublePoint(a point) point {
	if a.inf() || a.y.Sign() == 0 {
		return infinity()
	}

	// The tangent slope is (3x^2 + a) / 2y, and a is zero on this curve, so
	// there is no a term to add.
	num := new(big.Int).Mul(a.x, a.x)
	num.Mul(num, big.NewInt(3))
	den := new(big.Int).Lsh(a.y, 1)
	den.Mod(den, curveP)

	lambda := new(big.Int).Mul(num, new(big.Int).ModInverse(den, curveP))
	lambda.Mod(lambda, curveP)

	return chord(lambda, a, a.x)
}

// chord finishes an addition or a doubling. Given the slope of the line
// through a and the other point, and that other point's x, it returns the
// third intersection with the curve reflected in the x axis.
func chord(lambda *big.Int, a point, otherX *big.Int) point {
	x := new(big.Int).Mul(lambda, lambda)
	x.Sub(x, a.x)
	x.Sub(x, otherX)
	x.Mod(x, curveP)

	y := new(big.Int).Sub(a.x, x)
	y.Mul(y, lambda)
	y.Sub(y, a.y)
	y.Mod(y, curveP)

	return point{x, y}
}

// scalarMult is left-to-right double-and-add. See the note at the top of this
// file on why the branch on the scalar's bits is acceptable here.
func scalarMult(k *big.Int, p point) point {
	out := infinity()
	for i := k.BitLen() - 1; i >= 0; i-- {
		out = doublePoint(out)
		if k.Bit(i) == 1 {
			out = addPoints(out, p)
		}
	}
	return out
}

// PublicKey is an ECDSA public key on secp224k1.
//
// It exists because crypto/ecdsa.PublicKey cannot hold one: its Curve field
// wants an elliptic.Curve, and no implementation of that interface covers this
// curve.
type PublicKey struct {
	q point
}

// ErrWrongCurve reports a key that parsed as an EC public key but names a
// curve other than secp224k1. Callers distinguish it because it is an operator
// mistake -- the wrong file -- rather than a corrupt one.
var ErrWrongCurve = errors.New("npticket: public key is not on secp224k1")

// pkixPublicKey is the SubjectPublicKeyInfo structure of RFC 5280, narrowed to
// the named-curve EC case this needs. Parsing it by hand is not a preference:
// x509 refuses this curve before the caller ever sees the point.
type pkixPublicKey struct {
	Algorithm struct {
		Algorithm  asn1.ObjectIdentifier
		NamedCurve asn1.ObjectIdentifier
	}
	PublicKey asn1.BitString
}

// ParsePublicKey decodes a DER SubjectPublicKeyInfo holding an uncompressed
// secp224k1 point -- the form `openssl ec -pubout` writes, and the form RPCN
// publishes ticket_public.pem in.
func ParsePublicKey(der []byte) (*PublicKey, error) {
	var info pkixPublicKey
	rest, err := asn1.Unmarshal(der, &info)
	if err != nil {
		return nil, fmt.Errorf("npticket: parsing the public key: %w", err)
	}
	if len(rest) != 0 {
		return nil, fmt.Errorf("npticket: %d trailing bytes after the public key", len(rest))
	}
	if !info.Algorithm.Algorithm.Equal(oidECPublicKey) {
		return nil, fmt.Errorf("npticket: public key algorithm is %v, not an EC key", info.Algorithm.Algorithm)
	}
	if !info.Algorithm.NamedCurve.Equal(curveOIDsecp224k1) {
		return nil, fmt.Errorf("%w: it names %v", ErrWrongCurve, info.Algorithm.NamedCurve)
	}

	raw := info.PublicKey.Bytes
	if len(raw) != 1+2*coordBytes || raw[0] != 4 {
		return nil, fmt.Errorf("npticket: public key is %d bytes, want %d in uncompressed form",
			len(raw), 1+2*coordBytes)
	}

	q := point{
		x: new(big.Int).SetBytes(raw[1 : 1+coordBytes]),
		y: new(big.Int).SetBytes(raw[1+coordBytes:]),
	}
	if !q.onCurve() {
		return nil, errors.New("npticket: public key point is not on secp224k1")
	}
	return &PublicKey{q: q}, nil
}

// ecdsaSignature is the DER SEQUENCE of two INTEGERs that OpenSSL's signer
// emits and that RPCN copies verbatim into the ticket footer.
type ecdsaSignature struct {
	R, S *big.Int
}

// verifyECDSA checks a DER signature over an already-computed digest.
func (k *PublicKey) verifyECDSA(digest, sig []byte) bool {
	var parsed ecdsaSignature
	rest, err := asn1.Unmarshal(sig, &parsed)
	if err != nil || len(rest) != 0 || parsed.R == nil || parsed.S == nil {
		return false
	}
	r, s := parsed.R, parsed.S
	if r.Sign() <= 0 || s.Sign() <= 0 || r.Cmp(curveN) >= 0 || s.Cmp(curveN) >= 0 {
		return false
	}

	e := hashToInt(digest)
	w := new(big.Int).ModInverse(s, curveN)
	if w == nil {
		return false
	}
	u1 := new(big.Int).Mul(e, w)
	u1.Mod(u1, curveN)
	u2 := new(big.Int).Mul(r, w)
	u2.Mod(u2, curveN)

	sum := addPoints(
		scalarMult(u1, point{curveGx, curveGy}),
		scalarMult(u2, k.q),
	)
	if sum.inf() {
		return false
	}
	return new(big.Int).Mod(sum.x, curveN).Cmp(r) == 0
}

// hashToInt converts a digest to the integer ECDSA signs, per SEC 1 section
// 4.1.3: take the leftmost bits of the digest, no more than the bit length of
// the group order. The order here is 225 bits and the digest in use is 224, so
// nothing is dropped in practice -- the truncation is written out anyway so a
// longer digest could not silently be mishandled.
func hashToInt(digest []byte) *big.Int {
	orderBits := curveN.BitLen()
	orderBytes := (orderBits + 7) / 8
	if len(digest) > orderBytes {
		digest = digest[:orderBytes]
	}
	e := new(big.Int).SetBytes(digest)
	if excess := len(digest)*8 - orderBits; excess > 0 {
		e.Rsh(e, uint(excess))
	}
	return e
}
