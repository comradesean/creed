package services

// IdentityMode is how hard a principal is held to the network account it was
// first seen with.
//
// The gap this closes: Authentication.Login mints a principal from a name the
// client types, and nothing about that name is proved. A ticket is proved --
// its signature is checked against RPCN's published key -- but until now a
// ticket naming a different player than the session was merely declined for
// recording, and the impostor kept the principal. So a player could log in
// under somebody else's name, present their own entirely genuine ticket, and
// be that principal for the session.
//
// The Uplay side never had this hole: it looks a player up by the account id
// out of the ticket (AccountByNPAccount), so it is keyed on the proved
// identity rather than on a typed name. This is the RMC side being brought to
// the same anchor.
type IdentityMode int

const (
	// IdentityOff records a network account without checking it against the
	// one the principal already carries.
	IdentityOff IdentityMode = iota

	// IdentityLog reports a ticket that names a different account than the
	// principal is bound to, and admits it anyway. The default.
	IdentityLog

	// IdentityEnforce refuses the registration outright.
	//
	// It also refuses one that arrives with no usable ticket at all for a
	// principal that is bound, because "present no ticket" would otherwise be
	// the way around the check. The client always sends one -- RegisterEx has
	// carried a SonyNPTicket in every session on record, and the ticketless
	// Register (method 1) has never once been called -- so this costs nothing
	// that has been observed.
	IdentityEnforce
)

// String names the mode as the setting spells it.
func (m IdentityMode) String() string {
	switch m {
	case IdentityLog:
		return "log"
	case IdentityEnforce:
		return "enforce"
	default:
		return "off"
	}
}
