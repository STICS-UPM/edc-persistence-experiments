package org.eclipse.edc.extension.bench;

import org.eclipse.edc.extension.common.lease.SparqlStoreLease;
import org.eclipse.edc.extension.common.store.StoreEntity;
import org.eclipse.edc.spi.types.TypeManager;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Tag;
import org.junit.jupiter.api.Test;

import java.util.Map;

import static org.eclipse.edc.extension.bench.Fixtures.LEASE_BASE;
import static org.eclipse.edc.extension.bench.Fixtures.LEASE_GRAPH;
import static org.eclipse.edc.extension.bench.Fixtures.QUIET;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * Open defects (FN-9), written as the correct behaviour: each test FAILS while its defect is there and
 * passes once it is fixed. Excluded from the default run; run with -PknownDefects.
 */
@Tag("known-defect")
class KnownDefectTest {

    private InMemorySparqlClient client;
    private TypeManager typeManager;

    @BeforeEach
    void setUp() {
        client = new InMemorySparqlClient(QUIET);
        typeManager = Fixtures.typeManager();
    }

    @Test
    @DisplayName("T8c FN-9: a lease-store entity saved with raw JSON, as the stores do today, can be read")
    void t8c_rawJsonInLeaseStore() {
        var store = new SparqlStoreLease<Map>(client, typeManager, LEASE_GRAPH, LEASE_BASE, QUIET,
                StoreEntity.CONTRACT_NEGOTIATION);
        var json = typeManager.writeValueAsString(Map.of("id", "cn-1", "state", 600));
        store.internalUpsertLease("cn-1", json, 600, System.currentTimeMillis(), null);
        assertTrue(store.existsById("cn-1"));
    }
}
