FROM golang:1.27.1 AS build

WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY cmd ./cmd
COPY internal ./internal
RUN CGO_ENABLED=0 go build -trimpath -ldflags='-s -w' -o /out/mobe-tailcat ./cmd/mobe-tailcat
RUN mkdir -p /runtime/var/lib/mobe-tailcat && chown 65532:65532 /runtime/var/lib/mobe-tailcat

FROM gcr.io/distroless/static-debian12:nonroot

COPY --from=build /out/mobe-tailcat /usr/local/bin/mobe-tailcat
COPY --from=build --chown=65532:65532 /runtime/var/lib/mobe-tailcat /var/lib/mobe-tailcat
USER 65532:65532
VOLUME ["/var/lib/mobe-tailcat"]
ENTRYPOINT ["/usr/local/bin/mobe-tailcat"]
