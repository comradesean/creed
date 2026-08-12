package rmc

import "fmt"

// ProtocolID identifies a service. Values below 0x7F travel in a single byte;
// 0x7F is an escape meaning the real identifier follows as a 16-bit value.
type ProtocolID uint16

// The services Assassin's Creed Brotherhood uses. The 0x01-0x32 range is
// stock Quazal Rendez-Vous; 0x65 and above are Ubisoft's own additions, built
// on top of Rendez-Vous as the "Hermes" layer and as per-title extensions.
const (
	ProtoRemoteLogDevice         ProtocolID = 0x01
	ProtoNATTraversalRelay       ProtocolID = 0x03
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

	// ProtoStatsFollowUp is unidentified. It exists on the PlayStation 3 build
	// and not in the PC community server, whose registry skips from 0x32 to
	// 0x65. The client calls method 1 immediately after reading player
	// statistics, passing back the container handles that response assigned,
	// which is confirmed: changing the handle changed what this call carries.
	ProtoStatsFollowUp ProtocolID = 0x53

	ProtoSinglePlayerStats   ProtocolID = 0x65
	ProtoHermesPlayerStats   ProtocolID = 0x6C
	ProtoRichPresence        ProtocolID = 0x6D
	ProtoClans               ProtocolID = 0x6E
	ProtoTrackingExt         ProtocolID = 0x6F
	ProtoMetaSession         ProtocolID = 0x70
	ProtoGameInfo            ProtocolID = 0x71
	ProtoContactsExtensions  ProtocolID = 0x72
	ProtoHermesAchievements  ProtocolID = 0x74
	ProtoSocialNetworks      ProtocolID = 0x75
	ProtoVirgin              ProtocolID = 0x76
	ProtoAC2RomeLeaderboard  ProtocolID = 0x77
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
	ProtoStatsFollowUp:           "StatsFollowUp(0x53)",
	ProtoSinglePlayerStats:       "SinglePlayerStats",
	ProtoHermesPlayerStats:       "HermesPlayerStats",
	ProtoRichPresence:            "RichPresence",
	ProtoClans:                   "Clans",
	ProtoTrackingExt:             "TrackingExt",
	ProtoMetaSession:             "MetaSession",
	ProtoGameInfo:                "GameInfo",
	ProtoContactsExtensions:      "ContactsExtensions",
	ProtoHermesAchievements:      "HermesAchievements",
	ProtoSocialNetworks:          "SocialNetworks",
	ProtoVirgin:                  "Virgin",
	ProtoAC2RomeLeaderboard:      "AC2RomeLeaderboard",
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

	ErrCoreAccessDenied             uint32 = 0x80010009
	ErrRendezVousInvalidUsername    uint32 = 0x80030064
	ErrRendezVousInvalidPassword    uint32 = 0x80030065
	ErrRendezVousNotAuthenticated   uint32 = 0x80030063
	ErrGameSessionInvalidSessionKey uint32 = 0x80120003
	ErrGameSessionNoPublicSlotLeft  uint32 = 0x80120006
	ErrGameSessionNoPrivateSlotLeft uint32 = 0x80120007
	ErrGameSessionNotAParticipant   uint32 = 0x8012000A
)

// IsError reports whether a result code indicates failure.
func IsError(code uint32) bool { return code&0x80000000 != 0 }
