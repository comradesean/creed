"""How much one client may ask for or leave here.

What a session holds goes out in every search result, so one player could make each search of the
others slow. The largest in our captures are 3 addresses, 13 properties and 1 player.
"""

from collections.abc import Collection

from acb.messages import Url

#: Addresses that a client registers or publishes at once, as in the Go server.
MOST_URLS = 64
#: Parameters of all of them together, and characters. Those of our captures had 16 and 222. They
#: stay for as long as the player is online, and one full request of empty ones takes 600 KB.
MOST_PARAMETERS = 128
MOST_CHARACTERS = 4096

#: Properties that a session has, with those that are added to it but without the two counts.
MOST_PROPERTIES = 64

#: Players that one request adds, removes or invites, and that a session has. A match has up to 8.
MOST_PLAYERS = 64

#: Characters of the text of an invitation. No program of the game sends one, so nothing shows how
#: long it can be. 20 invitations wait for each player.
LONGEST_MESSAGE = 1024

#: Seconds that a session waits for a new host. In the captures the successor always asked before
#: the old host left.
LONGEST_WAIT = 300.0

#: Sessions that wait for one at a time. That is one for each two players, if all who find a place
#: on the port lost their host at once. A stranger can make and leave any number under many names,
#: and each makes every call about sessions slower.
MOST_WAITING = 512


def too_much_in(urls: Collection[Url]) -> str:
    """Why a player may not have these addresses, for the log. Empty if they fit."""
    if len(urls) > MOST_URLS:
        return f"{len(urls)} addresses, at most {MOST_URLS}"
    parameters = sum(len(url.params) for url in urls)
    if parameters > MOST_PARAMETERS:
        return f"{parameters} parameters of addresses, at most {MOST_PARAMETERS}"
    texts = [text for url in urls for each in url.params.items() for text in each]
    characters = sum(map(len, texts)) + sum(len(url.scheme) for url in urls)
    if characters > MOST_CHARACTERS:
        return f"{characters} characters of addresses, at most {MOST_CHARACTERS}"
    return ""
