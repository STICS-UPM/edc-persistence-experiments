package org.eclipse.edc.bench.dataplane;

import org.eclipse.edc.connector.dataplane.spi.Endpoint;
import org.eclipse.edc.connector.dataplane.spi.iam.PublicEndpointGeneratorService;
import org.eclipse.edc.runtime.metamodel.annotation.Inject;
import org.eclipse.edc.runtime.metamodel.annotation.Setting;
import org.eclipse.edc.spi.EdcException;
import org.eclipse.edc.spi.security.Vault;
import org.eclipse.edc.spi.system.ServiceExtension;
import org.eclipse.edc.spi.system.ServiceExtensionContext;

import java.security.KeyPair;
import java.security.KeyPairGenerator;
import java.security.spec.ECGenParameterSpec;
import java.util.Base64;

/**
 * The only code of ours in the measured runtime (plan decision D54). It lets the provider's
 * embedded data plane serve HttpData-PULL transfers in EDC 0.15.1:
 * <ul>
 *   <li>Registers a public endpoint generator for HttpData. EDC 0.15.1 ships none: the module that
 *   did, data-plane-public-api-v2, was last released for 0.14.1. Without it the data plane
 *   advertises no PULL transfer type and the provider answers "No dataplane found". Same call as
 *   EDC Samples transfer-03 (CustomProxyDataPlaneExtension), without the proxy that serves the
 *   data: the experiments never download it, so the endpoint is only written into the EDR.</li>
 *   <li>Stores a fresh EC key pair in the (in-memory) vault under the aliases data-plane-iam signs
 *   and verifies the EDR tokens with. EDC Samples seeds fixed keys (SeedVaultExtension); a key
 *   generated at start keeps key material out of the repository.</li>
 * </ul>
 */
public class BenchDataPlaneExtension implements ServiceExtension {

    static final String PRIVATE_KEY_ALIAS = "bench-dataplane-private-key";
    static final String PUBLIC_KEY_ALIAS = "bench-dataplane-public-key";

    @Setting(description = "Public endpoint written into the EDRs of HttpData-PULL transfers (not served).",
            key = "bench.dataplane.public.endpoint", defaultValue = "http://edc-provider:19291/public")
    private String publicEndpoint;

    @Inject
    private PublicEndpointGeneratorService generatorService;
    @Inject
    private Vault vault;

    @Override
    public String name() {
        return "Benchmark data plane support";
    }

    @Override
    public void initialize(ServiceExtensionContext context) {
        generatorService.addGeneratorFunction("HttpData", dataAddress -> Endpoint.url(publicEndpoint));

        var keyPair = generateKeyPair();
        vault.storeSecret(PRIVATE_KEY_ALIAS, pem("PRIVATE KEY", keyPair.getPrivate().getEncoded()));
        vault.storeSecret(PUBLIC_KEY_ALIAS, pem("PUBLIC KEY", keyPair.getPublic().getEncoded()));
    }

    private static KeyPair generateKeyPair() {
        try {
            var generator = KeyPairGenerator.getInstance("EC");
            generator.initialize(new ECGenParameterSpec("secp256r1"));
            return generator.generateKeyPair();
        } catch (Exception e) {
            throw new EdcException("Cannot generate the data plane token key pair", e);
        }
    }

    /** PKCS#8 (private) or X.509 SubjectPublicKeyInfo (public) DER, as PEM. */
    private static String pem(String type, byte[] der) {
        var body = Base64.getMimeEncoder(64, "\n".getBytes()).encodeToString(der);
        return "-----BEGIN " + type + "-----\n" + body + "\n-----END " + type + "-----\n";
    }
}
