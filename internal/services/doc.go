// Package services implements the Quazal protocols the game calls.
//
// Each RMC protocol the server answers is implemented by one service type,
// registered through its Service() method. Which file handles which protocol:
//
//	protocol              id    file                type
//	--------------------  ----  ------------------  --------------------
//	NATTraversalRelay     0x03  nattraversal.go     NATTraversalRelay
//	Authentication        0x0A  authentication.go   Authentication
//	Secure                0x0B  secure.go           Secure
//	Friends               0x14  lobby.go            Friends
//	Messaging             0x17  lobby.go            Messaging
//	PersistentStore       0x18  persistentstore.go  PersistentStore
//	UbiAccountManagement  0x1D  ubiaccount.go       UbiAccountManagement
//	News                  0x1F  news.go             News
//	UbiNews               0x21  news.go             UbiNews
//	Privileges            0x23  privileges.go       Privileges
//	Localization          0x27  lobby.go            Localization
//	GameSession           0x2A  gamesession.go      GameSessionService
//	SonyNP                0x53  sonynp.go           SonyNP
//	HermesPlayerStats     0x6C  playerstats.go      HermesPlayerStats
//	TrackingExt           0x6F  trackingext.go      TrackingExt
//	GameInfo              0x71  gameinfo.go         GameInfo
//	ContactsExtensions    0x72  contacts.go         ContactsExtensions
//	UplayWin              0x78  uplaywin.go         UplayWin
//	ACBProxyGameProfile   0x79  facebook.go         ACBProxyGameProfile
//
// welcome.go carries no protocol: it holds NewRegistrations, the shared state
// UbiAccountManagement writes and UplayWin method 7 reads.
package services
