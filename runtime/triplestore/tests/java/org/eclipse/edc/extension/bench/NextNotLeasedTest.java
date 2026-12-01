package org.eclipse.edc.extension.bench;

import org.eclipse.edc.connector.controlplane.contract.spi.types.agreement.ContractAgreement;
import org.eclipse.edc.connector.controlplane.contract.spi.types.negotiation.ContractNegotiation;
import org.eclipse.edc.connector.controlplane.transfer.spi.types.TransferProcess;
import org.eclipse.edc.extension.common.lease.SparqlLeaseManager;
import org.eclipse.edc.extension.common.lease.SparqlStoreLease;
import org.eclipse.edc.extension.common.store.StoreEntity;
import org.eclipse.edc.extension.contract.negotiation.SparqlContractNegotiationStore;
import org.eclipse.edc.extension.transfer.SparqlTransferProcessStore;
import org.eclipse.edc.spi.query.Criterion;
import org.eclipse.edc.spi.types.TypeManager;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import java.time.Clock;
import java.time.Duration;
import java.util.List;

import static org.eclipse.edc.connector.controlplane.contract.spi.types.negotiation.ContractNegotiationStates.REQUESTING;
import static org.eclipse.edc.connector.controlplane.contract.spi.types.negotiation.ContractNegotiationStates.TERMINATING;
import org.eclipse.edc.connector.controlplane.transfer.spi.types.TransferProcessStates;
import static org.eclipse.edc.extension.bench.Fixtures.LEASE_BASE;
import static org.eclipse.edc.extension.bench.Fixtures.LEASE_GRAPH;
import static org.eclipse.edc.extension.bench.Fixtures.QUIET;
import static org.eclipse.edc.spi.persistence.StateEntityStore.hasState;
import static org.eclipse.edc.spi.persistence.StateEntityStore.isNotPending;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * FN-8: nextNotLeased must find the entities that save wrote, with the criteria EDC's state machines
 * pass: state, pending = false and type (AbstractContractNegotiationManager.java:58,
 * TransferProcessManagerImpl.java:603-613). Before the fix the lease query asked for the state
 * "https://w3id.org/edc/state/N" while save wrote "N", and type and pending were ignored.
 */
class NextNotLeasedTest {

    // SparqlTransferProcessStoreExtension.java:29 (default graph); base IRI as in the negotiation store
    private static final String TRANSFER_GRAPH = "urn:edc:graph:transferprocesses";
    private static final String TRANSFER_BASE = "urn:edc:transferprocess:";
    private static final String AGREEMENT_GRAPH = "urn:edc:graph:contractagreements";
    private static final String AGREEMENT_BASE = "urn:edc:ns:contractagreement:";

    private SparqlContractNegotiationStore negotiations;
    private SparqlTransferProcessStore transfers;

    @BeforeEach
    void setUp() {
        var client = new InMemorySparqlClient(QUIET);
        TypeManager typeManager = Fixtures.typeManager();
        var clock = Clock.systemUTC();
        var leaseManager = new SparqlLeaseManager(client, clock);
        negotiations = new SparqlContractNegotiationStore(
                new SparqlStoreLease<ContractNegotiation>(client, typeManager, LEASE_GRAPH, LEASE_BASE, QUIET,
                        StoreEntity.CONTRACT_NEGOTIATION),
                new SparqlStoreLease<ContractAgreement>(client, typeManager, AGREEMENT_GRAPH, AGREEMENT_BASE, QUIET,
                        StoreEntity.CONTRACT_AGREEMENT),
                leaseManager, typeManager, clock, LEASE_GRAPH, LEASE_BASE, Duration.ofSeconds(60), "test");
        transfers = new SparqlTransferProcessStore(
                new SparqlStoreLease<TransferProcess>(client, typeManager, TRANSFER_GRAPH, TRANSFER_BASE, QUIET,
                        StoreEntity.TRANSFER_PROCESS),
                leaseManager, typeManager, clock, TRANSFER_GRAPH, TRANSFER_BASE, Duration.ofSeconds(60), "test");
    }

    @Test
    @DisplayName("T12a FN-8: a saved negotiation is found by nextNotLeased with EDC's criteria, and only once while leased")
    void t12a_negotiationFoundAndLeased() {
        save(negotiation("cn-1", ContractNegotiation.Type.CONSUMER, REQUESTING.code(), false));

        var first = negotiations.nextNotLeased(10, criteria(REQUESTING.code(), "CONSUMER"));
        assertEquals(List.of(REQUESTING.code()), first.stream().map(ContractNegotiation::getState).toList(),
                "first poll");
        assertEquals("cn-1", first.get(0).getId());
        assertTrue(negotiations.nextNotLeased(10, criteria(REQUESTING.code(), "CONSUMER")).isEmpty(),
                "second poll while leased");
    }

    @Test
    @DisplayName("T12b FN-8: nextNotLeased returns only negotiations of the requested type")
    void t12b_typeCriterion() {
        save(negotiation("cn-consumer", ContractNegotiation.Type.CONSUMER, TERMINATING.code(), false));
        save(negotiation("cn-provider", ContractNegotiation.Type.PROVIDER, TERMINATING.code(), false));

        assertEquals(List.of("cn-provider"), ids(negotiations.nextNotLeased(10, criteria(TERMINATING.code(), "PROVIDER"))));
        assertEquals(List.of("cn-consumer"), ids(negotiations.nextNotLeased(10, criteria(TERMINATING.code(), "CONSUMER"))));
    }

    @Test
    @DisplayName("T12c FN-8: nextNotLeased skips pending negotiations")
    void t12c_pendingCriterion() {
        save(negotiation("cn-pending", ContractNegotiation.Type.CONSUMER, REQUESTING.code(), true));
        save(negotiation("cn-ready", ContractNegotiation.Type.CONSUMER, REQUESTING.code(), false));

        assertEquals(List.of("cn-ready"), ids(negotiations.nextNotLeased(10, criteria(REQUESTING.code(), "CONSUMER"))));
    }

    @Test
    @DisplayName("T12d FN-8: a saved transfer process is found by nextNotLeased with EDC's criteria")
    void t12d_transferFound() {
        var consumer = TransferProcess.Builder.newInstance().id("tp-1").type(TransferProcess.Type.CONSUMER)
                .state(TransferProcessStates.REQUESTING.code()).build();
        var provider = TransferProcess.Builder.newInstance().id("tp-2").type(TransferProcess.Type.PROVIDER)
                .state(TransferProcessStates.REQUESTING.code()).build();
        assertTrue(transfers.save(consumer).succeeded());
        assertTrue(transfers.save(provider).succeeded());

        var found = transfers.nextNotLeased(10, criteria(TransferProcessStates.REQUESTING.code(), "CONSUMER"));
        assertEquals(List.of("tp-1"), found.stream().map(TransferProcess::getId).toList());
    }

    private void save(ContractNegotiation negotiation) {
        var result = negotiations.save(negotiation);
        assertTrue(result.succeeded(), "save: " + result.getFailureDetail());
    }

    private static ContractNegotiation negotiation(String id, ContractNegotiation.Type type, int state, boolean pending) {
        return ContractNegotiation.Builder.newInstance().id(id).type(type)
                .counterPartyId("counter-party").counterPartyAddress("http://counter-party/protocol")
                .protocol("dataspace-protocol-http:2025-1")
                .state(state).pending(pending)
                .build();
    }

    /** As the state machines pass them: hasState, isNotPending and the type. */
    private static Criterion[] criteria(int state, String type) {
        return new Criterion[]{hasState(state), isNotPending(), new Criterion("type", "=", type)};
    }

    private static List<String> ids(List<ContractNegotiation> list) {
        return list.stream().map(ContractNegotiation::getId).sorted().toList();
    }
}
