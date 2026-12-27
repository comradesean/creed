"""The `check` command: what would stop `serve`, and what the owner should know."""

from collections.abc import Callable

from acb.config import Config
from acb.formats.catalog import Catalog
from acb.formats.npticket import Trust
from acb.own_command import own_command
from acb.startup import (
    StartError,
    catalog_file,
    missing_content,
    missing_settings,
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

ERROR = "error: "
NOTE = "note: "

_TRUST_NOTES = {
    Trust.OFF: "PSN tickets are not checked, so anyone can log in under any name",
    Trust.LOG: "a PSN ticket with a wrong signature is only logged, so anyone can log in under "
    "any name. So is one for a title that is not in server.titles: {titles}",
    Trust.ENFORCE: "a player needs a valid PSN ticket issued by {issuers}. It must be for a title "
    "in server.titles: {titles}. All others are refused, "
    "also those with a PlayStation if there is no key for this game in psn_keys, in the folder of "
    "server.data",
}


def check(config: Config) -> list[str]:
    """The problems found, one line each. Those that begin with `ERROR` would stop `serve`.

    It opens each port for a moment, so a server that is running has its own reported as in use.
    """
    lines = []

    issuers: list[str] = []

    def try_tickets() -> None:
        issuers.extend(ticket_checker(config).issuers)

    def try_settings() -> None:
        for build, folder in missing_settings(config, settings_archives(config)).items():
            lines.append(
                f"{NOTE}there is no {folder}, so version {build} of the game gets no settings "
                "archive"
            )

    catalog = Catalog()

    def try_catalog() -> None:
        nonlocal catalog
        found = uplay_catalog(config)
        if found is None:
            file = catalog_file(config)
            lines.append(f"{NOTE}there is no {file}, so no Uplay action earns units")
        else:
            catalog = found

    def try_content() -> None:
        if missing := missing_content(config, catalog):
            lines.append(
                f"{NOTE}the Uplay overlay lacks {len(missing)} of its files, the first is "
                f"{missing[0]}. This makes them: {own_command('overlay build', config.named)}"
            )

    def try_news() -> None:
        _, notes = news_file(config)
        lines.extend(f"{NOTE}{note}" for note in notes)

    attempts: tuple[Callable[[], object], ...] = (
        lambda: try_runs(config),
        lambda: try_data(config),
        try_settings,
        lambda: privacy_text(config),
        try_tickets,
        try_catalog,
        try_content,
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
    if trust is Trust.ENFORCE and not issuers:
        return lines  # the error about the keys has told more
    note = _TRUST_NOTES[trust].format(issuers=", ".join(issuers), titles=", ".join(config.titles))
    lines.append(f'{NOTE}server.ticket_trust is "{trust}": {note}')
    if config.credential_edits and trust is not Trust.ENFORCE:
        lines.append(
            f"{NOTE}uplay.credential_edits is true, so whoever logs in under a player's name can "
            "take over the Ubisoft account that the player is signed in to"
        )
    return lines
