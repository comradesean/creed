# The Python server on Linux and in Docker

**Open:** run the tests on Linux, mend what fails, then write the image and the compose file for the Python server.
The owner put it off on 2026-12-25. Nothing of it was tried yet.

## Why it waits

The PC has Windows with WSL but no Linux in it, and no Docker. Neither could be installed then. The server runs on
Windows without them. Docker files that nobody has tried would promise something, so none were written. The present
`Dockerfile`, `docker-compose.yml` and `.dockerignore` belong to the Go server.

## What is needed

One of these:

- a Linux in WSL with Docker's engine in it: a download of about 1 GB, and Windows may want a restart
- any other Linux machine with Docker

## Steps

1. **Run the full test suite on Linux**, with Python 3.12 or newer, in a copy of the repository. In WSL that has to be
   in its own file system and not under `/mnt/c`. Expected: all pass, and the tests on file links are not skipped.
   Write down each failure before mending it.
2. **Mend what fails**, each with a test that also runs on Windows where that is possible.
3. **Write the three files and their test** by the rules below, and build the image.
4. **Try it in the container:** `check`, `serve` and `status --check`, and `simulate --server` from beside it.
   Expected: exit code 0 each. `docker stop` ends the server in under 5 seconds, with `server.stopped` in the log.
5. **Search the image** for `.env`, databases, captures and Ubisoft's package files. Expected: none.
6. **Run all checks** on Windows and on Linux: pytest, mypy, `ruff check`, `ruff format --check` and
   `python -m acb docs --check`.
7. **Commit** as `server: run on Linux`. Add Docker to [the guide](../../docs/running.md), and take out there, in the
   README and in [go-parity.md](../../research/notes/go-parity.md) that it was not tried.

## Rules for the image, `Dockerfile`

- `python:3.12-slim-bookworm`, with the package installed by `pip install --no-deps .`. The assets are in the image.
- A user of its own, without a password.
- Port 80 without root: `setcap cap_net_bind_service=+ep` on the image's Python.
- `ENTRYPOINT ["python", "-m", "acb"]` and `CMD ["serve", "--config", "/srv/acb/acb.toml"]`.
- `STOPSIGNAL SIGTERM`.
- The health check is `python -m acb status --check`, **with a generous time limit**. The command took up to 4.6
  seconds on the owner's PC, as Python has to start and load the whole server.
- To settle when it is written, found by reading only: a relative path in `acb.toml` starts at the folder of that file,
  so `assets` there has to name the folder in the image. And `status` needs the same `--config` as `serve`, or it looks
  for `runs` in the wrong place.

## Rules for `docker-compose.yml`

- One service, as the Python server is one program.
- **`network_mode: host`**, so on Linux only. Behind Docker's own network the server sees all players at one address.
  That breaks the introduction of two players ([Known rough edges](../../docs/README.md#status)), and would put all of
  them under the limits for one address.
- `restart: unless-stopped`.
- `read_only: true`, with a `tmpfs` for `/tmp`.
- `cap_drop: [ALL]` and `cap_add: [NET_BIND_SERVICE]`.
- `mem_limit: 512m`.
- One folder of the host, `/srv/acb`, holds `acb.toml`, `data` and `runs`.
- **No recording of the traffic.** The present file starts the Go server with `-capture`, so each start records login
  tickets into `ref/captures`. That was read, not tried.

## Rules for `.dockerignore`

- It keeps out `data`, `runs`, `ref`, `runtime/data`, `runtime/logs`, `runtime/assets/uplay/content`,
  `runtime/assets/uplay/package-original`, `.env`, `acb.toml` and `.git`.
- `tests/test_docker_files.py` reads it, and fails if one of them is missing.
- **`runtime/data` is the old, private database.** The present file seems to let it into the build stage, as its
  `data/` and `*.sqlite` stand for the top folder only. That was read, not tried.

## What earlier work left untried on Linux

- **The tests on file links**, which make a symbolic link there and a junction on Windows: `tests/links.py`,
  `tests/log/test_runs.py` and `tests/log/test_viewer.py`.
- **`tests/web`**, which connects from the loopback addresses 127.0.0.2 and up, and relies on small send buffers. One
  test in `tests/test_app.py` uses 127.0.0.2 too.
- **`os.replace`** on a file that another program is reading, for `status.json` (`src/acb/status_file.py`) and for the
  overlay's files (`src/acb/overlay/build.py`).
- **The signals at a stop**, SIGINT and SIGTERM.
- **`status --follow`**, which clears the window.
