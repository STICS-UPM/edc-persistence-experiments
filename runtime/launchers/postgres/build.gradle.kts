// Same runtime as the baseline plus EDC's SQL stores on PostgreSQL. The SQL BOM replaces
// every in-memory store of the control plane; nothing else changes.
dependencies {
    implementation(libs.edc.bom.controlplane.base)
    implementation(libs.edc.iam.mock)
    // Provider image only (Dockerfile DATAPLANE=true): the embedded data plane of D54.
    if (project.hasProperty("withDataPlane")) implementation(project(":launchers:dataplane"))
    implementation(libs.edc.bom.controlplane.sql)
}
