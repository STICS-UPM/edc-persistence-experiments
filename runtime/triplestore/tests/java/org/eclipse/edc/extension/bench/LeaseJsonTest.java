package org.eclipse.edc.extension.bench;

import org.eclipse.edc.connector.controlplane.contract.spi.types.agreement.ContractAgreement;
import org.eclipse.edc.connector.controlplane.contract.spi.types.negotiation.ContractNegotiation;
import org.eclipse.edc.extension.common.lease.SparqlLeaseManager;
import org.eclipse.edc.extension.common.lease.SparqlStoreLease;
import org.eclipse.edc.extension.common.store.StoreEntity;
import org.eclipse.edc.extension.contract.negotiation.SparqlContractNegotiationStore;
import org.eclipse.edc.policy.model.Policy;
import org.eclipse.edc.spi.types.TypeManager;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import java.time.Clock;
import java.time.Duration;
import java.util.Map;

import static org.eclipse.edc.connector.controlplane.contract.spi.types.negotiation.ContractNegotiationStates.FINALIZED;
import static org.eclipse.edc.extension.bench.Fixtures.LEASE_BASE;
import static org.eclipse.edc.extension.bench.Fixtures.LEASE_GRAPH;
import static org.eclipse.edc.extension.bench.Fixtures.QUIET;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * FN-9: the lease stores write the entity's JSON escaped for the SPARQL literal. Before the fix the
 * raw JSON went into the update, its quotes broke it, and save failed silently.
 */
class LeaseJsonTest {

    // SparqlContractNegotiationStoreExtension.java:39-40
    private static final String AGREEMENT_GRAPH = "urn:edc:graph:contractagreements";
    private static final String AGREEMENT_BASE = "urn:edc:ns:contractagreement:";

    private InMemorySparqlClient client;
    private TypeManager typeManager;

    @BeforeEach
    void setUp() {
        client = new InMemorySparqlClient(QUIET);
        typeManager = Fixtures.typeManager();
    }

    @Test
    @DisplayName("T11a FN-9: a lease-store entity saved with its JSON as the TypeManager writes it can be read")
    void t11a_rawJsonInLeaseStore() {
        var store = new SparqlStoreLease<Map>(client, typeManager, LEASE_GRAPH, LEASE_BASE, QUIET,
                StoreEntity.CONTRACT_NEGOTIATION);
        var json = typeManager.writeValueAsString(Map.of("id", "cn-1", "state", 600, "note", "say \"hi\"\n"));
        store.internalUpsertLease("cn-1", json, 600, System.currentTimeMillis(), null);
        assertTrue(store.existsById("cn-1"));
        assertEquals("say \"hi\"\n", store.findById("cn-1", Map.class).get("note"));
    }

    @Test
    @DisplayName("T11b FN-9: the negotiation store saves a negotiation with its agreement and reads both back")
    void t11b_negotiationWithAgreement() {
        var clock = Clock.systemUTC();
        var negotiations = new SparqlStoreLease<ContractNegotiation>(client, typeManager, LEASE_GRAPH, LEASE_BASE,
                QUIET, StoreEntity.CONTRACT_NEGOTIATION);
        var agreements = new SparqlStoreLease<ContractAgreement>(client, typeManager, AGREEMENT_GRAPH, AGREEMENT_BASE,
                QUIET, StoreEntity.CONTRACT_AGREEMENT);
        var store = new SparqlContractNegotiationStore(negotiations, agreements, new SparqlLeaseManager(client, clock),
                typeManager, clock, LEASE_GRAPH, LEASE_BASE, Duration.ofSeconds(60), "test");

        var agreement = ContractAgreement.Builder.newInstance().id("ag-1")
                .providerId("provider").consumerId("consumer").assetId("asset-1")
                .policy(Policy.Builder.newInstance().build())
                .build();
        var negotiation = ContractNegotiation.Builder.newInstance().id("cn-1")
                .counterPartyId("provider").counterPartyAddress("http://provider/protocol")
                .protocol("dataspace-protocol-http:2025-1")
                .state(FINALIZED.code())
                .contractAgreement(agreement)
                .build();

        var saved = store.save(negotiation);
        assertTrue(saved.succeeded(), "save: " + saved.getFailureDetail());

        var read = store.findById("cn-1");
        assertNotNull(read, "negotiation read back");
        assertEquals(FINALIZED.code(), read.getState());
        assertEquals("provider", read.getCounterPartyId());
        var readAgreement = store.findContractAgreement("ag-1");
        assertNotNull(readAgreement, "agreement read back");
        assertEquals("asset-1", readAgreement.getAssetId());
    }
}
