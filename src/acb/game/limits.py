"""How much one client may ask for or leave here.

What a session holds goes out in every search result, so one player could make each search of the
others slow. The largest in our captures are 3 addresses, 13 properties and 1 player.
"""

#: Addresses that a client registers or publishes at once, as in the Go server.
MOST_URLS = 64

#: Properties that a session has, with those that are added to it but without the two counts.
MOST_PROPERTIES = 64

#: Players that one request adds, removes or invites.
MOST_PLAYERS = 64

#: Characters of the text of an invitation. No program of the game sends one, so nothing shows how
#: long it can be. 20 invitations wait for each player.
LONGEST_MESSAGE = 1024

#: Seconds that a session waits for a new host. In the captures the successor always asked before
#: the old host left.
LONGEST_WAIT = 300.0
