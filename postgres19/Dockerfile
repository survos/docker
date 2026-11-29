# Shared dev Postgres 19: full-text search, BM25 ranking and vectors.
#
# Replaces timescale/timescaledb-ha for our use. We chose that image only for
# pg_textsearch (BM25) and pgvector; no database ever had a hypertable. Both
# extensions, and PostGIS, are now ordinary PGDG packages for PostgreSQL 19,
# from the same apt repository the official image already uses.
#
#   pg_textsearch  BM25 ranking (CREATE INDEX ... USING bm25)
#   pgvector       embeddings (vector, halfvec, HNSW / IVFFlat)
#   postgis        one database uses it
#
# Full-text search itself (tsvector / tsquery) is built into Postgres.
#
# The FROM tag is the version pin. The PGDG packages follow whatever is current
# when the image is built; `bin/start postgres19` reuses the built image, and
# `docker compose build postgres19` picks up newer extension releases.
FROM postgres:19.0-trixie

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
        postgresql-19-pg-textsearch \
        postgresql-19-pgvector \
        postgresql-19-postgis-3 \
        pgbackrest \
        ca-certificates \
 && rm -rf /var/lib/apt/lists/*

# pgBackRest (production backups; unused in dev unless a config is mounted at /etc/pgbackrest/pgbackrest.conf).

# pg_textsearch must be preloaded; pgvector and PostGIS do not need it.
CMD ["postgres", "-c", "shared_preload_libraries=pg_textsearch"]
