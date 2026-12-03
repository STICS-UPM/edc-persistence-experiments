# Apache Jena Fuseki 6.2.0 (TDB2), the triplestore of the measurements (plan decision D32).
# Built from Apache's release tarball, checked against its published SHA-512, on a pinned
# Java 21 runtime (Fuseki 6 needs Java 21; the connector stays on Java 17).
#   docker build -t edc-bench:fuseki runtime/fuseki
FROM eclipse-temurin:21-jre@sha256:d77e090ae1f6970c047b443c6f0a6c1358b0426d44432bb5a7753408cd43de0d
ARG FUSEKI_VERSION=6.2.0
# From https://archive.apache.org/dist/jena/binaries/apache-jena-fuseki-6.2.0.tar.gz.sha512
ARG FUSEKI_SHA512=ba65f5867d2d4741b2ed9e2af5a0d4fbb447909894ab2a0c6bc4dac8997f4fe339c87b13c48d45d054977769f0f8bf763ea346b1f7792d5cdc458041bd43a132
WORKDIR /opt
RUN curl -fsSLo fuseki.tar.gz \
      "https://archive.apache.org/dist/jena/binaries/apache-jena-fuseki-${FUSEKI_VERSION}.tar.gz" \
 && echo "${FUSEKI_SHA512}  fuseki.tar.gz" | sha512sum -c - \
 && tar xzf fuseki.tar.gz && rm fuseki.tar.gz \
 && mv "apache-jena-fuseki-${FUSEKI_VERSION}" fuseki
# Fuseki 6 does not create the TDB2 directory given with --loc; it stops with
# "Directory does not exist: /data/edc" (seen 2026-11-30, test plan N0.4).
RUN mkdir -p /data/edc
WORKDIR /opt/fuseki
EXPOSE 3030
# One TDB2 dataset "edc" with query and update endpoints. Every `up` starts from an empty
# store, like the PostgreSQL container (the compose file mounts an anonymous volume on
# /data/edc, removed by `down -v`). Default Fuseki configuration otherwise.
ENTRYPOINT ["sh", "-c", "exec ./fuseki-server --tdb2 --loc=/data/edc --update /edc"]
