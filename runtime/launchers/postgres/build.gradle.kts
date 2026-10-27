// Same runtime as the baseline plus EDC's SQL stores on PostgreSQL. The SQL BOM replaces
// every in-memory store of the control plane; nothing else changes.
dependencies {
    implementation(libs.edc.bom.controlplane.base)
    implementation(libs.edc.iam.mock)
    implementation(libs.edc.bom.controlplane.sql)
}
