package rmc

import "fmt"

// ProtocolID identifies a service. Values below 0x7F travel in a single byte;
// 0x7F is an escape meaning the real identifier follows as a 16-bit value.
type ProtocolID uint16

// The services Assassin's Creed Brotherhood uses. The 0x01-0x32 range is
// stock Quazal Rendez-Vous; 0x65 and above are Ubisoft's own additions, built
// on top of Rendez-Vous as the "Hermes" layer and as per-title extensions.
//
// **Not every identifier here is a protocol this build can speak.** They fall
// into three groups, and docs/protocol-inventory.md holds the derivation, the
// registration call site for each, and the evidence:
//
//   - Registered (29). The client constructs the protocol and hands its
//     identifier to a registration helper. These are the only ones that can
//     ever appear on the wire.
//   - Compiled in but never registered (8, marked "inert" below). The class
//     and its DDL header are in mp_scimitar_fin.elf and no site passes the
//     identifier, so the client cannot call it. Implementing one is dead code.
//   - Not present at all (2, marked "phantom"). No class, no DDL header, no
//     registration, in either binary. They come from ref/acb-rdv's RMCP.cs,
//     which described a different title's build, and are kept only so the
//     identifier is not silently reused.
//
// That enum was the only source these identifiers ever had, and it was wrong
// about AC2RomeLeaderboard -- it says 0x77, this build registers 0x73. The
// groups above were re-read out of the binaries rather than trusted.
const (
	ProtoRemoteLogDevice ProtocolID = 0x01 // mp 0x13f1048; registered, never seen calling

	// ProtoNATTraversalRelay introduces two peers so they can reach each other
	// directly; see docs/services.md for what is and is not known about it.
	//
	// The identifier is not inferred: mp_scimitar_fin.elf calls SetProtocolID(3)
	// at 0x14c478c and 0x14c47cc, and the operator new between them takes its
	// __FILE__ argument from src/Common/NATTraversalRelayProtocol.cpp.
	ProtoNATTraversalRelay ProtocolID = 0x03

	ProtoAuthentication          ProtocolID = 0x0A // TicketGranting; mp 0x14092c0
	ProtoSecure                  ProtocolID = 0x0B // mp 0x1409164
	ProtoGlobalNotificationEvent ProtocolID = 0x0E // Notification; mp 0x1409fb8
	ProtoHealth                  ProtocolID = 0x12 // inert: class present, never registered
	ProtoMonitoring              ProtocolID = 0x13 // inert
	ProtoFriends                 ProtocolID = 0x14 // mp 0x14bb9f0
	ProtoMatchMaking             ProtocolID = 0x15 // inert
	ProtoMessaging               ProtocolID = 0x17 // inert -- which is why the stub is never called
	ProtoPersistentStore         ProtocolID = 0x18 // mp 0x13d9fd4
	ProtoAccountManagement       ProtocolID = 0x19 // mp 0x1408b00
	ProtoMessageDelivery         ProtocolID = 0x1B // inert
	ProtoUbiAccountManagement    ProtocolID = 0x1D // mp 0x13ebc0c
	ProtoNews                    ProtocolID = 0x1F // mp 0x13e8284
	ProtoNewsAdmin               ProtocolID = 0x20 // inert
	ProtoUbiNews                 ProtocolID = 0x21 // mp 0x13e6814
	ProtoPrivileges              ProtocolID = 0x23 // mp 0x14c0574
	ProtoTracking                ProtocolID = 0x24 // mp 0x13e0d24; registered, never seen calling
	ProtoLocalization            ProtocolID = 0x27 // mp 0x13e9a84
	ProtoLocalizationAdmin       ProtocolID = 0x28 // inert
	ProtoGameSession             ProtocolID = 0x2A // mp 0x14a3470
	ProtoGameSessionAdmin        ProtocolID = 0x2B // inert
	ProtoMatchMakingExt          ProtocolID = 0x32 // phantom: absent from both binaries

	// ProtoSonyNP translates between Quazal principals and PlayStation Network
	// identities. It exists only on the console build, which is why the PC
	// community server's registry skips from 0x32 to 0x65.
	//
	// The identifier is not inferred: SonyNPClient.cpp calls SetProtocolID(83)
	// at 0x1408f14.
	ProtoSonyNP ProtocolID = 0x53

	// ProtoSinglePlayerStats and ProtoHermesPlayerStats share a class name,
	// PlayerStatisticsProtocol, and are registered under two identifiers:
	// EBOOT.elf gives it 101 (0x65) at 0x3717cc, mp_scimitar_fin.elf gives it
	// 108 (0x6C) at 0x14a8d40.
	//
	// **They are not the same interface**, and this comment said they were.
	// The single-player one declares exactly one method: its embedded DDL
	// lists only WritePlayerStats, and its dispatcher agrees, comparing the
	// method id against 0x8001 and erroring on anything else (0x333e54). The
	// multiplayer one has six. So each needs its own handler -- see
	// internal/services/singleplayerstats.go.
	ProtoSinglePlayerStats ProtocolID = 0x65

	ProtoHermesPlayerStats  ProtocolID = 0x6C // mp 0x14a8d40
	ProtoRichPresence       ProtocolID = 0x6D // mp 0x14a8cc4
	ProtoClans              ProtocolID = 0x6E // mp 0x14a8c48
	ProtoTrackingExt        ProtocolID = 0x6F // EBOOT 0x45f63c
	ProtoMetaSession        ProtocolID = 0x70 // mp 0x14a8bcc
	ProtoGameInfo           ProtocolID = 0x71 // mp 0x14a8b50
	ProtoContactsExtensions ProtocolID = 0x72 // mp 0x14a8ad4

	// ProtoAC2RomeLeaderboard is the single-player leaderboard service:
	// Virtual Training and the other timed challenges submit and read scores
	// through it. Method 1 is SubmitStats.
	//
	// The identifier is not inferred. EBOOT.elf registers exactly five
	// protocols, all through the same helper at 0x7410a8, called as
	// (connection, protocolObject, protocolID) with the id in r5 as a literal:
	//
	//	0x3717cc  li r5,101  PlayerStatisticsProtocol      (ctor 0x346af0)
	//	0x45f63c  li r5,111  TrackingExtensionProtocol     (ctor 0x442c28)
	//	0x275abc  li r5,115  AC2RomeLeaderboardProtocol    (ctor 0x70408)
	//	0x45481c  li r5,120  UplayWinProtocol
	//	0x1d78b4  li r5,121  ACBProxyGameProfileProtocol   (ctor 0x6eec4)
	//
	// Each constructor is identified by the __FILE__ argument it passes to
	// operator new -- 0x70408 passes AC2RomeLeaderboardProtocolDDL.h line 119
	// -- and its method dispatcher bounds-checks the method id against the
	// method count the DDL declares (0x705f0 allows 0..5, six methods; the
	// ACBProxyGameProfile dispatcher at 0x704e0 allows 0..8, nine). Three of
	// the five ids above (0x6F, 0x78, 0x79) are independently confirmed on the
	// wire by this server already, which is what makes the other two readable
	// off the same pattern rather than guessed.
	//
	// **0x77 is what the PC community server (ref/acb-rdv's RMCP.cs) assigns,
	// and it is wrong for this build.** No registration site in EBOOT.elf
	// passes 119. That enum was the only source the Hermes-range ids here ever
	// had, so treat the rest of them as unverified until read out of a binary
	// the same way.
	ProtoAC2RomeLeaderboard ProtocolID = 0x73

	ProtoHermesAchievements ProtocolID = 0x74 // mp 0x14a8a58
	ProtoSocialNetworks     ProtocolID = 0x75 // mp 0x14a89c4

	// ProtoVirgin exists only in the 01.05 title update, which is why the disc
	// build has no trace of it and why this server started seeing it only once
	// the update was installed.
	//
	// The name is the reference enum's and it turns out to be right, confirmed
	// from the update's own source path:
	//
	//	d:/assassin/147/tu4/ac2mp/code/teamvip/source/scimitar/assassin2/
	//	    online/virgin/VirginProtocolDDL.h
	//
	// "tu4" is the title update. The identifier is read the same way as the
	// rest: the update's registration helper 0x1445bd4 takes the id in r5, and
	// a thunk at 0x35b3a0 calls it with a literal li r5,118 -- the same helper
	// that registers the eight stock Hermes protocols (108, 109, 110, 112, 113,
	// 114, 116, 117) from RDVInterface's init sequence at 0x14e7xxx. Virgin is
	// registered from its own site outside that sequence, which is what being
	// bolted on by an update looks like.
	//
	// Its constructor is 0x78b208 (60-byte object, operator new tagged
	// VirginProtocolDDL.h line 57) and its dispatcher, vtable[23] at 0x78aec0,
	// accepts exactly one method id -- it compares against 0x8001 and errors on
	// anything else. One method, matching every call ever observed.
	//
	// The body is an interval report: the caller's own principal, a type word, a
	// start timestamp, and an end timestamp left zero on the opening call and
	// filled in on the matching close. There are no reading methods to pair with
	// it, so this one is telemetry in the plain sense.
	ProtoVirgin ProtocolID = 0x76

	ProtoUplayWin            ProtocolID = 0x78 // EBOOT 0x45481c
	ProtoACBProxyGameProfile ProtocolID = 0x79 // EBOOT 0x1d78b4; the Facebook link
	ProtoShopRenting         ProtocolID = 0x7A // phantom: absent from both binaries
)

var protocolNames = map[ProtocolID]string{
	ProtoRemoteLogDevice:         "RemoteLogDevice",
	ProtoNATTraversalRelay:       "NATTraversalRelay",
	ProtoAuthentication:          "Authentication",
	ProtoSecure:                  "Secure",
	ProtoGlobalNotificationEvent: "GlobalNotificationEvent",
	ProtoHealth:                  "Health",
	ProtoMonitoring:              "Monitoring",
	ProtoFriends:                 "Friends",
	ProtoMatchMaking:             "MatchMaking",
	ProtoMessaging:               "Messaging",
	ProtoPersistentStore:         "PersistentStore",
	ProtoAccountManagement:       "AccountManagement",
	ProtoMessageDelivery:         "MessageDelivery",
	ProtoUbiAccountManagement:    "UbiAccountManagement",
	ProtoNews:                    "News",
	ProtoNewsAdmin:               "NewsAdmin",
	ProtoUbiNews:                 "UbiNews",
	ProtoPrivileges:              "Privileges",
	ProtoTracking:                "Tracking",
	ProtoLocalization:            "Localization",
	ProtoLocalizationAdmin:       "LocalizationAdmin",
	ProtoGameSession:             "GameSession",
	ProtoGameSessionAdmin:        "GameSessionAdmin",
	ProtoMatchMakingExt:          "MatchMakingExt",
	ProtoSonyNP:                  "SonyNP",
	ProtoSinglePlayerStats:       "SinglePlayerStats",
	ProtoHermesPlayerStats:       "HermesPlayerStats",
	ProtoRichPresence:            "RichPresence",
	ProtoClans:                   "Clans",
	ProtoTrackingExt:             "TrackingExt",
	ProtoMetaSession:             "MetaSession",
	ProtoGameInfo:                "GameInfo",
	ProtoContactsExtensions:      "ContactsExtensions",
	ProtoAC2RomeLeaderboard:      "AC2RomeLeaderboard",
	ProtoHermesAchievements:      "HermesAchievements",
	ProtoSocialNetworks:          "SocialNetworks",
	ProtoVirgin:                  "Virgin",
	ProtoUplayWin:                "UplayWin",
	ProtoACBProxyGameProfile:     "ACBProxyGameProfile",
	ProtoShopRenting:             "ShopRenting",
}

func (p ProtocolID) String() string {
	if name, ok := protocolNames[p]; ok {
		return name
	}
	return fmt.Sprintf("Protocol(%#x)", uint16(p))
}

// Result codes. Quazal reports success as a specific non-zero value and
// failures with the high bit set; the low 16 bits are a facility-specific
// code and bits 16-30 identify the facility.
const (
	// ResultSuccess is Core::Unknown, which Quazal uses as its generic
	// success value throughout.
	ResultSuccess uint32 = 0x00010001

	ErrCoreAccessDenied           uint32 = 0x80010009
	ErrRendezVousInvalidUsername  uint32 = 0x80030064
	ErrRendezVousInvalidPassword  uint32 = 0x80030065
	ErrRendezVousNotAuthenticated uint32 = 0x80030063

	// ErrUbiAccountNotFound refuses a sign-in in the one way the link app
	// both explains to the player and acts on.
	//
	// Facility 9's identity is not established -- it is not one of the
	// facilities named anywhere in this project -- but three of its codes are
	// mapped by the overlay's own error formatter (0x13BC8C in
	// UPlayBrowser.ppu.elf, runtime) onto link app messages: 3 is
	// MissingParameter, 8 is InvalidParameter, and **4 is UbiAccountNotFound**,
	// "The Ubisoft account you entered does not exist. Please double check the
	// username and password, then try again."
	//
	// The two RendezVous codes above render that same sentence, through facility
	// 3 codes 100 and 101, and are the obvious choice -- but they are the pair
	// the client registers as *tolerated* during Connect, and a tolerated error
	// is reported to the caller as success (+0x84 = 2 at 0x13ACD4). The screen
	// then advances behind the message and congratulates the player. This code
	// is not on that list, so the failure stands: +0x84 = 3, and the sign-in
	// step returns the link app controller to idle without advancing.
	ErrUbiAccountNotFound uint32 = 0x80090004

	ErrGameSessionInvalidSessionKey uint32 = 0x80120003
	ErrGameSessionNoPublicSlotLeft  uint32 = 0x80120006
	ErrGameSessionNoPrivateSlotLeft uint32 = 0x80120007
	ErrGameSessionNotAParticipant   uint32 = 0x8012000A
)

// IsError reports whether a result code indicates failure.
func IsError(code uint32) bool { return code&0x80000000 != 0 }
