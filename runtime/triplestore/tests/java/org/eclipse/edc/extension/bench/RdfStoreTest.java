package org.eclipse.edc.extension.bench;

import org.eclipse.edc.connector.controlplane.contract.spi.types.agreement.ContractAgreement;
import org.eclipse.edc.connector.controlplane.contract.spi.types.negotiation.ContractNegotiation;
import org.eclipse.edc.connector.controlplane.contract.spi.types.offer.ContractDefinition;
import org.eclipse.edc.connector.controlplane.policy.spi.PolicyDefinition;
import org.eclipse.edc.extension.asset.SparqlAssetIndexStore;
import org.eclipse.edc.extension.common.lease.SparqlLeaseManager;
import org.eclipse.edc.extension.common.lease.SparqlStoreLease;
import org.eclipse.edc.extension.common.rdf.RdfStores;
import org.eclipse.edc.extension.common.store.QueryBuilder;
import org.eclipse.edc.extension.common.store.StoreEntity;
import org.eclipse.edc.extension.contract.definition.SparqlContractDefinitionStore;
import org.eclipse.edc.extension.contract.negotiation.SparqlContractNegotiationStore;
import org.eclipse.edc.extension.policy.SparqlPolicyDefinitionStore;
import org.eclipse.edc.policy.model.PolicyRegistrationTypes;
import org.eclipse.edc.spi.query.Criterion;
import org.eclipse.edc.spi.query.QuerySpec;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import java.time.Clock;
import java.time.Duration;
import java.util.List;

import static org.eclipse.edc.connector.controlplane.contract.spi.types.negotiation.ContractNegotiationStates.FINALIZED;
import static org.eclipse.edc.extension.bench.Fixtures.ASSET_BASE;
import static org.eclipse.edc.extension.bench.Fixtures.ASSET_GRAPH;
import static org.eclipse.edc.extension.bench.Fixtures.EDC;
import static org.eclipse.edc.extension.bench.Fixtures.LEASE_BASE;
import static org.eclipse.edc.extension.bench.Fixtures.LEASE_GRAPH;
import static org.eclipse.edc.extension.bench.Fixtures.QUIET;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * D92: with RDF on, each write also stores the entity as triples in its own graph, in the same
 * request; a delete removes them; listings with the criteria EDC uses internally, and plain
 * pages, run in SPARQL. The JSON literal and every result stay as in the measured layout.
 */
class RdfStoreTest {

    static final String CD_GRAPH = "urn:edc:graph:contractdefinitions";
    static final String CD_BASE = "urn:edc:contractdefinition:";
    static final String AGREEMENT_GRAPH = "urn:edc:graph:contractagreements";
    static final String AGREEMENT_BASE = "urn:edc:ns:contractagreement:";

    private InMemorySparqlClient client;
    private SparqlAssetIndexStore assets;
    private SparqlContractDefinitionStore definitions;
    private SparqlContractNegotiationStore negotiations;

    @BeforeEach
    void setUp() {
        client = new InMemorySparqlClient(QUIET);
        var typeManager = Fixtures.typeManager();
        // As the runtime does (CoreServicesExtension): the policy model's subtypes for Jackson.
        typeManager.registerTypes(PolicyRegistrationTypes.TYPES.toArray(Class<?>[]::new));
        assets = new SparqlAssetIndexStore(client, typeManager, ASSET_GRAPH, ASSET_BASE, QUIET);
        RdfStores.plain(assets, typeManager);
        definitions = new SparqlContractDefinitionStore(client, typeManager, CD_GRAPH, CD_BASE, QUIET);
        RdfStores.contractDefinitions(definitions, typeManager);
        var negotiationStore = new SparqlStoreLease<ContractNegotiation>(client, typeManager, LEASE_GRAPH, LEASE_BASE, QUIET,
                StoreEntity.CONTRACT_NEGOTIATION);
        var agreementStore = new SparqlStoreLease<ContractAgreement>(client, typeManager, AGREEMENT_GRAPH, AGREEMENT_BASE, QUIET,
                StoreEntity.CONTRACT_AGREEMENT);
        RdfStores.negotiations(negotiationStore, agreementStore, typeManager);
        var clock = Clock.systemUTC();
        negotiations = new SparqlContractNegotiationStore(negotiationStore, agreementStore, new SparqlLeaseManager(client, clock),
                typeManager, clock, LEASE_GRAPH, LEASE_BASE, Duration.ofSeconds(60), "test");
    }

    private boolean ask(String pattern) {
        return client.ask(EDC + "ASK { " + pattern + " }");
    }

    private static String assetGraph(String id) {
        return QueryBuilder.metaSubject(ASSET_GRAPH, ASSET_BASE + id);
    }

    @Test
    @DisplayName("D92-1 create writes the asset's triples in its graph; the JSON literal is unchanged")
    void createWritesTriples() {
        assertTrue(assets.create(Fixtures.asset("as-1", "first")).succeeded());
        assertTrue(ask("GRAPH <" + assetGraph("as-1") + "> { <" + ASSET_BASE + "as-1> a edc:Asset ; edc:dataAddress ?d . }"));
        assertEquals("first", assets.findById("as-1").getProperty("description"));
    }

    @Test
    @DisplayName("D92-2 update replaces the triples; delete removes the graph")
    void updateAndDelete() {
        assertTrue(assets.create(Fixtures.asset("as-1", "first")).succeeded());
        assertTrue(assets.updateAsset(Fixtures.asset("as-1", "second")).succeeded());
        assertTrue(ask("GRAPH <" + assetGraph("as-1") + "> { ?p edc:description \"second\" }"));
        assertFalse(ask("GRAPH <" + assetGraph("as-1") + "> { ?p edc:description \"first\" }"));
        assertTrue(assets.deleteById("as-1").succeeded());
        assertFalse(ask("GRAPH <" + assetGraph("as-1") + "> { ?s ?p ?o }"));
    }

    @Test
    @DisplayName("D92-3 a page without criteria runs in SPARQL with its offset and limit")
    void pagedListing() {
        for (var i = 0; i < 5; i++) {
            assertTrue(assets.create(Fixtures.asset("as-" + i, "text " + i)).succeeded());
        }
        var page = assets.queryAssets(QuerySpec.Builder.newInstance().offset(1).limit(2).build()).toList();
        assertEquals(2, page.size());
        assertEquals(5, assets.queryAssets(QuerySpec.Builder.newInstance().limit(50).build()).count());
    }

    @Test
    @DisplayName("D92-4 contract definitions by access or contract policy id (policy delete check)")
    void definitionsByPolicy() {
        definitions.save(ContractDefinition.Builder.newInstance().id("cd-1").accessPolicyId("pol-a").contractPolicyId("pol-c").build());
        definitions.save(ContractDefinition.Builder.newInstance().id("cd-2").accessPolicyId("pol-x").contractPolicyId("pol-y").build());
        var byAccess = definitions.findAll(QuerySpec.Builder.newInstance().filter(new Criterion("accessPolicyId", "=", "pol-a")).build()).toList();
        assertEquals(List.of("cd-1"), byAccess.stream().map(ContractDefinition::getId).toList());
        var byContract = definitions.findAll(QuerySpec.Builder.newInstance().filter(new Criterion("contractPolicyId", "=", "pol-y")).build()).toList();
        assertEquals(List.of("cd-2"), byContract.stream().map(ContractDefinition::getId).toList());
    }

    @Test
    @DisplayName("D92-5 negotiations by agreement id and by the agreement's asset (asset delete check)")
    void negotiationsByAgreement() {
        assertTrue(negotiations.save(negotiation("neg-1", "agr-1", "as-1")).succeeded());
        assertTrue(negotiations.save(negotiation("neg-2", "agr-2", "as-2")).succeeded());
        var byAsset = negotiations.queryNegotiations(QuerySpec.Builder.newInstance()
                .filter(new Criterion("contractAgreement.assetId", "=", "as-2")).build()).toList();
        assertEquals(List.of("neg-2"), byAsset.stream().map(ContractNegotiation::getId).toList());
        var byAgreement = negotiations.queryNegotiations(QuerySpec.Builder.newInstance()
                .filter(new Criterion("contractAgreement.id", "=", "agr-1")).build()).toList();
        assertEquals(List.of("neg-1"), byAgreement.stream().map(ContractNegotiation::getId).toList());
        assertTrue(negotiations.queryNegotiations(QuerySpec.Builder.newInstance()
                .filter(new Criterion("contractAgreement.assetId", "=", "none")).build()).toList().isEmpty());
    }

    @Test
    @DisplayName("D92-6 a policy definition is stored as an ODRL policy")
    void policyAsOdrl() {
        var typeManager = Fixtures.typeManager();
        var policies = new SparqlPolicyDefinitionStore(client, typeManager, "urn:edc:graph:policies", "urn:edc:policy:", QUIET);
        RdfStores.plain(policies, typeManager);
        assertTrue(policies.create(PolicyDefinition.Builder.newInstance().id("pol-1").policy(RdfProjectionTest.policy()).build()).succeeded());
        assertTrue(client.ask("PREFIX odrl: <http://www.w3.org/ns/odrl/2/> ASK { GRAPH ?g { ?p odrl:permission/odrl:constraint/odrl:rightOperand \"research\" } }"));
    }

    private static ContractNegotiation negotiation(String id, String agreementId, String assetId) {
        var agreement = ContractAgreement.Builder.newInstance().id(agreementId).assetId(assetId)
                .providerId("provider").consumerId("consumer").policy(RdfProjectionTest.policy()).build();
        return ContractNegotiation.Builder.newInstance().id(id).type(ContractNegotiation.Type.CONSUMER)
                .counterPartyId("provider").counterPartyAddress("http://provider/dsp")
                .protocol("dataspace-protocol-http:2025-1").state(FINALIZED.code()).contractAgreement(agreement).build();
    }
}
