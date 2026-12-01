package org.eclipse.edc.extension.bench;

import org.eclipse.edc.connector.controlplane.policy.spi.PolicyDefinition;
import org.eclipse.edc.extension.policy.SparqlPolicyDefinitionStore;
import org.eclipse.edc.policy.model.Policy;
import org.eclipse.edc.spi.result.StoreFailure;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import static org.eclipse.edc.extension.bench.Fixtures.QUIET;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * FN-4: deleting a policy definition returns the deleted entity, as the SQL and in-memory stores do
 * (SqlPolicyDefinitionStore.java:124-133, InMemoryPolicyDefinitionStore.java:78-81). The service
 * passes it to the deletion listeners (PolicyDefinitionServiceImpl.java:106); with no content,
 * PolicyDefinitionEventListener.deleted threw NullPointerException and the API answered 500.
 */
class PolicyDeleteTest {

    private SparqlPolicyDefinitionStore policies;

    @BeforeEach
    void setUp() {
        policies = new SparqlPolicyDefinitionStore(new InMemorySparqlClient(QUIET), Fixtures.typeManager(),
                "urn:edc:graph:policies", "urn:edc:policy:", QUIET);
        var created = policies.create(PolicyDefinition.Builder.newInstance().id("pd-1")
                .policy(Policy.Builder.newInstance().build()).build());
        assertTrue(created.succeeded(), "create");
    }

    @Test
    @DisplayName("T17a FN-4: delete returns the deleted policy definition, and it is gone afterwards")
    void t17a_deleteReturnsEntity() {
        var result = policies.delete("pd-1");
        assertTrue(result.succeeded(), "delete: " + result.getFailureDetail());
        assertNotNull(result.getContent(), "deleted entity in the result");
        assertEquals("pd-1", result.getContent().getId());
        assertNull(policies.findById("pd-1"), "read after delete");
    }

    @Test
    @DisplayName("T17b FN-4: deleting an unknown policy definition answers not found")
    void t17b_deleteUnknown() {
        var result = policies.delete("missing");
        assertTrue(result.failed(), "delete of an unknown id");
        assertEquals(StoreFailure.Reason.NOT_FOUND, result.reason());
    }
}
