.PHONY: run run-game run-uplay build build-game build-uplay docker-build docker-up docker-down docker-logs

# Native, cross-platform: two processes, side by side. Two terminals is the
# honest version of this; `make run` below backgrounds both for convenience.
# Settings come from .env / flags as usual.
run-game:
	go run ./cmd/acbserver

run-uplay:
	go run ./cmd/uplayserver

# Convenience: both at once, backgrounded, Ctrl-C stops both. Prefer
# run-game/run-uplay in separate terminals when you want to see each one's
# output on its own, or restart one without the other.
run:
	go run ./cmd/acbserver & go run ./cmd/uplayserver & wait

build-game:
	go build -o bin/acbserver ./cmd/acbserver

build-uplay:
	go build -o bin/uplayserver ./cmd/uplayserver

build: build-game build-uplay

docker-build:
	docker compose build

# Brings both services up in the background; RPCS3 needs ACB_ADVERTISE set in
# .env to the host's LAN IP first, since auto-detection sees each container's
# internal address instead. See docker-compose.yml.
docker-up:
	docker compose up -d --build

docker-down:
	docker compose down

docker-logs:
	docker compose logs -f
