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
        evidence="capture 20260823-052809-rdv; Go server, nattraversal.go",
        meaning="hypothesis",
    )


class RequestProbeInitiationReply(Reply, to=RequestProbeInitiation):
    pass


class InitiateProbe(ServerRequest, protocol=Protocol.NAT_TRAVERSAL_RELAY, method=2):
    """Sent by the server to each target, which answers with nothing."""

    #: The address of the peer that asked: what that peer registered with us.
    url = StationUrl(
        evidence="capture 20260823-054755-rdv; Go server, main.go of acbserver",
        meaning="hypothesis",
    )


class InitiateProbeReply(Reply, to=InitiateProbe):
    pass


class RequestProbeInitiationExt(Request, protocol=Protocol.NAT_TRAVERSAL_RELAY, method=3):
    """Never captured or logged. The name is that of Quazal's library in other games."""

    target_urls = List(StationUrl, evidence="count 0x14c43a4, URLs 0x14c43cc", meaning="hypothesis")
    #: The peer that the targets are to probe.
    probe_url = StationUrl(evidence="0x14c43f4", meaning="hypothesis")


class RequestProbeInitiationExtReply(Reply, to=RequestProbeInitiationExt):
    """The writer registers no place for a result."""


CALLS = (RequestProbeInitiation, InitiateProbe, RequestProbeInitiationExt)
