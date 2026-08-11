# ACBProxyGameProfileProtocol

| Method ID | Method Name |
|-----------|-------------|
| 1 | [RegisterSaveGame](#1-registersavegame) |
| 2 | [GetACPLAssassins](#2-getacplassassins) |
| 3 | [GetACPLCash](#3-getacplcash) |
| 4 | [GetACPLCollections](#4-getacplcollections) |
| 5 | [GetACPLContracts](#5-getacplcontracts) |
| 6 | [GetACPLLandmarks](#6-getacpllandmarks) |
| 7 | [UpdateAssassins](#7-updateassassins) |
| 8 | [UpdateContracts](#8-updatecontracts) |
| 9 | [UpdateSaveGame](#9-updatesavegame) |

# (1) RegisterSaveGame

## Request

| Type | Name |
|------|------|
| int8 | displayIndex |
| string | label |
| uint32 | lastsavetime |

## Response

| Type | Name |
|------|------|
| uint64 | sgid |

# (2) GetACPLAssassins

## Request

| Type | Name |
|------|------|
| uint64 | sgid |

## Response

| Type | Name |
|------|------|
| qlist<ACPLAssassinType> | assassins |

# (3) GetACPLCash

## Request
This method does not take any parameters.

## Response

| Type | Name |
|------|------|
| uint32 | cash |

# (4) GetACPLCollections

## Request
This method does not take any parameters.

## Response

| Type | Name |
|------|------|
| uint32 | collections |

# (5) GetACPLContracts

## Request

| Type | Name |
|------|------|
| uint64 | sgid |

## Response

| Type | Name |
|------|------|
| uint32 | contracts |

# (6) GetACPLLandmarks

## Request
This method does not take any parameters.

## Response

| Type | Name |
|------|------|
| uint32 | landmarks |

# (7) UpdateAssassins

## Request

| Type | Name |
|------|------|
| uint64 | sgid |
| qlist<AssassinType> | assassins |

## Response
This method does not return anything.

# (8) UpdateContracts

## Request

| Type | Name |
|------|------|
| uint64 | sgid |
| ContractType | contracts |

## Response
This method does not return anything.

# (9) UpdateSaveGame

## Request

| Type | Name |
|------|------|
| uint64 | sgid |
| uint32 | lastsavetime |

## Response
This method does not return anything.

# Types

## ContractType ([Structure](https://github.com/kinnay/NintendoClients/wiki/NEX-Common-Types#structure))

| Type | Name |
|------|------|
| uint32 | contract_unlock |
| uint32 | contract_success |

## AssassinType ([Structure](https://github.com/kinnay/NintendoClients/wiki/NEX-Common-Types#structure))

| Type | Name |
|------|------|
| uint32 | armor |
| uint32 | id |
| uint32 | gear |
| uint32 | gender |
| uint32 | icon |
| uint32 | level |
| uint32 | name |
| uint32 | weapon |
| uint32 | xp |

## ACPLAssassinType ([Structure](https://github.com/kinnay/NintendoClients/wiki/NEX-Common-Types#structure))

| Type | Name |
|------|------|
| uint32 | id |
| uint32 | xp |

# AC2RomeLeaderboardProtocol

| Method ID | Method Name |
|-----------|-------------|
| 1 | [SubmitStats](#1-submitstats) |
| 2 | [GetFriendScores](#2-getfriendscores) |
| 3 | [GetPlayerRanks](#3-getplayerranks) |
| 4 | [GetRanksCount](#4-getrankscount) |
| 5 | [GetRanks](#5-getranks) |
| 6 | [GetRanksNearPlayer](#6-getranksnearplayer) |

# (1) SubmitStats

## Request

| Type | Name |
|------|------|
| uint32 | missionType |
| qlist<uint32> | friendIDs |
| uint32 | timeInMilliseconds |

## Response
This method does not return anything.

# (2) GetFriendScores

## Request

| Type | Name |
|------|------|
| uint32 | missionType |
| qlist<uint32> | friendIDs |

## Response

| Type | Name |
|------|------|
| qlist<StatboardEntry> | statboardEntries |

# (3) GetPlayerRanks

## Request

| Type | Name |
|------|------|
| uint32 | missionType |
| qlist<uint32> | playerIDs |

## Response

| Type | Name |
|------|------|
| qlist<LeaderboardEntry> | leaderboardEntries |

# (4) GetRanksCount

## Request

| Type | Name |
|------|------|
| uint32 | missionType |

## Response

| Type | Name |
|------|------|
| uint32 | count |

# (5) GetRanks

## Request

| Type | Name |
|------|------|
| uint32 | missionType |
| ResultRange | resultRange |

## Response

| Type | Name |
|------|------|
| qlist<LeaderboardEntry> | leaderboardEntries |

# (6) GetRanksNearPlayer

## Request

| Type | Name |
|------|------|
| uint32 | missionType |
| uint32 | playerID |
| uint32 | count |

## Response

| Type | Name |
|------|------|
| qlist<LeaderboardEntry> | leaderboardEntries |

# Types

## StatboardEntry ([Structure](https://github.com/kinnay/NintendoClients/wiki/NEX-Common-Types#structure))

| Type | Name |
|------|------|
| uint32 | m_playerID |
| string | m_playerName |
| uint32 | m_score |

## LeaderboardEntry ([Structure](https://github.com/kinnay/NintendoClients/wiki/NEX-Common-Types#structure))

| Type | Name |
|------|------|
| uint32 | m_rank |
| StatboardEntry | m_statboardEntry |

# PlayerStatisticsProtocol

| Method ID | Method Name |
|-----------|-------------|
| 1 | [WritePlayerStats](#1-writeplayerstats) |

# (1) WritePlayerStats

## Request

| Type | Name |
|------|------|
| int32 | boardId |
| uint32 | pid |
| std_list<Statistic> | playerStats |

## Response
This method does not return anything.

# Types

## Statistic ([Structure](https://github.com/kinnay/NintendoClients/wiki/NEX-Common-Types#structure))
Extends `Data`.

| Type | Name |
|------|------|
| int8 | propertyId |
| int32 | valueInt |
| string | valueString |
| float | valueFloat |
| int8 | typeValue |
| int8 | writePolicy |

# TrackingExtensionProtocol

| Method ID | Method Name |
|-----------|-------------|
| 1 | [GetTagConfiguration](#1-gettagconfiguration) |

# (1) GetTagConfiguration

## Request

| Type | Name |
|------|------|
| string | pid |

## Response

| Type | Name |
|------|------|
| bool | isVIP |

# UbiAuthentication
# Types

## UbiAuthenticationLoginCustomData ([Structure](https://github.com/kinnay/NintendoClients/wiki/NEX-Common-Types#structure))
Extends `Data`.

| Type | Name |
|------|------|
| string | m_userName |
| string | m_onlineKey |
| string | m_password |

# AccountManagementProtocol

| Method ID | Method Name |
|-----------|-------------|
| 1 | [CreateAccount](#1-createaccount) |
| 2 | [DeleteAccount](#2-deleteaccount) |
| 3 | [DisableAccount](#3-disableaccount) |
| 4 | [ChangePassword](#4-changepassword) |
| 5 | [TestCapability](#5-testcapability) |
| 6 | [GetName](#6-getname) |
| 7 | [GetAccountData](#7-getaccountdata) |
| 8 | [GetPrivateData](#8-getprivatedata) |
| 9 | [GetPublicData](#9-getpublicdata) |
| 10 | [GetMultiplePublicData](#10-getmultiplepublicdata) |
| 11 | [UpdateAccountName](#11-updateaccountname) |
| 12 | [UpdateAccountEmail](#12-updateaccountemail) |
| 13 | [UpdateCustomData](#13-updatecustomdata) |
| 14 | [FindByNameRegex](#14-findbynameregex) |
| 15 | [UpdateAccountExpiryDate](#15-updateaccountexpirydate) |
| 16 | [UpdateAccountEffectiveDate](#16-updateaccounteffectivedate) |
| 17 | [UpdateStatus](#17-updatestatus) |
| 18 | [GetStatus](#18-getstatus) |
| 19 | [GetLastConnectionStats](#19-getlastconnectionstats) |
| 20 | [ResetPassword](#20-resetpassword) |
| 21 | [CreateAccountWithCustomData](#21-createaccountwithcustomdata) |
| 22 | [RetrieveAccount](#22-retrieveaccount) |
| 23 | [UpdateAccount](#23-updateaccount) |
| 24 | [ChangePasswordByGuest](#24-changepasswordbyguest) |
| 25 | [FindByNameLike](#25-findbynamelike) |
| 26 | [CustomCreateAccount](#26-customcreateaccount) |
| 27 | [LookupOrCreateAccount](#27-lookuporcreateaccount) |

# (1) CreateAccount

## Request

| Type | Name |
|------|------|
| string | strPrincipalName |
| string | strKey |
| uint32 | uiGroups |
| string | strEmail |

## Response

| Type | Name |
|------|------|
| qresult | %retval% |

# (2) DeleteAccount

## Request

| Type | Name |
|------|------|
| uint32 | idPrincipal |

## Response
This method does not return anything.

# (3) DisableAccount

## Request

| Type | Name |
|------|------|
| uint32 | idPrincipal |
| datetime | dtUntil |
| string | strMessage |

## Response

| Type | Name |
|------|------|
| qresult | %retval% |

# (4) ChangePassword

## Request

| Type | Name |
|------|------|
| string | strNewKey |

## Response

| Type | Name |
|------|------|
| bool | %retval% |

# (5) TestCapability

## Request

| Type | Name |
|------|------|
| uint32 | uiCapability |

## Response

| Type | Name |
|------|------|
| bool | %retval% |

# (6) GetName

## Request

| Type | Name |
|------|------|
| uint32 | idPrincipal |

## Response

| Type | Name |
|------|------|
| string | strName |

# (7) GetAccountData

## Request
This method does not take any parameters.

## Response

| Type | Name |
|------|------|
| AccountData | oAccountData |
| qresult | %retval% |

# (8) GetPrivateData

## Request
This method does not take any parameters.

## Response

| Type | Name |
|------|------|
| any<Data,string> | oData |
| bool | %retval% |

# (9) GetPublicData

## Request

| Type | Name |
|------|------|
| uint32 | idPrincipal |

## Response

| Type | Name |
|------|------|
| any<Data,string> | oData |
| bool | %retval% |

# (10) GetMultiplePublicData

## Request

| Type | Name |
|------|------|
| std_list<uint32> | lstPrincipals |

## Response

| Type | Name |
|------|------|
| std_list<any<Data,string>> | oData |
| bool | %retval% |

# (11) UpdateAccountName

## Request

| Type | Name |
|------|------|
| string | strName |

## Response

| Type | Name |
|------|------|
| qresult | %retval% |

# (12) UpdateAccountEmail

## Request

| Type | Name |
|------|------|
| string | strName |

## Response

| Type | Name |
|------|------|
| qresult | %retval% |

# (13) UpdateCustomData

## Request

| Type | Name |
|------|------|
| any<Data,string> | oPublicData |
| any<Data,string> | oPrivateData |

## Response

| Type | Name |
|------|------|
| qresult | %retval% |

# (14) FindByNameRegex

## Request

| Type | Name |
|------|------|
| uint32 | uiGroups |
| string | strRegex |
| ResultRange | resultRange |

## Response

| Type | Name |
|------|------|
| std_list<BasicAccountInfo> | plstAccounts |

# (15) UpdateAccountExpiryDate

## Request

| Type | Name |
|------|------|
| uint32 | idPrincipal |
| datetime | dtExpiry |
| string | strExpiredMessage |

## Response
This method does not return anything.

# (16) UpdateAccountEffectiveDate

## Request

| Type | Name |
|------|------|
| uint32 | idPrincipal |
| datetime | dtEffectiveFrom |
| string | strNotEffectiveMessage |

## Response
This method does not return anything.

# (17) UpdateStatus

## Request

| Type | Name |
|------|------|
| string | strStatus |

## Response
This method does not return anything.

# (18) GetStatus

## Request

| Type | Name |
|------|------|
| uint32 | idPrincipal |

## Response

| Type | Name |
|------|------|
| string | strStatus |

# (19) GetLastConnectionStats

## Request

| Type | Name |
|------|------|
| uint32 | idPrincipal |

## Response

| Type | Name |
|------|------|
| datetime | dtLastSessionLogin |
| datetime | dtLastSessionLogout |
| datetime | dtCurrentSessionLogin |

# (20) ResetPassword

## Request
This method does not take any parameters.

## Response

| Type | Name |
|------|------|
| bool | %retval% |

# (21) CreateAccountWithCustomData

## Request

| Type | Name |
|------|------|
| string | strPrincipalName |
| string | strKey |
| uint32 | uiGroups |
| string | strEmail |
| any<Data,string> | oPublicData |
| any<Data,string> | oPrivateData |

## Response
This method does not return anything.

# (22) RetrieveAccount

## Request
This method does not take any parameters.

## Response

| Type | Name |
|------|------|
| AccountData | oAccountData |
| any<Data,string> | oPublicData |
| any<Data,string> | oPrivateData |

# (23) UpdateAccount

## Request

| Type | Name |
|------|------|
| string | strKey |
| string | strEmail |
| any<Data,string> | oPublicData |
| any<Data,string> | oPrivateData |

## Response
This method does not return anything.

# (24) ChangePasswordByGuest

## Request

| Type | Name |
|------|------|
| string | strPrincipalName |
| string | strEmail |
| string | strKey |

## Response
This method does not return anything.

# (25) FindByNameLike

## Request

| Type | Name |
|------|------|
| uint32 | uiGroups |
| string | strLike |
| ResultRange | resultRange |

## Response

| Type | Name |
|------|------|
| std_list<BasicAccountInfo> | plstAccounts |

# (26) CustomCreateAccount

## Request

| Type | Name |
|------|------|
| string | strPrincipalName |
| string | strKey |
| uint32 | uiGroups |
| string | strEmail |
| any<Data,string> | oAuthData |

## Response

| Type | Name |
|------|------|
| uint32 | pid |

# (27) LookupOrCreateAccount

## Request

| Type | Name |
|------|------|
| string | strPrincipalName |
| string | strKey |
| uint32 | uiGroups |
| string | strEmail |
| any<Data,string> | oAuthData |

## Response

| Type | Name |
|------|------|
| uint32 | pid |

# Types

## AccountData ([Structure](https://github.com/kinnay/NintendoClients/wiki/NEX-Common-Types#structure))

| Type | Name |
|------|------|
| uint32 | m_pid |
| string | m_strName |
| uint32 | m_uiGroups |
| string | m_strEmail |
| datetime | m_dtCreationDate |
| datetime | m_dtEffectiveDate |
| string | m_strNotEffectiveMsg |
| datetime | m_dtExpiryDate |
| string | m_strExpiredMsg |

## BasicAccountInfo ([Structure](https://github.com/kinnay/NintendoClients/wiki/NEX-Common-Types#structure))

| Type | Name |
|------|------|
| uint32 | m_pidOwner |
| string | m_strName |

## PublicData ([Structure](https://github.com/kinnay/NintendoClients/wiki/NEX-Common-Types#structure))
Extends `Data`.

This class does not declare any variables.

## PrivateData ([Structure](https://github.com/kinnay/NintendoClients/wiki/NEX-Common-Types#structure))
Extends `Data`.

This class does not declare any variables.

# SonyNPProtocol

| Method ID | Method Name |
|-----------|-------------|
| 1 | [LookupSceNpIds](#1-lookupscenpids) |
| 2 | [LookupPrincipalIds](#2-lookupprincipalids) |

# (1) LookupSceNpIds

## Request

| Type | Name |
|------|------|
| std_list<uint32> | pids |

## Response

| Type | Name |
|------|------|
| std_map<uint32,qBuffer> | npids |

# (2) LookupPrincipalIds

## Request

| Type | Name |
|------|------|
| std_list<qBuffer> | npids |

## Response

| Type | Name |
|------|------|
| std_map<qBuffer,uint32> | pids |

# Types

## SonyNPTicket ([Structure](https://github.com/kinnay/NintendoClients/wiki/NEX-Common-Types#structure))
Extends `Data`.

| Type | Name |
|------|------|
| uint32 | m_uiTicketSize |
| qBuffer | m_oBuffer |

# TrackingProtocol3

| Method ID | Method Name |
|-----------|-------------|
| 1 | [SendTag](#1-sendtag) |
| 2 | [SendTagAndUpdateUserInfo](#2-sendtagandupdateuserinfo) |
| 3 | [SendUserInfo](#3-senduserinfo) |
| 4 | [GetConfiguration](#4-getconfiguration) |

# (1) SendTag

## Request

| Type | Name |
|------|------|
| uint32 | trackingID |
| string | tag |
| string | attributes |
| uint32 | deltaTime |

## Response
This method does not return anything.

# (2) SendTagAndUpdateUserInfo

## Request

| Type | Name |
|------|------|
| uint32 | trackingID |
| string | tag |
| string | attributes |
| uint32 | deltaTime |
| string | userID |

## Response
This method does not return anything.

# (3) SendUserInfo

## Request

| Type | Name |
|------|------|
| TrackingInformation | userInfo |
| uint32 | deltaTime |

## Response

| Type | Name |
|------|------|
| TrackingInformation | userInfo |
| uint32 | trackingID |

# (4) GetConfiguration

## Request
This method does not take any parameters.

## Response

| Type | Name |
|------|------|
| std_list<string> | tags |

# Types

## TrackingInformation ([Structure](https://github.com/kinnay/NintendoClients/wiki/NEX-Common-Types#structure))

| Type | Name |
|------|------|
| uint32 | ipn |
| string | userID |
| string | machineID |
| string | visitorID |
| string | utsVersion |

