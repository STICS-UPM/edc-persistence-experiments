// Baseline: EDC control plane with its default in-memory stores.
dependencies {
    implementation(libs.edc.bom.controlplane.base)
    // Accepts every DSP token; identity is out of the scope of a persistence benchmark.
    implementation(libs.edc.iam.mock)
}
