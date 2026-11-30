package org.eclipse.edc.extension.bench;

import org.eclipse.edc.connector.dataplane.selector.spi.instance.DataPlaneInstance;
import org.eclipse.edc.extension.asset.SparqlAssetIndexStore;
import org.eclipse.edc.extension.common.lease.SparqlLeaseManager;
import org.eclipse.edc.extension.dataplane.SparqlDataPlaneInstanceStore;
import org.eclipse.edc.spi.types.TypeManager;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;

import static org.eclipse.edc.extension.bench.Fixtures.ASSET_BASE;
import static org.eclipse.edc.extension.bench.Fixtures.ASSET_GRAPH;
import static org.eclipse.edc.extension.bench.Fixtures.QUIET;
import static org.eclipse.edc.extension.bench.Fixtures.asset;
import static org.junit.jupiter.api.Assertions.assertDoesNotThrow;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * FN-10a (5d70751): ids that are already absolute IRIs are accepted as they are.
 * FN-17 (ec6dc55): a data plane instance read back from the triplestore has the runtime clock.
 */
class IdAndClockTest {

    // SparqlDataplaneInstanceStoreExtension.java:31-32
    private static final String DPI_GRAPH = "urn:edc:graph:dataplane:instances";
    private static final String DPI_BASE = "urn:edc:dataplane:instance:";

    private InMemorySparqlClient client;
    private TypeManager typeManager;

    @BeforeEach
    void setUp() {
        client = new InMemorySparqlClient(QUIET);
        typeManager = Fixtures.typeManager();
    }

    @Test
    @DisplayName("T10a FN-10a: an asset whose id is a urn: IRI is stored and read back under that IRI")
    void t10a_absoluteIriId() {
        var assets = new SparqlAssetIndexStore(client, typeManager, ASSET_GRAPH, ASSET_BASE, QUIET);
        var id = "urn:example:asset:1";
        var created = assets.create(asset(id, "plain text"));
        assertTrue(created.succeeded(), "create: " + created.getFailureDetail());
        assertNotNull(assets.findById(id));
        // The id is used as the IRI itself, not prefixed with the base namespace.
        assertTrue(client.ask("ASK { GRAPH <" + ASSET_GRAPH + "> { <"
                + ASSET_GRAPH + ":" + id + "> ?p ?o } }"));
    }

    @Test
    @DisplayName("T10b FN-17: a data plane instance read back changes state with the store's clock")
    void t10b_dataPlaneInstanceClock() {
        var fixed = Clock.fixed(Instant.parse("2026-11-30T12:00:00Z"), ZoneOffset.UTC);
        var store = new SparqlDataPlaneInstanceStore(client, typeManager, QUIET, DPI_GRAPH, DPI_BASE,
                new SparqlLeaseManager(client, fixed), Duration.ofSeconds(60), "test", fixed);
        var instance = DataPlaneInstance.Builder.newInstance().id("dpi-1")
                .url("http://example.org/dataplane").build();
        var saved = store.save(instance);
        assertTrue(saved.succeeded(), "save: " + saved.getFailureDetail());

        var read = store.findById("dpi-1");
        assertNotNull(read);
        // Before the fix the clock was null and this threw NullPointerException.
        assertDoesNotThrow(read::transitionToAvailable);
        assertEquals(fixed.millis(), read.getStateTimestamp());
    }
}
