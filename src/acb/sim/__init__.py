"""Simulated players: a client as strict as the game, over real UDP, on a bad network.

What they show is called "simulated". Only a live test shows that the game itself works.
"""

from acb.sim.client import Refused, ScenarioFailed, SimulatedClient, Ticket
from acb.sim.link import LossyLink
from acb.sim.match import play_match
from acb.sim.scenario import Player, ServerAddress, reach_menu, signed_in, simulate

__all__ = [
    "LossyLink",
    "Player",
    "Refused",
    "ScenarioFailed",
    "ServerAddress",
    "SimulatedClient",
    "Ticket",
    "play_match",
    "reach_menu",
    "signed_in",
    "simulate",
]
