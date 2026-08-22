# syntax=docker/dockerfile:1

# Build stage. The player database driver (modernc.org/sqlite) is pure Go, so
# CGO stays off and the binary is a single static executable -- nothing else
# from this stage crosses into the runtime image.
FROM golang:1.26-bookworm AS build
WORKDIR /src

COPY go.mod go.sum ./
RUN go mod download

COPY . .
RUN CGO_ENABLED=0 GOOS=linux go build -trimpath -ldflags="-s -w" -o /out/acbserver ./cmd/acbserver

# Runtime stage. Distroless rather than scratch: it ships a non-root user and
# /etc/passwd entry, which a static binary otherwise has no way to get.
FROM gcr.io/distroless/static-debian12:nonroot
WORKDIR /app

COPY --from=build /out/acbserver /app/acbserver
COPY assets /app/assets
COPY docs /app/docs

# State that must survive a container replacing this one -- the player
# database, the built settings archive, logs, packet captures -- is not baked
# in here. It comes from the volumes docker-compose.yml mounts over /app.

# 8080 rather than the binary's own :80 default: the distroless nonroot user
# cannot bind a privileged port, and there is no reason to ask it to when
# compose can map the host's 80 to this instead.
EXPOSE 8080/tcp
EXPOSE 21030/udp
EXPOSE 21031/udp

ENTRYPOINT ["/app/acbserver"]
CMD ["-http=:8080"]
