// Data plane of the provider (plan decision D54): EDC 0.15.1's data plane modules, embedded in
// the provider connector of every variant, plus BenchDataPlaneExtension. The connector under
// test (the consumer) does not include it. Same modules as the provider connector of EDC
// Samples transfer-00 (data-plane-core, -self-registration, -signaling-api, -http, -iam, and
// control-plane-api-client, through which the data plane reports a flow's end to the control plane).
// Its own stores (data flows, access tokens) stay EDC's in-memory defaults in every variant;
// the data plane instance store is the control plane's, i.e. the variant's.
dependencies {
    implementation(libs.edc.control.plane.api.client)
    implementation(libs.edc.data.plane.core)
    implementation(libs.edc.data.plane.self.registration)
    implementation(libs.edc.data.plane.signaling.api)
    implementation(libs.edc.data.plane.http)
    implementation(libs.edc.data.plane.iam)
}
