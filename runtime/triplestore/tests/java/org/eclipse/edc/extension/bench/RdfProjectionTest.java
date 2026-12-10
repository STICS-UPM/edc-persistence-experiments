package org.eclipse.edc.extension.bench;

import org.eclipse.edc.connector.controlplane.contract.spi.types.agreement.ContractAgreement;
import org.eclipse.edc.connector.controlplane.contract.spi.types.negotiation.ContractNegotiation;
import org.eclipse.edc.connector.controlplane.contract.spi.types.offer.ContractDefinition;
import org.eclipse.edc.connector.controlplane.policy.spi.PolicyDefinition;
import org.eclipse.edc.connector.controlplane.transfer.spi.types.TransferProcess;
import org.eclipse.edc.extension.common.rdf.EdcJsonLd;
import org.eclipse.edc.policy.model.Action;
import org.eclipse.edc.policy.model.AtomicConstraint;
import org.eclipse.edc.policy.model.LiteralExpression;
import org.eclipse.edc.policy.model.Operator;
import org.eclipse.edc.policy.model.Permission;
import org.eclipse.edc.policy.model.Policy;
import org.eclipse.edc.spi.query.Criterion;
import org.eclipse.edc.spi.types.domain.DataAddress;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import java.util.List;

import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * D92: every entity type is written as RDF triples through EDC's own Management API transformers.
 * Each test checks the triples that the store queries rely on.
 */
class RdfProjectionTest {

    static final String EDC = "https://w3id.org/edc/v0.0.1/ns/";
    static final String ODRL = "http://www.w3.org/ns/odrl/2/";

    private final EdcJsonLd jsonLd = new EdcJsonLd(Fixtures.typeManager());

    private <T> String nt(T entity, String subject) {
        var nt = jsonLd.<T>projection().toNTriples(entity, subject, id -> "urn:edc:id:" + id, List.of());
        System.out.println("---- " + entity.getClass().getSimpleName() + "\n" + nt);
        return nt;
    }

    static Policy policy() {
        return Policy.Builder.newInstance()
                .target("asset-1")
                .permission(Permission.Builder.newInstance()
                        .action(Action.Builder.newInstance().type("use").build())
                        .constraint(AtomicConstraint.Builder.newInstance()
                                .leftExpression(new LiteralExpression("purpose"))
                                .operator(Operator.EQ)
                                .rightExpression(new LiteralExpression("research")).build())
                        .build())
                .build();
    }

    @Test
    @DisplayName("R1 asset: subject, type and its properties")
    void asset() {
        var nt = nt(Fixtures.asset("asset-1", "a description"), "urn:edc:asset:asset-1");
        assertTrue(nt.contains("<urn:edc:asset:asset-1> <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> <" + EDC + "Asset>"), nt);
        assertTrue(nt.contains("\"a description\""), nt);
    }

    @Test
    @DisplayName("R2 policy definition: the policy is written as ODRL")
    void policyDefinition() {
        var pd = PolicyDefinition.Builder.newInstance().id("pol-1").policy(policy()).build();
        var nt = nt(pd, "urn:edc:policy:pol-1");
        assertTrue(nt.contains("<" + ODRL + "permission>"), nt);
        assertTrue(nt.contains("<" + ODRL + "constraint>"), nt);
    }

    @Test
    @DisplayName("R3 contract definition: access and contract policy ids")
    void contractDefinition() {
        var cd = ContractDefinition.Builder.newInstance().id("cd-1").accessPolicyId("pol-a").contractPolicyId("pol-c")
                .assetsSelectorCriterion(new Criterion(EDC + "id", "=", "asset-1")).build();
        var nt = nt(cd, "urn:edc:contractdefinition:cd-1");
        assertTrue(nt.contains("<" + EDC + "accessPolicyId> \"pol-a\""), nt);
        assertTrue(nt.contains("<" + EDC + "contractPolicyId> \"pol-c\""), nt);
    }

    @Test
    @DisplayName("R4 agreement and negotiation")
    void agreementAndNegotiation() {
        var agreement = ContractAgreement.Builder.newInstance().id("agr-1").assetId("asset-1")
                .providerId("provider").consumerId("consumer").policy(policy()).build();
        var ntA = nt(agreement, "urn:edc:ns:contractagreement:agr-1");
        assertTrue(ntA.contains("<" + EDC + "assetId> \"asset-1\""), ntA);
        var negotiation = ContractNegotiation.Builder.newInstance().id("neg-1").counterPartyId("provider")
                .counterPartyAddress("http://provider/dsp").protocol("dataspace-protocol-http:2025-1")
                .contractAgreement(agreement).state(1200).build();
        var ntN = nt(negotiation, "urn:edc:contractnegotiation:neg-1");
        assertTrue(ntN.contains("<urn:edc:contractnegotiation:neg-1>"), ntN);
    }

    @Test
    @DisplayName("R5 transfer process")
    void transfer() {
        var tp = TransferProcess.Builder.newInstance().id("tp-1").assetId("asset-1").contractId("agr-1")
                .protocol("dataspace-protocol-http:2025-1").counterPartyAddress("http://provider/dsp")
                .transferType("HttpData-PULL").dataDestination(DataAddress.Builder.newInstance().type("HttpProxy").build())
                .state(800).build();
        var nt = nt(tp, "urn:edc:transferprocess:tp-1");
        assertTrue(nt.contains("<urn:edc:transferprocess:tp-1>"), nt);
    }
}
