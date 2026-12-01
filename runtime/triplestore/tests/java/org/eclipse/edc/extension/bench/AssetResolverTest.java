package org.eclipse.edc.extension.bench;

import org.eclipse.edc.connector.controlplane.asset.spi.index.AssetIndex;
import org.eclipse.edc.extension.asset.SparqlAssetIndexStore;
import org.eclipse.edc.extension.asset.SparqlAssetIndexStoreExtension;
import org.eclipse.edc.runtime.metamodel.annotation.Provides;
import org.eclipse.edc.spi.monitor.Monitor;
import org.eclipse.edc.spi.system.ServiceExtensionContext;
import org.eclipse.edc.spi.system.configuration.ConfigFactory;
import org.eclipse.edc.spi.types.TypeManager;
import org.eclipse.edc.spi.types.domain.DataAddress;
import org.eclipse.edc.connector.controlplane.asset.spi.index.DataAddressResolver;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import java.lang.reflect.Proxy;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

import static org.eclipse.edc.extension.bench.Fixtures.ASSET_BASE;
import static org.eclipse.edc.extension.bench.Fixtures.ASSET_GRAPH;
import static org.eclipse.edc.extension.bench.Fixtures.QUIET;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * FN-21: the SPARQL asset store must also serve as DataAddressResolver, as the SQL one does
 * (SqlAssetIndexServiceExtension.java:34, 64). Otherwise the runtime keeps EDC's default resolver,
 * the empty in-memory asset index (ControlPlaneDefaultServicesExtension.java:70-73), and the
 * provider terminates every transfer with "Asset not found" (TransferProcessManagerImpl.java:237-241).
 * resolveForAsset returns null for an unknown asset, as InMemoryAssetIndex.java:132-140 does.
 */
class AssetResolverTest {

    @Test
    @DisplayName("T16a FN-21: the asset extension declares DataAddressResolver among the services it provides")
    void t16a_providesResolver() {
        var provides = SparqlAssetIndexStoreExtension.class.getAnnotation(Provides.class);
        assertNotNull(provides, "@Provides");
        assertTrue(List.of(provides.value()).contains(DataAddressResolver.class), "@Provides includes DataAddressResolver");
    }

    @Test
    @DisplayName("T16b FN-21: the asset extension registers its store as AssetIndex and as DataAddressResolver")
    void t16b_registersResolver() throws Exception {
        var registered = new HashMap<Class<?>, Object>();
        var config = ConfigFactory.fromMap(Map.of(
                "edc.triplestore.sparql.query.endpoint", "http://localhost:1/edc/query",
                "edc.triplestore.sparql.update.endpoint", "http://localhost:1/edc/update"));
        var context = (ServiceExtensionContext) Proxy.newProxyInstance(getClass().getClassLoader(),
                new Class<?>[]{ServiceExtensionContext.class}, (proxy, method, args) -> switch (method.getName()) {
                    case "getConfig" -> config;
                    case "registerService" -> registered.put((Class<?>) args[0], args[1]);
                    case "getMonitor" -> QUIET;
                    default -> null;
                });
        var extension = new SparqlAssetIndexStoreExtension();
        inject(extension, "monitor", QUIET, Monitor.class);
        inject(extension, "typeManager", Fixtures.typeManager(), TypeManager.class);

        extension.initialize(context);

        assertTrue(registered.get(AssetIndex.class) instanceof SparqlAssetIndexStore, "AssetIndex registered");
        assertSame(registered.get(AssetIndex.class), registered.get(DataAddressResolver.class),
                "DataAddressResolver is the same store");
    }

    @Test
    @DisplayName("T16c FN-21: resolveForAsset returns the stored data address, and null for an unknown asset")
    void t16c_resolveForAsset() {
        var assets = new SparqlAssetIndexStore(new InMemorySparqlClient(QUIET), Fixtures.typeManager(),
                ASSET_GRAPH, ASSET_BASE, QUIET);
        assertTrue(assets.create(Fixtures.asset("as-1", "text")).succeeded(), "create");
        DataAddress address = assets.resolveForAsset("as-1");
        assertNotNull(address, "data address of as-1");
        assertEquals(Fixtures.asset("as-1", "text").getDataAddress().getType(), address.getType(), "type");
        assertNull(assets.resolveForAsset("missing"), "unknown asset");
    }

    private static void inject(Object target, String field, Object value, Class<?> type) throws Exception {
        var f = target.getClass().getDeclaredField(field);
        assertTrue(type.isAssignableFrom(f.getType()), field + " type");
        f.setAccessible(true);
        f.set(target, value);
    }
}
