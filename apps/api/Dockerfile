FROM node:22-alpine AS web
WORKDIR /app
COPY package.json package-lock.json* ./
COPY apps/web/package.json apps/web/package.json
RUN npm install
COPY apps/web apps/web
RUN npm run build:web

FROM rust:1.94-slim-bookworm AS api
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends pkg-config ca-certificates libssl-dev && rm -rf /var/lib/apt/lists/*
COPY Cargo.toml Cargo.lock* ./
COPY apps/api/Cargo.toml apps/api/Cargo.toml
COPY apps/api apps/api
RUN cargo build --release -p infofetcher-api

FROM debian:bookworm-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates poppler-utils tesseract-ocr tesseract-ocr-eng tesseract-ocr-chi-sim && rm -rf /var/lib/apt/lists/*
COPY --from=api /app/target/release/infofetcher-api /usr/local/bin/infofetcher-api
COPY --from=web /app/apps/web/dist /app/apps/web/dist
ENV WEB_DIST_DIR=/app/apps/web/dist
EXPOSE 8080
CMD ["infofetcher-api", "serve"]
