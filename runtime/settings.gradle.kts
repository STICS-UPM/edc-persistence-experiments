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

include(":launchers:memory")
include(":launchers:postgres")
include(":launchers:triplestore")
