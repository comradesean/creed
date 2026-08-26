// Package npticket decodes PlayStation Network tickets.
//
// The client presents one when it registers with the secure server. Quazal
// treats it as an opaque buffer and so do the other servers in this family,
// but it is a well-defined structure and it carries the player's real network
// identity, which is more trustworthy than the account name the client types
// into the login call.
//
// The outer framing is Quazal's, little endian. Everything inside the ticket
// itself is big endian, being Sony's format rather than Quazal's.
package npticket

import (
	"encoding/binary"
	"fmt"
	"strings"
	"time"
)

// Field types used inside a ticket.
const (
	TypeEmpty     uint16 = 0x0000
	TypeUInt32    uint16 = 0x0001
	TypeUInt64    uint16 = 0x0002
	TypeString    uint16 = 0x0004
	TypeTimestamp uint16 = 0x0007
	TypeBinary    uint16 = 0x0008

	// SectionBody holds the identity fields; SectionFooter holds the issuer
	// and signature.
	SectionBody   uint16 = 0x3000
	SectionFooter uint16 = 0x3002
)

// Field is one entry in a ticket's tag-length-value stream.
type Field struct {
	Type uint16
	Data []byte

	// frame is the field as it appeared on the wire, its four-byte
	// tag-and-length header included. It exists for the body section, whose
	// framed bytes are what the issuer signed -- see Ticket.SignedBytes.
	frame []byte
}

// U32 interprets the field as a 32-bit value.
func (f Field) U32() uint32 {
	if len(f.Data) != 4 {
		return 0
	}
	return binary.BigEndian.Uint32(f.Data)
}

// U64 interprets the field as a 64-bit value.
func (f Field) U64() uint64 {
	if len(f.Data) != 8 {
		return 0
	}
	return binary.BigEndian.Uint64(f.Data)
}

// Time interprets the field as a timestamp in milliseconds.
func (f Field) Time() time.Time {
	ms := f.U64()
	if ms == 0 {
		return time.Time{}
	}
	return time.UnixMilli(int64(ms)).UTC()
}

// String interprets the field as text. Strings are fixed-width and padded with
// NULs, so the padding is trimmed.
func (f Field) String() string {
	return strings.TrimRight(string(f.Data), "\x00")
}

// Ticket is a decoded PlayStation Network ticket.
type Ticket struct {
	// Version is the ticket format version, 0x21010000 for the 2.1 format
	// this title uses.
	Version uint32

	// Serial identifies this particular ticket issuance.
	Serial []byte

	// IssuerID is a network-environment selector (0x100 for release, per
	// RPCN's own ticket issuer), not an authority identity -- the footer's
	// issuer name is what distinguishes np from a third-party auth server.
	IssuerID uint32

	// IssuedAt and ExpiresAt bound the ticket's validity. They are typically
	// fifteen minutes apart.
	IssuedAt  time.Time
	ExpiresAt time.Time

	// AccountID is the numeric PlayStation Network account identifier. Unlike
	// the online ID it never changes, so it is the right thing to key an
	// account on.
	AccountID uint64

	// OnlineID is the visible player name.
	OnlineID string

	// Region is the account's country, for example "br".
	Region string

	// Domain distinguishes the environment, for example "un" for the live one.
	Domain string

	// ServiceID names the title the ticket was issued for, for example
	// UP0001-BLUS30537_00.
	ServiceID string

	// Status is zero for a healthy account.
	Status uint32

	// IssuerName identifies the signer. A retail console says "np"; RPCS3's
	// replacement network says "RPCN".
	IssuerName string

	// Signature is the issuer's signature over SignedBytes, DER encoded.
	//
	// A retail ticket is signed by Sony, whose key this project does not have.
	// An RPCN ticket is signed with a key RPCN publishes, so this one *can* be
	// checked -- Verify does it. Whether it is checked, and whether a failure
	// refuses the player, is the operator's choice; see Mode.
	Signature []byte

	// SignedBytes is the body section exactly as it arrived, its 0x3000 tag
	// and length header included. This is the message the signature covers, so
	// it is retained for verification rather than for decoding: RPCN signs the
	// serialisation of the whole body blob, header and all
	// (src/server/client/ticket.rs, sign_ticket writes user_blob before
	// signing it), so re-serialising the parsed fields would not do -- only
	// the original bytes are certain to hash to what was signed.
	SignedBytes []byte

	// Body and Footer are the raw field lists, kept so that anything not
	// modelled above is still recoverable.
	Body   []Field
	Footer []Field
}

// Expired reports whether the ticket is outside its validity window.
func (t *Ticket) Expired(now time.Time) bool {
	return !t.ExpiresAt.IsZero() && now.After(t.ExpiresAt)
}

// FromRPCN reports whether the ticket was issued by RPCS3's network rather
// than by Sony. RPCN publishes the public half of its signing key, so such a
// ticket can be checked -- minting one still requires the private half.
func (t *Ticket) FromRPCN() bool { return t.IssuerName == "RPCN" }

// Unsigned reports whether the issuer declined to sign at all.
//
// RPCN with no signing key configured writes four zero bytes where the issuer
// name goes and 56 zero bytes for the signature
// (src/server/client/ticket.rs), so an empty issuer name is the marker. This
// is a different thing from a signature that does not check out: the ticket
// carries no claim to have been signed, rather than a false one.
func (t *Ticket) Unsigned() bool { return t.IssuerName == "" }

func (t *Ticket) String() string {
	return fmt.Sprintf("npticket{onlineID=%q accountID=%d service=%q region=%q issuer=%q expires=%s}",
		t.OnlineID, t.AccountID, t.ServiceID, t.Region, t.IssuerName,
		t.ExpiresAt.Format(time.RFC3339))
}

// ParseQuazalTicket decodes the SonyNPTicket structure as Quazal serialises it.
//
// Layout, all little endian:
//
//	u32  structure size, covering everything that follows
//	u32  m_uiTicketSize
//	u16  m_oBuffer length
//	...  the PlayStation Network ticket itself
func ParseQuazalTicket(data []byte) (*Ticket, error) {
	if len(data) < 10 {
		return nil, fmt.Errorf("npticket: SonyNPTicket is %d bytes, too short", len(data))
	}

	structSize := binary.LittleEndian.Uint32(data[0:4])
	if int(structSize) != len(data)-4 {
		return nil, fmt.Errorf("npticket: structure size %d does not match %d bytes of data", structSize, len(data)-4)
	}

	bufferLen := int(binary.LittleEndian.Uint16(data[8:10]))
	if 10+bufferLen > len(data) {
		return nil, fmt.Errorf("npticket: buffer length %d exceeds the structure", bufferLen)
	}
	return Parse(data[10 : 10+bufferLen])
}

// Parse decodes a raw PlayStation Network ticket.
//
// Layout: a four-byte version, a big-endian length, then a tag-length-value
// stream whose top level is a body section and a footer section.
func Parse(data []byte) (*Ticket, error) {
	if len(data) < 8 {
		return nil, fmt.Errorf("npticket: ticket is %d bytes, too short", len(data))
	}

	t := &Ticket{Version: binary.BigEndian.Uint32(data[0:4])}

	bodyLen := int(binary.BigEndian.Uint32(data[4:8]))
	if 8+bodyLen > len(data) {
		return nil, fmt.Errorf("npticket: declared length %d exceeds the %d bytes available", bodyLen, len(data)-8)
	}

	sections, err := parseFields(data[8 : 8+bodyLen])
	if err != nil {
		return nil, err
	}

	for _, s := range sections {
		switch s.Type {
		case SectionBody:
			t.SignedBytes = s.frame
			if t.Body, err = parseFields(s.Data); err != nil {
				return nil, fmt.Errorf("npticket: body: %w", err)
			}
		case SectionFooter:
			if t.Footer, err = parseFields(s.Data); err != nil {
				return nil, fmt.Errorf("npticket: footer: %w", err)
			}
		}
	}

	t.applyBody()
	t.applyFooter()
	return t, nil
}

// bodyField names the positions of the body's fields. The format is positional
// rather than tagged, so the order is the specification.
const (
	bodySerial = iota
	bodyIssuerID
	bodyIssuedAt
	bodyExpiresAt
	bodyAccountID
	bodyOnlineID
	bodyRegion
	bodyDomain
	bodyServiceID
	bodyStatus
)

func (t *Ticket) applyBody() {
	get := func(i int) Field {
		if i < len(t.Body) {
			return t.Body[i]
		}
		return Field{}
	}

	t.Serial = get(bodySerial).Data
	t.IssuerID = get(bodyIssuerID).U32()
	t.IssuedAt = get(bodyIssuedAt).Time()
	t.ExpiresAt = get(bodyExpiresAt).Time()
	t.AccountID = get(bodyAccountID).U64()
	t.OnlineID = get(bodyOnlineID).String()
	t.Region = get(bodyRegion).String()
	t.Domain = get(bodyDomain).String()
	t.ServiceID = get(bodyServiceID).String()
	t.Status = get(bodyStatus).U32()
}

func (t *Ticket) applyFooter() {
	if len(t.Footer) > 0 {
		t.IssuerName = t.Footer[0].String()
	}
	if len(t.Footer) > 1 {
		t.Signature = t.Footer[1].Data
	}
}

// parseFields walks a tag-length-value stream.
func parseFields(data []byte) ([]Field, error) {
	var out []Field

	for pos := 0; pos+4 <= len(data); {
		start := pos
		typ := binary.BigEndian.Uint16(data[pos : pos+2])
		length := int(binary.BigEndian.Uint16(data[pos+2 : pos+4]))
		pos += 4

		if pos+length > len(data) {
			return nil, fmt.Errorf("npticket: field %#04x claims %d bytes but only %d remain", typ, length, len(data)-pos)
		}
		out = append(out, Field{
			Type:  typ,
			Data:  data[pos : pos+length],
			frame: data[start : pos+length],
		})
		pos += length
	}
	return out, nil
}
