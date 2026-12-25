"""The `check` command: what would stop `serve`, and what the owner should know."""

from collections.abc import Callable

from acb.app import (
    StartError,
    catalog_file,
    news_file,
    open_http,
    open_udp,
    privacy_text,
    settings_archives,
    ticket_checker,
    try_data,
    try_runs,
    uplay_catalog,
)
from acb.config import Config
from acb.formats.npticket import Trust

ERROR = "error: "
NOTE = "note: "

_TRUST_NOTES = {
    Trust.OFF: "PSN tickets are not checked, so anyone can log in under any name",
    Trust.LOG: "a PSN ticket with a wrong signature is only logged, so anyone can log in under "
    "any name",
    Trust.ENFORCE: "tickets of issuers other than RPCN are admitted unchecked, so a forged one can "
    "name any player. So far a refused ticket is only logged, and does not stop the login",
}


def check(config: Config) -> list[str]:
    """The problems found, one line each. Those that begin with `ERROR` would stop `serve`.

    It opens each port for a moment, so a server that is running has its own reported as in use.
    """
    lines = []

    def try_catalog() -> None:
        if uplay_catalog(config) is None:
            file = catalog_file(config)
            lines.append(f"{NOTE}there is no {file}, so no Uplay action earns units")

    def try_news() -> None:
        _, notes = news_file(config)
        lines.extend(f"{NOTE}{note}" for note in notes)

    attempts: tuple[Callable[[], object], ...] = (
        lambda: try_runs(config),
        lambda: try_data(config),
        lambda: settings_archives(config),
        lambda: privacy_text(config),
        lambda: ticket_checker(config),
        try_catalog,
        try_news,
        lambda: open_udp(config, "login_port").close(),
        lambda: open_udp(config, "secure_port").close(),
        lambda: open_http(config, {}).stop(),
    )
    for attempt in attempts:
        try:
            attempt()
        except StartError as error:
            lines.append(f"{ERROR}{error}")
    trust = Trust(config.ticket_trust)
    lines.append(f'{NOTE}server.ticket_trust is "{trust}": {_TRUST_NOTES[trust]}')
    return lines
