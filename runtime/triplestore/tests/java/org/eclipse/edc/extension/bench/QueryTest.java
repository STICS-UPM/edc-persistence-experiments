package org.eclipse.edc.extension.bench;

import org.eclipse.edc.connector.controlplane.asset.spi.domain.Asset;
import org.eclipse.edc.connector.controlplane.contract.spi.types.agreement.ContractAgreement;
import org.eclipse.edc.connector.controlplane.contract.spi.types.negotiation.ContractNegotiation;
import org.eclipse.edc.connector.controlplane.policy.spi.PolicyDefinition;
import org.eclipse.edc.extension.asset.SparqlAssetIndexStore;
import org.eclipse.edc.extension.common.lease.SparqlLeaseManager;
import org.eclipse.edc.extension.common.lease.SparqlStoreLease;
import org.eclipse.edc.extension.common.store.StoreEntity;
import org.eclipse.edc.extension.contract.negotiation.SparqlContractNegotiationStore;
import org.eclipse.edc.extension.policy.SparqlPolicyDefinitionStore;
import org.eclipse.edc.policy.model.Policy;
import org.eclipse.edc.spi.query.Criterion;
import org.eclipse.edc.spi.query.QuerySpec;
import org.eclipse.edc.spi.query.SortOrder;
import org.eclipse.edc.spi.types.TypeManager;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import java.time.Clock;
import java.time.Duration;
import java.util.List;

import static org.eclipse.edc.connector.controlplane.contract.spi.types.negotiation.ContractNegotiationStates.FINALIZED;
import static org.eclipse.edc.extension.bench.Fixtures.ASSET_BASE;
import static org.eclipse.edc.extension.bench.Fixtures.ASSET_GRAPH;
import static org.eclipse.edc.extension.bench.Fixtures.LEASE_BASE;
import static org.eclipse.edc.extension.bench.Fixtures.LEASE_GRAPH;
import static org.eclipse.edc.extension.bench.Fixtures.QUIET;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * FN-2 and FN-3: listings apply the filter, sort, offset and limit of the query spec, and
 * countAssets counts the assets that match the criteria. Before the fix the filter and sort were
 * ignored (only offset and limit reached SPARQL) and countAssets always returned 0, which made
 * the provider refuse every offer (ContractValidationServiceImpl.java:142-146, EDC 0.15.1).
 */
class QueryTest {

    private InMemorySparqlClient client;
    private TypeManager typeManager;
    private SparqlAssetIndexStore assets;

    @BeforeEach
    void setUp() {
        client = new InMemorySparqlClient(QUIET);
        typeManager = Fixtures.typeManager();
        assets = new SparqlAssetIndexStore(client, typeManager, ASSET_GRAPH, ASSET_BASE, QUIET);
        for (var id : List.of("as-1", "as-2", "as-3")) {
            assertTrue(assets.create(Fixtures.asset(id, "text of " + id)).succeeded(), "create " + id);
        }
    }

    @Test
    @DisplayName("T13a FN-2: an asset listing filtered by id = X returns only X")
    void t13a_assetFilterById() {
        var spec = QuerySpec.Builder.newInstance().filter(new Criterion("id", "=", "as-2")).build();
        assertEquals(List.of("as-2"), assetIds(spec));
    }

    @Test
    @DisplayName("T13b FN-2: an asset listing filtered by a property returns only the matching asset")
    void t13b_assetFilterByProperty() {
        var spec = QuerySpec.Builder.newInstance().filter(new Criterion("description", "=", "text of as-3")).build();
        assertEquals(List.of("as-3"), assetIds(spec));
    }

    @Test
    @DisplayName("T13c FN-2: an asset listing sorted by id descending, with offset and limit")
    void t13c_assetSortAndPage() {
        var sorted = QuerySpec.Builder.newInstance().sortField("id").sortOrder(SortOrder.DESC).build();
        assertEquals(List.of("as-3", "as-2", "as-1"), assetIds(sorted));
        var page = QuerySpec.Builder.newInstance().sortField("id").sortOrder(SortOrder.ASC).offset(1).limit(1).build();
        assertEquals(List.of("as-2"), assetIds(page));
    }

    @Test
    @DisplayName("T13d FN-3: countAssets counts the assets that match the criteria, as the offer validation asks")
    void t13d_countAssets() {
        assertEquals(1, assets.countAssets(List.of(new Criterion(Asset.PROPERTY_ID, "=", "as-1"))));
        assertEquals(0, assets.countAssets(List.of(new Criterion(Asset.PROPERTY_ID, "=", "missing"))));
        assertEquals(3, assets.countAssets(List.of()));
        assertEquals(2, assets.countAssets(List.of(new Criterion("id", "in", List.of("as-1", "as-3")))));
    }

    @Test
    @DisplayName("T13e FN-2: a policy definition listing applies filter and sort")
    void t13e_policyFilterAndSort() {
        var policies = new SparqlPolicyDefinitionStore(client, typeManager, "urn:edc:graph:policies",
                "urn:edc:policy:", QUIET);
        for (var id : List.of("pd-1", "pd-2")) {
            var created = policies.create(PolicyDefinition.Builder.newInstance().id(id)
                    .policy(Policy.Builder.newInstance().build()).build());
            assertTrue(created.succeeded(), "create " + id);
        }
        var byId = QuerySpec.Builder.newInstance().filter(new Criterion("id", "=", "pd-2")).build();
        assertEquals(List.of("pd-2"), policies.findAll(byId).map(PolicyDefinition::getId).toList());
        var sorted = QuerySpec.Builder.newInstance().sortField("id").sortOrder(SortOrder.DESC).build();
        assertEquals(List.of("pd-2", "pd-1"), policies.findAll(sorted).map(PolicyDefinition::getId).toList());
    }

    @Test
    @DisplayName("T13f FN-2: agreements are filtered by asset id (the provider's lookup on a transfer request)")
    void t13f_agreementFilterByAsset() {
        var clock = Clock.systemUTC();
        var store = new SparqlContractNegotiationStore(
                new SparqlStoreLease<ContractNegotiation>(client, typeManager, LEASE_GRAPH, LEASE_BASE, QUIET,
                        StoreEntity.CONTRACT_NEGOTIATION),
                new SparqlStoreLease<ContractAgreement>(client, typeManager, "urn:edc:graph:contractagreements",
                        "urn:edc:ns:contractagreement:", QUIET, StoreEntity.CONTRACT_AGREEMENT),
                new SparqlLeaseManager(client, clock), typeManager, clock, LEASE_GRAPH, LEASE_BASE,
                Duration.ofSeconds(60), "test");
        for (var n : List.of(1, 2)) {
            var agreement = ContractAgreement.Builder.newInstance().id("ag-" + n)
                    .providerId("provider").consumerId("consumer").assetId("as-" + n)
                    .policy(Policy.Builder.newInstance().build()).build();
            var negotiation = ContractNegotiation.Builder.newInstance().id("cn-" + n)
                    .counterPartyId("consumer").counterPartyAddress("http://consumer/protocol")
                    .protocol("dataspace-protocol-http:2025-1").state(FINALIZED.code())
                    .contractAgreement(agreement).build();
            assertTrue(store.save(negotiation).succeeded(), "save cn-" + n);
        }
        var spec = QuerySpec.Builder.newInstance().filter(new Criterion("assetId", "=", "as-2")).build();
        assertEquals(List.of("ag-2"), store.queryAgreements(spec).map(ContractAgreement::getId).toList());
    }

    private List<String> assetIds(QuerySpec spec) {
        return assets.queryAssets(spec).map(Asset::getId).toList();
    }
}
