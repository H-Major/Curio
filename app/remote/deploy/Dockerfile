# Build with the repository root as context. The station never needs the
# Python application, its runtime directory or a developer's installed tools.
FROM golang:1.26-bookworm AS go
FROM node:22-bookworm AS build
COPY --from=go /usr/local/go /usr/local/go
ENV PATH=/usr/local/go/bin:$PATH
RUN apt-get update && apt-get install -y --no-install-recommends python3 ca-certificates \
    && rm -rf /var/lib/apt/lists/* && corepack enable
WORKDIR /src/app/frontend
COPY app/frontend/package.json app/frontend/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
WORKDIR /src/app/remote
COPY app/remote/go.mod app/remote/go.sum ./
RUN go mod download
WORKDIR /src
COPY app/frontend app/frontend
COPY app/remote app/remote
RUN python3 app/remote/build_remote.py site \
    && install -d -o 65532 -g 65532 -m 0700 /state/relay

FROM scratch
COPY --from=build /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/ca-certificates.crt
COPY --from=build /src/app/remote/bin/curio-relay /usr/local/bin/curio-relay
COPY LICENSE.txt NOTICE THIRD_PARTY_NOTICES.md /usr/share/doc/curio/
COPY license /usr/share/doc/curio/license
COPY --from=build --chown=65532:65532 /state /state
USER 65532:65532
WORKDIR /state/relay
EXPOSE 8443/tcp
ENTRYPOINT ["/usr/local/bin/curio-relay"]
CMD ["serve"]
