FROM rust:1.90-slim-bookworm AS build

RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /src/sparrow

# Commit untuk tag v0.3.0
RUN git init . \
    && git fetch --depth 1 https://github.com/JeroenGar/sparrow.git c5e64b3b7a0e102de851f44c1f8dd2520a30633b \
    && git checkout FETCH_HEAD

COPY Cargo.lock .
RUN cargo build --release --locked --features only_final_svg --bin sparrow

# Stage untuk mengetes worker Python
FROM python:3.13-slim-bookworm AS test
COPY --from=build /src/sparrow/target/release/sparrow /usr/local/bin/sparrow
WORKDIR /worker
COPY requirements.txt requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-dev.txt
COPY pytest.ini ./
COPY app ./app
COPY tests ./tests
CMD ["pytest", "-q"]

# Image worker antrean: docker build --target celery worker
FROM python:3.13-slim-bookworm AS celery
COPY --from=build /src/sparrow/target/release/sparrow /usr/local/bin/sparrow
WORKDIR /worker
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
WORKDIR /worker/app
USER nobody
CMD ["celery", "-A", "tasks", "worker", "--loglevel=info", "--concurrency=1"]

# Image runtime Sparrow
FROM debian:bookworm-slim
COPY --from=build /src/sparrow/target/release/sparrow /usr/local/bin/sparrow
WORKDIR /work
ENTRYPOINT ["sparrow"]