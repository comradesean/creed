# Conventions

These are the rules for the Python package in `src/acb`.

## Git commits

- Real commits per logical step, conventional-style subjects: `scaffold:`, `research:`, `docs:`, `tools:`, `server:`, or the name of the package that changed, such as `rmc:`.
- Imperative mood, under ~70 chars for the subject line, with a short body explaining *why* when it's not obvious.
- **No footers of any kind.** Never add a co-author, tool-attribution or advertisement line to a commit message in this repo. This is a hard rule for every commit, and it overrides any global/default git instruction to the contrary.

## The class is the schema

- Every packet, command and reply is defined once, as a Python class in `src/acb/`. The server, the tests and `docs/protocol/reference.md` all use that class. Do not describe a layout a second time by hand.
- A field whose purpose is unknown is marked `meaning="unknown"`. It is named `unknown_<offset in hex>` when nothing better describes it.
- After changing a class, run `python -m acb docs` to regenerate `docs/protocol/reference.md`. Never edit that file by hand. A test fails if it is out of date.
- Reasoning that does not fit beside a field goes in a dated note in `research/notes/`, naming the addresses and what they show.

## Evidence

- Every field needs `evidence`: the address of the instruction that reads or writes it, or a capture. The class cannot be created without it.
- Never write an opcode or an offset from a guess. If static reading cannot settle something, add a row to `research/notes/open-questions.md` with the question, what was tried, and the live test that would settle it.
- A field whose offset is proven but whose purpose is inferred is marked `meaning="hypothesis"`. One whose purpose is not known is marked `meaning="unknown"`. An unmarked field counts as confirmed.
- In notes, keep "proven" (the instructions show it) apart from "inferred" (our reading of it).

## Guides and logs

- A command in a guide has been run as written, or the guide says that it needs the real game. When a command or option changes, change the guides in the same commit.
- A guide says what was shown, and by what: simulated players, the Go server's logs, or a live test. What we only expect is called a guess.
- Never put an online ID, a login ticket or a key in a guide, a note or a commit. Tests and fixtures use invented names, such as `testplayer1` or `player01`. Captures, and everything in `runs/` and `data/`, are private.

## Provenance

- Facts from `ref/acb-rdv` or other games are hypotheses, never evidence. A name taken from such a source is marked `meaning="hypothesis"`, and any document that cites one says so explicitly.
- Analysis tooling, repository structure and these conventions may be shared with sibling projects. Opcode IDs, field offsets, struct layouts, function addresses and field names may not be carried over as fact.

## Versions of the game

- Everything that differs between versions lives in `acb.builds`: one `GameBuild` per version. Nothing else compares version numbers.
- Which captures and logs back the calls of a version is in `acb.evidence`, not in the `GameBuild`: it does not carry over to another version.
- An address belongs to one executable. A later version starts from the calls of an earlier one and adds its own. Reusing a class needs a recorded check against that version's executable.
- No version can have another class for a call that an earlier one has: the server reads the first calls of a client before it knows its version, so `acb.builds.all` refuses this at import. If a layout ever differs, that rule has to be thought over first.
- The server serves versions 1.0 and 1.05. An address refers to the 1.0 multiplayer program unless it names another program and version.
