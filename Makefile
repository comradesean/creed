.PHONY: run build docker-build docker-up docker-down docker-logs

# Native, cross-platform: builds and runs the binary for whatever OS/arch
# `go` targets by default. Settings come from .env / flags as usual.
run:
	go run ./cmd/acbserver

build:
	go build -o bin/acbserver ./cmd/acbserver

docker-build:
	docker compose build

# Brings the server up in the background; RPCS3 needs ACB_ADVERTISE set in
# .env to the host's LAN IP first, since auto-detection sees the container's
# internal address instead. See docker-compose.yml.
docker-up:
	docker compose up -d --build

docker-down:
	docker compose down

docker-logs:
	docker compose logs -f
