package org.eclipse.edc.extension.bench;

import org.eclipse.edc.connector.controlplane.contract.spi.types.agreement.ContractAgreement;
import org.eclipse.edc.connector.controlplane.contract.spi.types.negotiation.ContractNegotiation;
import org.eclipse.edc.connector.controlplane.transfer.spi.types.TransferProcess;
import org.eclipse.edc.connector.controlplane.transfer.spi.types.TransferProcessStates;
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

import static org.eclipse.edc.connector.controlplane.contract.spi.types.negotiation.ContractNegotiationStates.REQUESTED;
import static org.eclipse.edc.extension.bench.Fixtures.LEASE_BASE;
import static org.eclipse.edc.extension.bench.Fixtures.LEASE_GRAPH;
import static org.eclipse.edc.extension.bench.Fixtures.QUIET;
import static org.eclipse.edc.spi.persistence.StateEntityStore.hasState;
import static org.eclipse.edc.spi.persistence.StateEntityStore.isNotPending;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * FN-10b: findByIdAndLease (every incoming DSP message, ContractNegotiationProtocolServiceImpl.java:364,
 * and commands, EntityCommandHandler.java:37) must lease the same subject as the state machine's
 * nextNotLeased, so that each excludes the other while a lease is active, as the SQL lease does
 * (LeaseStatements.java:38: the upsert only replaces an expired lease, whoever holds it).
 * Before the fix it leased the bare id as a relative IRI, not the meta-subject of D52.
 */
class LeaseByIdTest {

    private static final String TRANSFER_GRAPH = "urn:edc:graph:transferprocesses";
    private static final String TRANSFER_BASE = "urn:edc:transferprocess:";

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
                new SparqlStoreLease<ContractAgreement>(client, typeManager, "urn:edc:graph:contractagreements",
                        "urn:edc:ns:contractagreement:", QUIET, StoreEntity.CONTRACT_AGREEMENT),
                leaseManager, typeManager, clock, LEASE_GRAPH, LEASE_BASE, Duration.ofSeconds(60), "test");
        transfers = new SparqlTransferProcessStore(
                new SparqlStoreLease<TransferProcess>(client, typeManager, TRANSFER_GRAPH, TRANSFER_BASE, QUIET,
                        StoreEntity.TRANSFER_PROCESS),
                leaseManager, typeManager, clock, TRANSFER_GRAPH, TRANSFER_BASE, Duration.ofSeconds(60), "test");
        var saved = negotiations.save(negotiation("cn-1"));
        assertTrue(saved.succeeded(), "save: " + saved.getFailureDetail());
    }

    @Test
    @DisplayName("T14a FN-10b: findByIdAndLease leases and returns a saved negotiation")
    void t14a_leaseById() {
        var result = negotiations.findByIdAndLease("cn-1");
        assertTrue(result.succeeded(), "findByIdAndLease: " + result.getFailureDetail());
        assertEquals("cn-1", result.getContent().getId());
    }

    @Test
    @DisplayName("T14b FN-10b: while nextNotLeased holds the lease, findByIdAndLease is refused")
    void t14b_pollLeaseBlocksLeaseById() {
        assertEquals(1, negotiations.nextNotLeased(10, criteria(REQUESTED.code())).size(), "poll");
        assertTrue(negotiations.findByIdAndLease("cn-1").failed(), "findByIdAndLease while the poll holds the lease");
    }

    @Test
    @DisplayName("T14c FN-10b: while findByIdAndLease holds the lease, nextNotLeased skips the negotiation")
    void t14c_leaseByIdBlocksPoll() {
        assertTrue(negotiations.findByIdAndLease("cn-1").succeeded(), "findByIdAndLease");
        assertTrue(negotiations.nextNotLeased(10, criteria(REQUESTED.code())).isEmpty(), "poll while leased by id");
    }

    @Test
    @DisplayName("T14d FN-10b: save releases the lease taken by id, so the negotiation can be leased again")
    void t14d_saveReleasesLeaseById() {
        var leased = negotiations.findByIdAndLease("cn-1");
        assertTrue(leased.succeeded(), "first findByIdAndLease");
        assertTrue(negotiations.save(leased.getContent()).succeeded(), "save");
        assertTrue(negotiations.findByIdAndLease("cn-1").succeeded(), "findByIdAndLease after save");
    }

    @Test
    @DisplayName("T14e FN-10b: a transfer process leased by id is skipped by nextNotLeased")
    void t14e_transferLeaseById() {
        var process = TransferProcess.Builder.newInstance().id("tp-1").type(TransferProcess.Type.CONSUMER)
                .state(TransferProcessStates.REQUESTING.code()).build();
        assertTrue(transfers.save(process).succeeded(), "save tp-1");
        var leased = transfers.findByIdAndLease("tp-1");
        assertTrue(leased.succeeded(), "findByIdAndLease: " + leased.getFailureDetail());
        var poll = transfers.nextNotLeased(10, hasState(TransferProcessStates.REQUESTING.code()), isNotPending(),
                new Criterion("type", "=", "CONSUMER"));
        assertTrue(poll.isEmpty(), "poll while leased by id");
    }

    private static ContractNegotiation negotiation(String id) {
        return ContractNegotiation.Builder.newInstance().id(id).type(ContractNegotiation.Type.CONSUMER)
                .counterPartyId("counter-party").counterPartyAddress("http://counter-party/protocol")
                .protocol("dataspace-protocol-http:2025-1").state(REQUESTED.code())
                .build();
    }

    private static Criterion[] criteria(int state) {
        return new Criterion[]{hasState(state), isNotPending(), new Criterion("type", "=", "CONSUMER")};
    }
}
