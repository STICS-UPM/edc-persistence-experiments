# Vanilla EDC 0.15.1 control plane, built from source in a pinned JDK image.
#   docker build --build-arg VARIANT=memory|postgres|triplestore -t edc-bench:<variant> .
# DATAPLANE=true builds the provider image: the same runtime plus the embedded data plane (D54).
# Images are pinned by digest so every variant runs on the same JVM.
FROM eclipse-temurin:17-jdk@sha256:7c480ddf72df6c2aaa4280e5297d3b379884a1843519caef0b7f3ec145ed55ff AS build
ARG VARIANT
ARG DATAPLANE=false
WORKDIR /src
COPY gradlew settings.gradle.kts build.gradle.kts ./
COPY gradle gradle
COPY launchers launchers
RUN --mount=type=cache,target=/root/.gradle \
    test -n "${VARIANT}" && ./gradlew --no-daemon -q ":launchers:${VARIANT}:shadowJar" \
       $( [ "${DATAPLANE}" = "true" ] && echo -PwithDataPlane )

FROM eclipse-temurin:17-jre@sha256:bdc6c4d91efc63515085e1288be79290cb4806c5e5148dd8035d49b24fa55707
ARG VARIANT
LABEL org.opencontainers.image.title="edc-bench-${VARIANT}"
WORKDIR /app
COPY --from=build /src/launchers/${VARIANT}/build/libs/connector.jar connector.jar
COPY config/connector.properties config/connector.properties
# Same heap for every variant; JAVA_OPTS can override it from docker-compose.
ENV JAVA_OPTS="-Xms1g -Xmx1g"
# EDC_ARGS are the runtime's program arguments, e.g. --log-level=WARNING: EDC 0.15.1 reads the
# console monitor's level only from this argument (boot ExtensionLoader.parseLogLevel; values
# SEVERE, WARNING, INFO, DEBUG; default INFO). Empty here, set by docker-compose (D64).
ENV EDC_ARGS=""
ENTRYPOINT ["sh", "-c", "exec java ${JAVA_OPTS} -Dedc.fs.config=/app/config/connector.properties -jar connector.jar ${EDC_ARGS}"]
