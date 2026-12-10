// Variant of D92: the triplestore launcher with the stores that also write each entity as RDF
// triples (branch rdf-triples of the extension). Same runtime as the baseline plus the SPARQL stores of the triplestore extension, which
// replace the in-memory stores that the SQL BOM replaces in the postgres variant (asset,
// policy, contract definition, negotiation, transfer, EDR, data plane instance).
// The extension's sources are not versioned here: runtime/triplestore/fetch_extension.sh
// downloads them at a pinned commit and applies the documented patches.
dependencies {
    implementation(libs.edc.bom.controlplane.base)
    implementation(libs.edc.iam.mock)
    // Provider image only (Dockerfile DATAPLANE=true): the embedded data plane of D54.
    if (project.hasProperty("withDataPlane")) implementation(project(":launchers:dataplane"))
    implementation(libs.sparql.streamline)
    // FN-2/FN-3: the stores evaluate query criteria with EDC's own resolvers (also in the BOM at runtime).
    implementation(libs.edc.query.lib)
    implementation(libs.edc.store.lib)
    // D92: the Management API transformers that write each entity as JSON-LD (the RDF projection).
    // All are already in the runtime through the control-plane BOM; listed for compilation.
    implementation("org.eclipse.edc:control-plane-transform:0.15.1")
    implementation("org.eclipse.edc:api-lib:0.15.1")
    implementation("org.eclipse.edc:transform-lib:0.15.1")
    implementation("org.eclipse.edc:json-ld-lib:0.15.1")
    implementation("org.eclipse.edc:json-lib:0.15.1")

    // N1 of the test plan: the stores on an in-memory Jena dataset (runtime/triplestore/tests).
    testImplementation(platform(libs.junit.bom))
    testImplementation(libs.junit.jupiter)
    testImplementation(libs.edc.json.lib)
    testImplementation(libs.jena.tdb2)
    testRuntimeOnly(libs.junit.platform.launcher)
}

tasks.test {
    useJUnitPlatform {
        // KnownDefectTest describes open defects as the correct behaviour, so it fails until they
        // are fixed: it runs only on request (-PknownDefects) and never with the default tests.
        if (project.hasProperty("knownDefects")) includeTags("known-defect") else excludeTags("known-defect")
    }
    testLogging {
        events("passed", "failed", "skipped")
        exceptionFormat = org.gradle.api.tasks.testing.logging.TestExceptionFormat.FULL
    }
}

tasks.named("compileJava") {
    doFirst {
        if (!file("src/main/java").exists()) {
            throw GradleException(
                "Triplestore extension sources missing: run runtime/triplestore/fetch_extension.sh --rdf first")
        }
    }
}
