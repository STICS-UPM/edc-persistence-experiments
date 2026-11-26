package org.eclipse.edc.extension.bench;

import org.eclipse.edc.connector.controlplane.asset.spi.domain.Asset;
import org.eclipse.edc.extension.common.store.QueryBuilder;
import org.eclipse.edc.json.JacksonTypeManager;
import org.eclipse.edc.spi.monitor.Monitor;
import org.eclipse.edc.spi.types.TypeManager;
import org.eclipse.edc.spi.types.domain.DataAddress;

/** Shared values: the default graph and base IRIs of the extension's asset and negotiation stores. */
final class Fixtures {

    static final String EDC = "PREFIX edc: <https://w3id.org/edc/v0.0.1/ns/>\n";
    // SparqlAssetIndexStoreExtension.java:25-26
    static final String ASSET_GRAPH = "urn:edc:index:assets";
    static final String ASSET_BASE = "urn:edc:asset:";
    // Contract negotiation defaults (SparqlContractNegotiationStoreExtension); any lease store would do.
    static final String LEASE_GRAPH = "urn:edc:graph:contractnegotiations";
    static final String LEASE_BASE = "urn:edc:contractnegotiation:";

    static final Monitor QUIET = new Monitor() { };

    private Fixtures() {
    }

    static TypeManager typeManager() {
        return new JacksonTypeManager();
    }

    static Asset asset(String id, String description) {
        return Asset.Builder.newInstance()
                .id(id)
                .property("description", description)
                .dataAddress(DataAddress.Builder.newInstance().type("HttpData")
                        .property("baseUrl", "http://example.org/data").build())
                .build();
    }

    /** <g:iri>, the subject D52 puts every entity under. */
    static String meta(String graph, String base, String id) {
        return QueryBuilder.metaSubject(graph, base + id);
    }
}
