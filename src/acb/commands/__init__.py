"""The commands of `python -m acb`, each a class."""

from acb.commands.base import Command
from acb.commands.files import ImportGo, Overlay, PsnKey
from acb.commands.players import Accounts, Grant
from acb.commands.protocol import Decode, Docs
from acb.commands.reports import Logs, Status
from acb.commands.server import Check, Serve, Simulate

__all__ = ["COMMANDS", "Command"]

#: All of them, in the order in which the help lists them.
COMMANDS: tuple[Command, ...] = (
    Serve(),
    Check(),
    Simulate(),
    Logs(),
    Status(),
    Decode(),
    PsnKey(),
    Accounts(),
    Grant(),
    Overlay(),
    ImportGo(),
    Docs(),
)
