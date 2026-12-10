#!/usr/bin/env bash
# Prepares the sources of the triplestore variant: downloads the SPARQL store extension at a
# pinned commit, applies the patches in patches/ (if any), copies the store extensions that
# mirror EDC's SQL stores into launchers/triplestore/src/main and the N1 tests of the test plan
# (tests/) into launchers/triplestore/src/test.
#
#   runtime/triplestore/fetch_extension.sh            # then: docker compose --profile triplestore ...
#   runtime/triplestore/fetch_extension.sh --rdf      # the triplestore-rdf variant (D92)
#
# Pinned commit: 70eb693 on branch fixes-2026-11-26 of STICS-UPM/triplestore-extension-connector.
# It already contains what patches 0001 and 0002 did (0bc31a9, meeting of 2026-11-25), the
# meta-subject layout of plan decision D52 (65188d4) and the Jackson results parser that fixes
# FN-16 (ed35d4f); those patches are kept in superseded/. It also accepts absolute IRIs as ids
# (FN-10a, 5d70751), gives data plane instances the runtime clock (FN-17, ec6dc55), escapes
# SPARQL literals correctly (FN-11, 4f68836) and the JSON of the lease stores (FN-9, b83184d).
# Fixes of 2026-12-01: the lease poll matches the stored state, type and pending (FN-8, f3bf329);
# listings apply filter, sort and paging, and countAssets counts (FN-2, FN-3, 46c91d0); leases
# by id use the meta-subject (FN-10b, b1ea20c); transfers keep the fields EDC hides from JSON and
# index the correlation id (FN-20, FN-13, 7260d28); the asset store is also the
# DataAddressResolver (FN-21, 6831e35); policy delete returns the entity (FN-4, 70eb693).
# With them the functional check gives the same result on the triplestore as in memory.
# Still open, none on the measured paths: FN-5 (error codes), FN-10c, FN-18 and FN-19 (not used
# by this runtime: participant stores are left out and the contract definition graph is set in
# docker-compose.yml).
#
# Selected store extensions (the SQL BOM's counterparts): asset, policy definition, contract
# definition, contract negotiation (with agreements), transfer process, EDR index and cache,
# data plane instance. Left out: participant context and identity (not stores of the SQL BOM),
# the ODRE data plane interceptor and the sample vault seeder.
set -euo pipefail
shopt -s nullglob

REPO="${TRIPLESTORE_REPO:-https://github.com/STICS-UPM/triplestore-extension-connector.git}"
HERE="$(cd "$(dirname "$0")" && pwd)"
# --rdf (D92): the triplestore-rdf variant, branch rdf-triples of the same repository, which also
# writes each entity as RDF triples (on with edc.triplestore.rdf.enabled, set in docker-compose.yml).
LAUNCHER=triplestore
COMMIT="${TRIPLESTORE_COMMIT:-70eb693a40113f23dd4c434b74b4c306c46853fc}"
if [ "${1:-}" = "--rdf" ]; then
  LAUNCHER=triplestore-rdf
  COMMIT="${TRIPLESTORE_RDF_COMMIT:-f492f325018c7220b25c50b2c2390f7d99442271}"
fi
TARGET="$HERE/../launchers/$LAUNCHER/src/main"
TESTS="$HERE/../launchers/$LAUNCHER/src/test"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

# A full clone: the commit may sit on a branch other than the default one.
git clone --quiet "$REPO" "$WORK/ext"
git -C "$WORK/ext" checkout --quiet "$COMMIT"
for patch in "$HERE"/patches/*.patch; do
  git -C "$WORK/ext" apply --whitespace=nowarn "$patch"
  echo "applied $(basename "$patch")"
done

rm -rf "$TARGET"
mkdir -p "$TARGET/java/org/eclipse/edc/extension" "$TARGET/resources/META-INF/services"
SRC="$WORK/ext/src/main/java/org/eclipse/edc/extension"
for pkg in common asset policy contract transfer edr dataplane; do
  cp -r "$SRC/$pkg" "$TARGET/java/org/eclipse/edc/extension/"
done

cat > "$TARGET/resources/META-INF/services/org.eclipse.edc.spi.system.ServiceExtension" <<'EOF'
org.eclipse.edc.extension.asset.SparqlAssetIndexStoreExtension
org.eclipse.edc.extension.policy.SparqlPolicyDefinitionStoreExtension
org.eclipse.edc.extension.contract.definition.SparqlContractDefinitionStoreExtension
org.eclipse.edc.extension.contract.negotiation.SparqlContractNegotiationStoreExtension
org.eclipse.edc.extension.transfer.SparqlTransferProcessStoreExtension
org.eclipse.edc.extension.edr.cache.SparqlEndpointDataReferenceCacheStoreExtension
org.eclipse.edc.extension.edr.entry.SparqlEndpointDataReferenceEntryIndexStoreExtension
org.eclipse.edc.extension.dataplane.SparqlDataplaneInstanceStoreExtension
EOF

rm -rf "$TESTS"
mkdir -p "$TESTS"
cp -r "$HERE/tests/java" "$TESTS/"

{
  echo "repository: $REPO"
  echo "commit: $COMMIT"
  for patch in "$HERE"/patches/*.patch; do
    echo "patch: $(basename "$patch") sha256 $(sha256sum "$patch" | cut -d' ' -f1)"
  done
} > "$TARGET/SOURCE.txt"
echo "extension sources ready in launchers/$LAUNCHER/src/main ($(find "$TARGET/java" -name '*.java' | wc -l) files, $(find "$TESTS" -name '*.java' | wc -l) test files)"
