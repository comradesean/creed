#!/usr/bin/env python3
"""grant -- an operator's tool for handing an existing player something they
have not earned: a privilege, a Uplay reward, or a Uplay unit balance.

This replaced ACB_GRANT_PRIVILEGES, ACB_UPLAY_GRANT and ACB_UPLAY_UNITS, which
used to do the same thing as settings both servers re-read at every startup.
That was the wrong shape for what this is: a one-off operator action against
one account, not a policy that should affect every session a binary runs.
Registration-time provisioning (the ACB_GRANT_* settings under "Ubisoft
account registration" in .env.example, and internal/services.GrantOnRegister)
is unrelated and stays where it is -- that grants one named privilege to every
NEW account as it registers, which is exactly the kind of standing policy an
env var is for.

This talks to the sqlite database directly and does not call the Go code, the
way tools/cxb_toolkit.py does not call internal/cxb. See internal/store/*.go
for the schema and the exact semantics each command below reproduces --
GrantPrivilege, UbiGrantReward and UbiSetBalance/UbiCredit.

Safe to run against a database either server has open: sqlite's WAL mode
(see internal/store's own note on it) is what makes two processes touching
the same file safe, and this connects with a busy timeout rather than failing
immediately on a lock.

Commands:
  principals            List every principal on file, with its Ubisoft
                         account if it has signed in to one.
  privilege list         List the known privilege identifiers.
  privilege grant        Grant one or more privileges to a principal.
  reward list            List the reward codes in a catalog.
  reward grant           Grant one or more rewards to a principal's account.
  units set              Set a principal's account to an exact Uplay balance.
  units credit           Add a signed delta to a principal's account.

Examples:
  grant.py principals
  grant.py privilege list
  grant.py privilege grant --principal 65536 --id 1 --id 1000
  grant.py privilege grant --principal 65536 --all
  grant.py reward list
  grant.py reward grant --principal 65536 --code ACBREWARD02
  grant.py reward grant --principal 65536 --all
  grant.py units set --principal 65536 --amount 500
  grant.py units credit --principal 65536 --delta -100 --note "correcting a duplicate grant"
"""

import argparse
import json
import sqlite3
import sys
import time

DEFAULT_DB = "runtime/data/acbserver.sqlite"
DEFAULT_CATALOG = "runtime/assets/uplay/catalog.json"

# Mirrors internal/services.KnownPrivileges. Only the identifiers matter for
# granting; the names are here so `privilege list` is self-explanatory.
KNOWN_PRIVILEGES = [
    (1, "Online Pass -- allow to play online"),
    (1000, "Trajan's Market"),
    (1001, "the Aqueducts"),
    (1002, "Lair of Romulus map"),
    (1003, "Lair of Romulus map"),
    (1004, "Helmschmied Drachen Armor"),
    (1005, "Harlequin -- male multiplayer character"),
    (1006, "Officer -- multiplayer character"),
    (1007, "Multiplayer character skin"),
    (1008, "Uplay"),
]

LEDGER_GRANT = "grant"


def connect(db_path):
    conn = sqlite3.connect(db_path, timeout=30)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def principal_exists(conn, principal):
    row = conn.execute("SELECT 1 FROM accounts WHERE principal = ?", (principal,)).fetchone()
    return row is not None


def account_of(conn, principal):
    row = conn.execute("SELECT account FROM ubi_links WHERE principal = ?", (principal,)).fetchone()
    return row[0] if row else None


def ubi_balance(conn, account):
    row = conn.execute("SELECT SUM(delta) FROM ubi_ledger WHERE account = ?", (account,)).fetchone()
    total = row[0]
    if total is None or total < 0:
        return 0
    return total


def cmd_principals(conn, args):
    rows = conn.execute(
        """SELECT accounts.principal, accounts.online_id, ubi_links.account
             FROM accounts LEFT JOIN ubi_links ON ubi_links.principal = accounts.principal
             ORDER BY accounts.principal"""
    ).fetchall()
    if not rows:
        print("no principals on file -- start the game once so an account exists")
        return
    for principal, online_id, account in rows:
        linked = f"account {account}" if account is not None else "no Ubisoft account"
        print(f"{principal}\t{online_id}\t{linked}")


def cmd_privilege_list(conn, args):
    for id_, name in KNOWN_PRIVILEGES:
        print(f"{id_}\t{name}")


def cmd_privilege_grant(conn, args):
    if not principal_exists(conn, args.principal):
        sys.exit(f"no such principal: {args.principal} (see `grant.py principals`)")

    ids = [id_ for id_, _ in KNOWN_PRIVILEGES] if args.all else args.id
    if not ids:
        sys.exit("nothing to grant: pass --id one or more times, or --all")

    now = int(time.time())
    with conn:
        for id_ in ids:
            conn.execute(
                """INSERT INTO privileges (principal, id, granted_at) VALUES (?, ?, ?)
                   ON CONFLICT (principal, id) DO NOTHING""",
                (args.principal, id_, now),
            )
    print(f"granted principal {args.principal}: privileges {ids}")
    print("the game re-reads these over Privileges.GetPrivileges at every boot")


def load_catalog(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def cmd_reward_list(conn, args):
    catalog = load_catalog(args.catalog)
    for reward in catalog.get("rewards", []):
        print(f"{reward['code']}\t{reward.get('name', '')}")


def cmd_reward_grant(conn, args):
    if not principal_exists(conn, args.principal):
        sys.exit(f"no such principal: {args.principal} (see `grant.py principals`)")
    account = account_of(conn, args.principal)
    if account is None:
        sys.exit(f"principal {args.principal} has no Ubisoft account -- register on the console first")

    if args.all:
        catalog = load_catalog(args.catalog)
        codes = [r["code"] for r in catalog.get("rewards", [])]
    else:
        codes = args.code
    if not codes:
        sys.exit("nothing to grant: pass --code one or more times, or --all")

    now = int(time.time())
    with conn:
        for code in codes:
            conn.execute(
                """INSERT INTO ubi_owned_rewards (account, code, platform_code, purchased_at)
                   VALUES (?, ?, 'PS3', ?)
                   ON CONFLICT (account, code, platform_code) DO NOTHING""",
                (account, code, now),
            )
    print(f"granted account {account} (principal {args.principal}): rewards {codes}")
    print("the game re-reads ownership over UplayWin.GetRewards at every boot")


def cmd_units_set(conn, args):
    if not principal_exists(conn, args.principal):
        sys.exit(f"no such principal: {args.principal} (see `grant.py principals`)")
    account = account_of(conn, args.principal)
    if account is None:
        sys.exit(f"principal {args.principal} has no Ubisoft account -- register on the console first")

    now = int(time.time())
    with conn:
        have = ubi_balance(conn, account)
        want = args.amount
        if have != want:
            conn.execute(
                """INSERT INTO ubi_ledger (account, at, delta, kind, note) VALUES (?, ?, ?, ?, ?)""",
                (account, now, want - have, LEDGER_GRANT, "set by an administrator (tools/grant.py)"),
            )
    print(f"account {account} (principal {args.principal}): balance set to {args.amount}")


def cmd_units_credit(conn, args):
    if not principal_exists(conn, args.principal):
        sys.exit(f"no such principal: {args.principal} (see `grant.py principals`)")
    account = account_of(conn, args.principal)
    if account is None:
        sys.exit(f"principal {args.principal} has no Ubisoft account -- register on the console first")

    now = int(time.time())
    note = args.note or "credited by an administrator (tools/grant.py)"
    with conn:
        conn.execute(
            """INSERT INTO ubi_ledger (account, at, delta, kind, note) VALUES (?, ?, ?, ?, ?)""",
            (account, now, args.delta, LEDGER_GRANT, note),
        )
    print(f"account {account} (principal {args.principal}): credited {args.delta:+d}")


def build_parser():
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--db", default=DEFAULT_DB, help=f"path to the player database (default: {DEFAULT_DB})")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("principals", help="list every principal on file").set_defaults(func=cmd_principals)

    priv = sub.add_parser("privilege", help="grant or list privileges").add_subparsers(
        dest="privilege_command", required=True
    )
    priv.add_parser("list", help="list known privilege identifiers").set_defaults(func=cmd_privilege_list)
    pg = priv.add_parser("grant", help="grant one or more privileges to a principal")
    pg.add_argument("--principal", type=int, required=True)
    pg.add_argument("--id", type=int, action="append", default=[], help="a privilege identifier; repeatable")
    pg.add_argument("--all", action="store_true", help="grant every known privilege")
    pg.set_defaults(func=cmd_privilege_grant)

    rew = sub.add_parser("reward", help="grant or list Uplay rewards").add_subparsers(
        dest="reward_command", required=True
    )
    rl = rew.add_parser("list", help="list reward codes in a catalog")
    rl.add_argument("--catalog", default=DEFAULT_CATALOG, help=f"default: {DEFAULT_CATALOG}")
    rl.set_defaults(func=cmd_reward_list)
    rg = rew.add_parser("grant", help="grant one or more rewards to a principal's account")
    rg.add_argument("--principal", type=int, required=True)
    rg.add_argument("--code", action="append", default=[], help="a reward code; repeatable")
    rg.add_argument("--all", action="store_true", help="grant every reward in the catalog")
    rg.add_argument("--catalog", default=DEFAULT_CATALOG, help=f"default: {DEFAULT_CATALOG}")
    rg.set_defaults(func=cmd_reward_grant)

    units = sub.add_parser("units", help="set or credit a principal's Uplay unit balance").add_subparsers(
        dest="units_command", required=True
    )
    us = units.add_parser("set", help="set the balance to an exact figure, not an increment")
    us.add_argument("--principal", type=int, required=True)
    us.add_argument("--amount", type=int, required=True)
    us.set_defaults(func=cmd_units_set)
    uc = units.add_parser("credit", help="add a signed delta to the balance")
    uc.add_argument("--principal", type=int, required=True)
    uc.add_argument("--delta", type=int, required=True, help="positive to add, negative to remove")
    uc.add_argument("--note", default="", help="recorded on the ledger row")
    uc.set_defaults(func=cmd_units_credit)

    return p


def main():
    args = build_parser().parse_args()
    conn = connect(args.db)
    try:
        args.func(conn, args)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
