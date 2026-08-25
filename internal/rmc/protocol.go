package rmc

import "fmt"

// ProtocolID identifies a service. Values below 0x7F travel in a single byte;
// 0x7F is an escape meaning the real identifier follows as a 16-bit value.
type ProtocolID uint16

// The services Assassin's Creed Brotherhood uses. The 0x01-0x32 range is
// stock Quazal Rendez-Vous; 0x65 and above are Ubisoft's own additions, built
// on top of Rendez-Vous as the "Hermes" layer and as per-title extensions.
const (
	ProtoRemoteLogDevice ProtocolID = 0x01

	// ProtoNATTraversalRelay introduces two peers so they can reach each other
	// directly; see docs/services.md for what is and is not known about it.
	//
	// The identifier is not inferred: mp_scimitar_fin.elf calls SetProtocolID(3)
	// at 0x14c478c and 0x14c47cc, and the operator new between them takes its
	// __FILE__ argument from src/Common/NATTraversalRelayProtocol.cpp.
	ProtoNATTraversalRelay ProtocolID = 0x03

	ProtoAuthentication          ProtocolID = 0x0A
	ProtoSecure                  ProtocolID = 0x0B
	ProtoGlobalNotificationEvent ProtocolID = 0x0E
	ProtoHealth                  ProtocolID = 0x12
	ProtoMonitoring              ProtocolID = 0x13
	ProtoFriends                 ProtocolID = 0x14
	ProtoMatchMaking             ProtocolID = 0x15
	ProtoMessaging               ProtocolID = 0x17
	ProtoPersistentStore         ProtocolID = 0x18
	ProtoAccountManagement       ProtocolID = 0x19
	ProtoMessageDelivery         ProtocolID = 0x1B
	ProtoUbiAccountManagement    ProtocolID = 0x1D
	ProtoNews                    ProtocolID = 0x1F
	ProtoNewsAdmin               ProtocolID = 0x20
	ProtoUbiNews                 ProtocolID = 0x21
	ProtoPrivileges              ProtocolID = 0x23
	ProtoTracking                ProtocolID = 0x24
	ProtoLocalization            ProtocolID = 0x27
	ProtoLocalizationAdmin       ProtocolID = 0x28
	ProtoGameSession             ProtocolID = 0x2A
	ProtoGameSessionAdmin        ProtocolID = 0x2B
	ProtoMatchMakingExt          ProtocolID = 0x32

	// ProtoSonyNP translates between Quazal principals and PlayStation Network
	// identities. It exists only on the console build, which is why the PC
	// community server's registry skips from 0x32 to 0x65.
	//
	// The identifier is not inferred: SonyNPClient.cpp calls SetProtocolID(83)
	// at 0x1408f14.
	ProtoSonyNP ProtocolID = 0x53

	ProtoSinglePlayerStats  ProtocolID = 0x65
	ProtoHermesPlayerStats  ProtocolID = 0x6C
	ProtoRichPresence       ProtocolID = 0x6D
	ProtoClans              ProtocolID = 0x6E
	ProtoTrackingExt        ProtocolID = 0x6F
	ProtoMetaSession        ProtocolID = 0x70
	ProtoGameInfo           ProtocolID = 0x71
	ProtoContactsExtensions ProtocolID = 0x72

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

	ProtoHermesAchievements  ProtocolID = 0x74
	ProtoSocialNetworks      ProtocolID = 0x75
	ProtoVirgin              ProtocolID = 0x76
	ProtoUplayWin            ProtocolID = 0x78
	ProtoACBProxyGameProfile ProtocolID = 0x79 // the Facebook link
	ProtoShopRenting         ProtocolID = 0x7A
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
