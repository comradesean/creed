"""Protocol 0x03, NATTraversalRelay: the server introduces two peers to each other.

The protocol's name is in the program (0x14c47a4). The method and parameter names are
ref/acb-rdv's.
"""

from acb.rmc import Protocol, Reply, Request, ServerRequest
from acb.wire import List, StationUrl


class RequestProbeInitiation(Request, protocol=Protocol.NAT_TRAVERSAL_RELAY, method=1):
    #: The peers to be introduced to; their `PID` says who they are.
    target_urls = List(
        StationUrl,
        evidence="capture 20260823-052809-rdv; internal/services/nattraversal.go",
        meaning="hypothesis",
    )


class RequestProbeInitiationReply(Reply, to=RequestProbeInitiation):
    pass


class InitiateProbe(ServerRequest, protocol=Protocol.NAT_TRAVERSAL_RELAY, method=2):
    """Sent by the server to each target, which answers with nothing."""

    #: The address of the peer that asked: what that peer registered with us.
    url = StationUrl(
        evidence="capture 20260823-054755-rdv; cmd/acbserver/main.go",
        meaning="hypothesis",
    )


class InitiateProbeReply(Reply, to=InitiateProbe):
    pass


CALLS = (RequestProbeInitiation, InitiateProbe)
