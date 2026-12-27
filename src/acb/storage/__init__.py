"""What the server keeps between runs, in one SQLite database.

A call that changes something returns once that is on the disk. So a power cut can take the change
under way and none before it, if the disk does what it says.
"""

from acb.storage.account_rules import (
    AccountProblem,
    email_problems,
    name_problems,
    password_problems,
)
from acb.storage.accounts import (
    Account,
    Accounts,
    EmailTaken,
    NameTaken,
    NewAccount,
    spelling_key,
)
from acb.storage.connection import StorageError
from acb.storage.database import Database, try_database
from acb.storage.leaderboards import ChallengeRank, Leaderboards, Standing, board_columns
from acb.storage.match_reports import MatchReport, MatchReports
from acb.storage.passwords import hash_password, password_matches, record_of_nobody
from acb.storage.players import FIRST_PRINCIPAL, Players
from acb.storage.statistics import SinglePlayerValue, Statistics
from acb.storage.templar_weeks import GradeRules, RecordedWeek, TemplarWeeks, WeekOf
from acb.storage.units import LedgerEntry, OwnedReward, Purchase, Units

__all__ = [
    "FIRST_PRINCIPAL",
    "Account",
    "AccountProblem",
    "Accounts",
    "ChallengeRank",
    "Database",
    "EmailTaken",
    "GradeRules",
    "Leaderboards",
    "LedgerEntry",
    "MatchReport",
    "MatchReports",
    "NameTaken",
    "NewAccount",
    "OwnedReward",
    "Players",
    "Purchase",
    "RecordedWeek",
    "SinglePlayerValue",
    "Standing",
    "Statistics",
    "StorageError",
    "TemplarWeeks",
    "Units",
    "WeekOf",
    "board_columns",
    "email_problems",
    "hash_password",
    "name_problems",
    "password_matches",
    "password_problems",
    "record_of_nobody",
    "spelling_key",
    "try_database",
]
