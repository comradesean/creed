"""A network that loses, doubles and swaps datagrams, as often as it is told to."""

import asyncio
from collections.abc import Callable
from random import Random

# A swapped datagram comes after the next one, or after this time if there is none.
_LONGEST_HOLD = 0.05  # seconds


class LossyLink:
    """What goes wrong on the way. Each chance is from 0 to 1, for one datagram one way."""

    def __init__(self, loss: float, duplicate: float, reorder: float, seed: int) -> None:
        for chance in (loss, duplicate, reorder):
            if not 0 <= chance <= 1:
                raise ValueError(f"a chance is from 0 to 1, not {chance}")
        self.chances = loss, duplicate, reorder
        #: How many datagrams were sent over it, and how many of them were lost.
        self.carried = 0
        self.lost = 0
        self._seed = seed
        self._lanes = 0

    def lane(self, deliver: Callable[[bytes], None]) -> "Lane":
        """One direction between one console and one server.

        Each has its own dice, so the fate of its n-th datagram depends only on the seed. How
        many are sent, and when, still depends on time.
        """
        self._lanes += 1
        return Lane(self, Random(f"{self._seed}/{self._lanes}"), deliver)


class Lane:
    def __init__(self, link: LossyLink, dice: Random, deliver: Callable[[bytes], None]) -> None:
        self._link = link
        self._dice = dice
        self._deliver = deliver
        self._held: tuple[bytes, asyncio.TimerHandle] | None = None

    def carry(self, datagram: bytes, *, in_time: bool = False) -> None:
        """Deliver it once, twice or not at all. With `in_time` it is never swapped."""
        # All three each time, so that one chance does not change the luck of the others.
        lost, doubled, swapped = [self._dice.random() < chance for chance in self._link.chances]
        self._link.carried += 1
        if lost:
            self._link.lost += 1
            return
        if doubled:
            self._deliver(datagram)
        if swapped and not in_time and not self._held:
            timer = asyncio.get_running_loop().call_later(_LONGEST_HOLD, self._release)
            self._held = datagram, timer
        else:
            self._deliver(datagram)
            self._release()

    def close(self) -> None:
        if self._held:
            self._held[1].cancel()
            self._held = None

    def _release(self) -> None:
        if self._held:
            datagram, timer = self._held
            timer.cancel()
            self._held = None
            self._deliver(datagram)
