"""Protocol 0x27, Localization."""

from acb.rmc import Protocol, Reply, Request
from acb.wire import String


class SetLocaleCode(Request, protocol=Protocol.LOCALIZATION, method=2):
    locale_code = String(evidence="capture 20260811-171031-rdv; internal/services/lobby.go")


class SetLocaleCodeReply(Reply, to=SetLocaleCode):
    pass


CALLS = (SetLocaleCode,)
