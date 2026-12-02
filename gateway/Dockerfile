FROM golang:1.24-alpine AS build
WORKDIR /src
COPY go.mod *.go ./
RUN CGO_ENABLED=0 go build -trimpath -o /relay-gateway .

FROM scratch
COPY --from=build /relay-gateway /relay-gateway
USER 10001
ENTRYPOINT ["/relay-gateway"]
