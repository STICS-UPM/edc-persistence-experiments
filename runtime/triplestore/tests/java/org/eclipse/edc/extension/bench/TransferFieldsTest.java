package org.eclipse.edc.extension.bench;

import org.eclipse.edc.connector.controlplane.transfer.spi.types.TransferProcess;
import org.eclipse.edc.connector.controlplane.transfer.spi.types.TransferProcessStates;
import org.eclipse.edc.extension.common.lease.SparqlLeaseManager;
import org.eclipse.edc.extension.common.lease.SparqlStoreLease;
import org.eclipse.edc.extension.common.store.StoreEntity;
import org.eclipse.edc.extension.transfer.SparqlTransferProcessStore;
import org.eclipse.edc.spi.query.Criterion;
import org.eclipse.edc.spi.query.QuerySpec;
import org.eclipse.edc.spi.types.domain.DataAddress;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import java.time.Clock;
import java.time.Duration;
import java.util.List;

import static org.eclipse.edc.extension.bench.Fixtures.QUIET;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * FN-20 and FN-13: a transfer process read back from the store keeps the fields whose getters
 * carry @JsonIgnore in EDC 0.15.1 (TransferProcess.java:435-486), which the SQL store keeps in
 * columns (SqlTransferProcessStore.java:139-147, 250-255); and findForCorrelationId finds it.
 * Before the fix the JSON omitted the seven fields, so the consumer terminated every transfer
 * ("Policy not found for contract: null", TransferProcessManagerImpl.java:198-203), and
 * findForCorrelationId asked for triples that were never written.
 */
class TransferFieldsTest {

    private static final String GRAPH = "urn:edc:graph:transferprocesses";
    private static final String BASE = "urn:edc:transferprocess:";

    private SparqlTransferProcessStore transfers;

    @BeforeEach
    void setUp() {
        var client = new InMemorySparqlClient(QUIET);
        var typeManager = Fixtures.typeManager();
        var clock = Clock.systemUTC();
        transfers = new SparqlTransferProcessStore(
                new SparqlStoreLease<TransferProcess>(client, typeManager, GRAPH, BASE, QUIET,
                        StoreEntity.TRANSFER_PROCESS),
                new SparqlLeaseManager(client, clock), typeManager, clock, GRAPH, BASE,
                Duration.ofSeconds(60), "test");
        var saved = transfers.save(process("tp-1", "corr-1", TransferProcessStates.INITIAL.code()));
        assertTrue(saved.succeeded(), "save: " + saved.getFailureDetail());
    }

    @Test
    @DisplayName("T15a FN-20: findById returns the seven JSON-ignored fields as they were saved")
    void t15a_fieldsRoundTrip() {
        var read = transfers.findById("tp-1");
        assertNotNull(read, "findById");
        assertEquals("ag-1", read.getContractId(), "contractId");
        assertEquals("as-1", read.getAssetId(), "assetId");
        assertEquals("corr-1", read.getCorrelationId(), "correlationId");
        assertEquals("http://provider/protocol", read.getCounterPartyAddress(), "counterPartyAddress");
        assertEquals("dataspace-protocol-http:2025-1", read.getProtocol(), "protocol");
        assertEquals("HttpData-PULL", read.getTransferType(), "transferType");
        assertNotNull(read.getDataDestination(), "dataDestination");
        assertEquals("HttpData", read.getDataDestination().getType(), "dataDestination type");
        assertEquals("http://sink", read.getDataDestination().getStringProperty("baseUrl"), "dataDestination baseUrl");
    }

    @Test
    @DisplayName("T15b FN-20: a listing filtered by contractId finds the transfer")
    void t15b_filterByContractId() {
        var spec = QuerySpec.Builder.newInstance().filter(new Criterion("contractId", "=", "ag-1")).build();
        assertEquals(List.of("tp-1"), transfers.findAll(spec).map(TransferProcess::getId).toList());
    }

    @Test
    @DisplayName("T15c FN-13: findForCorrelationId finds the transfer, and only for its own correlation id")
    void t15c_findForCorrelationId() {
        var found = transfers.findForCorrelationId("corr-1");
        assertNotNull(found, "findForCorrelationId");
        assertEquals("tp-1", found.getId());
        assertEquals("ag-1", found.getContractId(), "contractId of the found transfer");
        assertNull(transfers.findForCorrelationId("missing"), "unknown correlation id");
    }

    @Test
    @DisplayName("T15d FN-13: after an update, findForCorrelationId returns the new state")
    void t15d_correlationAfterUpdate() {
        var updated = transfers.save(process("tp-1", "corr-1", TransferProcessStates.REQUESTING.code()));
        assertTrue(updated.succeeded(), "second save");
        var found = transfers.findForCorrelationId("corr-1");
        assertNotNull(found, "findForCorrelationId after update");
        assertEquals(TransferProcessStates.REQUESTING.code(), found.getState());
    }

    private static TransferProcess process(String id, String correlationId, int state) {
        return TransferProcess.Builder.newInstance().id(id).type(TransferProcess.Type.PROVIDER)
                .state(state)
                .contractId("ag-1").assetId("as-1").correlationId(correlationId)
                .counterPartyAddress("http://provider/protocol").protocol("dataspace-protocol-http:2025-1")
                .transferType("HttpData-PULL")
                .dataDestination(DataAddress.Builder.newInstance().type("HttpData")
                        .property("baseUrl", "http://sink").build())
                .build();
    }
}
