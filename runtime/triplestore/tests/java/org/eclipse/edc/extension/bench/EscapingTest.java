package org.eclipse.edc.extension.bench;

import org.eclipse.edc.connector.controlplane.asset.spi.domain.Asset;
import org.eclipse.edc.extension.asset.SparqlAssetIndexStore;
import org.eclipse.edc.extension.common.store.QueryBuilder;
import org.eclipse.edc.extension.common.store.StoreEntity;
import org.eclipse.edc.spi.types.TypeManager;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

import java.util.List;

import static org.eclipse.edc.extension.bench.Fixtures.ASSET_BASE;
import static org.eclipse.edc.extension.bench.Fixtures.ASSET_GRAPH;
import static org.eclipse.edc.extension.bench.Fixtures.QUIET;
import static org.eclipse.edc.extension.bench.Fixtures.asset;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * FN-11: text with the characters of the D24 test data (quote, line break, tab, backslash,
 * accents) is stored and read back unchanged. Before the fix a quote broke the SPARQL update and
 * the other characters were read back altered.
 */
class EscapingTest {

    private InMemorySparqlClient client;
    private TypeManager typeManager;
    private SparqlAssetIndexStore assets;

    @BeforeEach
    void setUp() {
        client = new InMemorySparqlClient(QUIET);
        typeManager = Fixtures.typeManager();
        assets = new SparqlAssetIndexStore(client, typeManager, ASSET_GRAPH, ASSET_BASE, QUIET);
    }

    @ParameterizedTest(name = "T8 FN-11: [{0}] is stored and read back unchanged")
    @ValueSource(strings = {
            "plain text",                       // control
            "say \"hello\"",                    // T8a quote
            "line one\nline two",               // T8b line break
            "tab\tseparated",                   // tab
            "path C:\\data\\file.csv",          // backslash
            "a \\\"quoted\\\" escape",          // backslash followed by a quote
            "café, año, Žilina, über",          // accents
    })
    void t8_roundTrip(String text) {
        var created = assets.create(asset("as-1", text));
        assertTrue(created.succeeded(), "create: " + created.getFailureDetail());
        assertEquals(text, readBack("as-1"), "as stored in the triplestore");
        assertEquals(text, assets.findById("as-1").getProperty("description"), "through findById");
    }

    /** The asset's description as stored: the store's read query, then the connector's TypeManager. */
    private String readBack(String id) {
        List<String> jsons = client.values(new QueryBuilder(StoreEntity.ASSET).findById(ASSET_GRAPH, ASSET_BASE + id), "json");
        assertEquals(1, jsons.size(), "stored JSON values: " + jsons.size());
        return (String) typeManager.readValue(jsons.get(0), Asset.class).getProperty("description");
    }
}
