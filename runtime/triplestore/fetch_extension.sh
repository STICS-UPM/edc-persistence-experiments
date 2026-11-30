#!/usr/bin/env bash
# Prepares the sources of the triplestore variant: downloads the SPARQL store extension at a
# pinned commit, applies the patches in patches/ (if any), copies the store extensions that
# mirror EDC's SQL stores into launchers/triplestore/src/main and the N1 tests of the test plan
# (tests/) into launchers/triplestore/src/test.
#
#   runtime/triplestore/fetch_extension.sh            # then: docker compose --profile triplestore ...
#
# Pinned commit: b83184d on branch fixes-2026-11-26 of STICS-UPM/triplestore-extension-connector.
# It already contains what patches 0001 and 0002 did (0bc31a9, meeting of 2026-11-25), the
# meta-subject layout of plan decision D52 (65188d4) and the Jackson results parser that fixes
# FN-16 (ed35d4f); those patches are kept in superseded/. It also accepts absolute IRIs as ids
# (FN-10a, 5d70751), gives data plane instances the runtime clock (FN-17, ec6dc55) and escapes
# SPARQL literals correctly (FN-11, 4f68836), also the JSON of the lease stores (FN-9, b83184d).
# The functional defects still open (FN-2 ... FN-5, FN-8, FN-10b-c, FN-12, FN-13) are NOT patched: the variant
# reproduces the extension as it is in the branch, so the functional check shows its state.
#
# Selected store extensions (the SQL BOM's counterparts): asset, policy definition, contract
# definition, contract negotiation (with agreements), transfer process, EDR index and cache,
# data plane instance. Left out: participant context and identity (not stores of the SQL BOM),
# the ODRE data plane interceptor and the sample vault seeder.
set -euo pipefail
shopt -s nullglob

REPO="${TRIPLESTORE_REPO:-https://github.com/STICS-UPM/triplestore-extension-connector.git}"
COMMIT="${TRIPLESTORE_COMMIT:-b83184d1a973bf86ea66f36e577a698035d9a463}"
HERE="$(cd "$(dirname "$0")" && pwd)"
TARGET="$HERE/../launchers/triplestore/src/main"
TESTS="$HERE/../launchers/triplestore/src/test"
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
echo "extension sources ready in launchers/triplestore/src/main ($(find "$TARGET/java" -name '*.java' | wc -l) files, $(find "$TESTS" -name '*.java' | wc -l) test files)"
