package org.eclipse.edc.extension.bench;

import org.eclipse.edc.extension.asset.SparqlAssetIndexStore;
import org.eclipse.edc.extension.common.lease.SparqlLeaseManager;
import org.eclipse.edc.extension.common.lease.SparqlStoreLease;
import org.eclipse.edc.extension.common.store.QueryBuilder;
import org.eclipse.edc.extension.common.store.StoreEntity;
import org.eclipse.edc.spi.result.StoreFailure;
import org.eclipse.edc.spi.types.TypeManager;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import java.time.Clock;
import java.time.Duration;
import java.util.List;
import java.util.Map;

import static org.eclipse.edc.extension.bench.Fixtures.ASSET_BASE;
import static org.eclipse.edc.extension.bench.Fixtures.ASSET_GRAPH;
import static org.eclipse.edc.extension.bench.Fixtures.EDC;
import static org.eclipse.edc.extension.bench.Fixtures.LEASE_BASE;
import static org.eclipse.edc.extension.bench.Fixtures.LEASE_GRAPH;
import static org.eclipse.edc.extension.bench.Fixtures.QUIET;
import static org.eclipse.edc.extension.bench.Fixtures.asset;
import static org.eclipse.edc.extension.bench.Fixtures.meta;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * N1 of the test plan for branch fixes-2026-11-26: the meta-subject layout of plan decision D52,
 * on an in-memory TDB2 dataset. Writes and existence checks go through the extension's store
 * classes; reads and deletes are checked by running the queries the store builds (QueryBuilder),
 * because the store's own findById cannot parse Jena's JSON results (FN-16, KnownDefectTest) and
 * deleteById reads the entity first. Free text has no quotes or line breaks (FN-11).
 */
class MetaSubjectTest {

    private InMemorySparqlClient client;
    private TypeManager typeManager;
    private SparqlAssetIndexStore assets;
    private SparqlStoreLease<Map> leaseStore;
    private SparqlLeaseManager leases;

    @BeforeEach
    void setUp() {
        client = new InMemorySparqlClient(QUIET);
        typeManager = Fixtures.typeManager();
        assets = new SparqlAssetIndexStore(client, typeManager, ASSET_GRAPH, ASSET_BASE, QUIET);
        leaseStore = new SparqlStoreLease<>(client, typeManager, LEASE_GRAPH, LEASE_BASE, QUIET,
                StoreEntity.CONTRACT_NEGOTIATION);
        leases = new SparqlLeaseManager(client, Clock.systemUTC());
    }

    @Test
    @DisplayName("T1 create an asset; the store's read query returns its JSON")
    void t1_createThenRead() {
        assertTrue(assets.create(asset("as-1", "version one")).succeeded());

        var jsons = readQuery(StoreEntity.ASSET, ASSET_GRAPH, ASSET_BASE, "as-1");

        assertEquals(1, jsons.size(), "the read query found " + jsons.size() + " JSON values");
        assertEquals("version one", typeManager.readValue(jsons.get(0),
                org.eclipse.edc.connector.controlplane.asset.spi.domain.Asset.class).getProperty("description"));
    }

    @Test
    @DisplayName("T2 update twice: one JSON left under <g:iri>, the latest")
    void t2_updateKeepsOneVersion() {
        assets.create(asset("as-1", "version one"));
        assertTrue(assets.updateAsset(asset("as-1", "version two")).succeeded());
        assertTrue(assets.updateAsset(asset("as-1", "version three")).succeeded());

        var jsons = client.values(EDC + "SELECT ?j WHERE { GRAPH <" + ASSET_GRAPH + "> { <"
                + meta(ASSET_GRAPH, ASSET_BASE, "as-1") + "> edc:json11Serialization ?j } }", "j");

        assertEquals(1, jsons.size(), "json11Serialization values under the meta-subject: " + jsons.size());
        assertTrue(jsons.get(0).contains("version three"));
        assertEquals(jsons, readQuery(StoreEntity.ASSET, ASSET_GRAPH, ASSET_BASE, "as-1"));
    }

    @Test
    @DisplayName("T3 exists is false, true after create, false after delete; duplicate create refused")
    void t3_existence() {
        var ask = EDC + "ASK { GRAPH <" + ASSET_GRAPH + "> { <" + meta(ASSET_GRAPH, ASSET_BASE, "as-1")
                + "> edc:json11Serialization ?j } }";
        assertFalse(client.ask(ask));

        assets.create(asset("as-1", "version one"));
        assertTrue(client.ask(ask));
        var duplicate = assets.create(asset("as-1", "version one"));
        assertTrue(duplicate.failed());
        assertEquals(StoreFailure.Reason.ALREADY_EXISTS, duplicate.reason());

        deleteQuery(StoreEntity.ASSET, ASSET_GRAPH, ASSET_BASE, "as-1");
        assertFalse(client.ask(ask));
        assertTrue(assets.create(asset("as-1", "again")).succeeded(), "create after delete");
    }

    @Test
    @DisplayName("T4 the store's delete query leaves no triple under <g:iri>")
    void t4_delete() {
        assets.create(asset("as-1", "version one"));

        deleteQuery(StoreEntity.ASSET, ASSET_GRAPH, ASSET_BASE, "as-1");

        assertTrue(readQuery(StoreEntity.ASSET, ASSET_GRAPH, ASSET_BASE, "as-1").isEmpty());
        assertFalse(client.ask("ASK { GRAPH ?g { <" + meta(ASSET_GRAPH, ASSET_BASE, "as-1") + "> ?p ?o } }"),
                "triples left under the meta-subject");
    }

    @Test
    @DisplayName("T5 lease store: written under <g:iri>, linked to <iri>, found by existsById and the read query")
    void t5_leaseStoreLayout() {
        saveLeased("cn-1", 600);

        assertTrue(client.ask(EDC + "ASK { GRAPH <" + LEASE_GRAPH + "> { <" + meta(LEASE_GRAPH, LEASE_BASE, "cn-1")
                + "> edc:unfoldedArtefact <" + LEASE_BASE + "cn-1> ; edc:json11Serialization ?j } }"));
        assertFalse(client.ask("ASK { GRAPH ?g { <" + LEASE_BASE + "cn-1> ?p ?o } }"),
                "the plain subject <iri> should carry no triples");
        assertTrue(leaseStore.existsById("cn-1"));
        var jsons = readQuery(StoreEntity.CONTRACT_NEGOTIATION, LEASE_GRAPH, LEASE_BASE, "cn-1");
        assertEquals(1, jsons.size(), "the read query found " + jsons.size() + " JSON values (FN-15)");
        assertEquals("cn-1", typeManager.readValue(jsons.get(0), Map.class).get("id"));
    }

    @Test
    @DisplayName("T6 lease by state lands on <g:iri>; saving again releases it")
    void t6_leaseByState() {
        saveLeased("cn-1", 600);

        // The ids it returns are parsed with SparqlResultsJson (FN-16): only the lease itself is checked.
        leases.acquireByState(LEASE_GRAPH, "600", 10, "bench", Duration.ofSeconds(60));

        assertTrue(hasLeaseToken(meta(LEASE_GRAPH, LEASE_BASE, "cn-1")), "no lease on the meta-subject");
        saveLeased("cn-1", 700);
        assertFalse(hasLeaseToken(meta(LEASE_GRAPH, LEASE_BASE, "cn-1")), "save should drop the lease triples");
    }

    @Test
    @DisplayName("T7 lease by id with entityIri(id) acts on <g:iri>")
    void t7_leaseById() {
        saveLeased("cn-1", 600);
        var subject = leaseStore.entityIri("cn-1");
        assertEquals(meta(LEASE_GRAPH, LEASE_BASE, "cn-1"), subject);

        assertTrue(leases.acquireForEntity(LEASE_GRAPH, subject, "bench", Duration.ofSeconds(60)));
        assertTrue(hasLeaseToken(subject));
        assertFalse(leases.acquireForEntity(LEASE_GRAPH, subject, "other", Duration.ofSeconds(60)),
                "a second owner must not get a live lease");

        leases.breakLease(LEASE_GRAPH, subject, null);
        assertFalse(hasLeaseToken(subject));
    }

    /** The query AbstractSparqlStore.internalFindById sends, run on the raw dataset. */
    private List<String> readQuery(StoreEntity entity, String graph, String base, String id) {
        return client.values(new QueryBuilder(entity).findById(graph, base + id), "json");
    }

    /** The update AbstractSparqlStore.internalDelete sends. */
    private void deleteQuery(StoreEntity entity, String graph, String base, String id) {
        client.sparqlUpdate(new QueryBuilder(entity).deleteById(graph, base + id));
    }

    /** As the stores should call it: JSON escaped with sparqlString (the fix proposed for FN-9). */
    private void saveLeased(String id, int state) {
        var json = typeManager.writeValueAsString(Map.of("id", id, "state", state));
        leaseStore.internalUpsertLease(id, leaseStore.escapeLiteral(json), state, System.currentTimeMillis(), null);
    }

    private boolean hasLeaseToken(String subject) {
        return client.ask(EDC + "ASK { GRAPH <" + LEASE_GRAPH + "> { <" + subject + "> edc:leaseToken ?t } }");
    }
}
