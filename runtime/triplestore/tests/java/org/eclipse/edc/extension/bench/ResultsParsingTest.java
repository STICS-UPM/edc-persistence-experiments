package org.eclipse.edc.extension.bench;

import org.eclipse.edc.extension.asset.SparqlAssetIndexStore;
import org.eclipse.edc.extension.common.lease.SparqlLeaseManager;
import org.eclipse.edc.extension.common.lease.SparqlStoreLease;
import org.eclipse.edc.extension.common.store.StoreEntity;
import org.eclipse.edc.spi.types.TypeManager;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import java.time.Clock;
import java.time.Duration;
import java.util.Map;

import static org.eclipse.edc.extension.bench.Fixtures.ASSET_BASE;
import static org.eclipse.edc.extension.bench.Fixtures.ASSET_GRAPH;
import static org.eclipse.edc.extension.bench.Fixtures.LEASE_BASE;
import static org.eclipse.edc.extension.bench.Fixtures.LEASE_GRAPH;
import static org.eclipse.edc.extension.bench.Fixtures.QUIET;
import static org.eclipse.edc.extension.bench.Fixtures.asset;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * FN-16, fixed in ed35d4f (SparqlResultsJson reads the results with Jackson): reads, listings and
 * leases by state through the stores' own API. Before the fix all of these failed.
 */
class ResultsParsingTest {

    private InMemorySparqlClient client;
    private TypeManager typeManager;
    private SparqlAssetIndexStore assets;

    @BeforeEach
    void setUp() {
        client = new InMemorySparqlClient(QUIET);
        typeManager = Fixtures.typeManager();
        assets = new SparqlAssetIndexStore(client, typeManager, ASSET_GRAPH, ASSET_BASE, QUIET);
    }

    @Test
    @DisplayName("T9a FN-16: the asset store's findById returns a stored asset")
    void t9a_findById() {
        assets.create(asset("as-1", "plain text"));
        assertNotNull(assets.findById("as-1"), "SparqlResultsJson looks for \"value\":\" but Jena writes \"value\": \"");
    }

    @Test
    @DisplayName("T9c FN-16: listing assets returns the stored asset")
    void t9c_queryAssets() {
        assets.create(asset("as-1", "plain text"));
        assertEquals(1, assets.queryAssets(org.eclipse.edc.spi.query.QuerySpec.none()).count());
    }

    @Test
    @DisplayName("T9b FN-16: acquireByState returns the ids it leased")
    void t9b_acquireByStateIds() {
        var store = new SparqlStoreLease<Map>(client, typeManager, LEASE_GRAPH, LEASE_BASE, QUIET,
                StoreEntity.CONTRACT_NEGOTIATION);
        var json = typeManager.writeValueAsString(Map.of("id", "cn-1", "state", 600));
        store.internalUpsertLease("cn-1", store.escapeLiteral(json), 600, System.currentTimeMillis(), null);
        var leased = new SparqlLeaseManager(client, Clock.systemUTC())
                .acquireByState(LEASE_GRAPH, "600", 10, "bench", Duration.ofSeconds(60));
        assertEquals(1, leased.size(), "leased ids: " + leased);
    }

    @Test
    @DisplayName("T9d FN-16: asset round trip through the store API: create, read, update, read, delete, read")
    void t9d_assetRoundTrip() {
        assertTrue(assets.create(asset("as-1", "version one")).succeeded());
        assertEquals("version one", assets.findById("as-1").getProperty("description"));
        assertTrue(assets.updateAsset(asset("as-1", "version two")).succeeded());
        assertEquals("version two", assets.findById("as-1").getProperty("description"));
        var deleted = assets.deleteById("as-1");
        assertTrue(deleted.succeeded(), "delete: " + deleted.getFailureDetail());
        assertEquals("as-1", deleted.getContent().getId());
        assertNull(assets.findById("as-1"));
    }

    @Test
    @DisplayName("T9e FN-16: a lease-store entity is read back by findById")
    void t9e_leaseStoreFindById() {
        var store = new SparqlStoreLease<Map>(client, typeManager, LEASE_GRAPH, LEASE_BASE, QUIET,
                StoreEntity.CONTRACT_NEGOTIATION);
        var json = typeManager.writeValueAsString(Map.of("id", "cn-1", "state", 600));
        store.internalUpsertLease("cn-1", store.escapeLiteral(json), 600, System.currentTimeMillis(), null);
        var found = store.findById("cn-1", Map.class);
        assertNotNull(found);
        assertEquals(600, found.get("state"));
    }
}
