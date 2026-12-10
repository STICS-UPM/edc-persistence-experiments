rootProject.name = "edc-persistence-runtime"

pluginManagement {
    repositories {
        mavenCentral()
        gradlePluginPortal()
    }
}

dependencyResolutionManagement {
    repositories {
        mavenCentral()
    }
}

include(":launchers:dataplane")
include(":launchers:memory")
include(":launchers:postgres")
include(":launchers:triplestore")
include(":launchers:triplestore-rdf")
