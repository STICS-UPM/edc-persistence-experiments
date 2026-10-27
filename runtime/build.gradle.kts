plugins {
    java
    alias(libs.plugins.shadow) apply false
}

subprojects {
    apply(plugin = "java")
    apply(plugin = "com.gradleup.shadow")

    java {
        toolchain {
            languageVersion.set(JavaLanguageVersion.of(17))
        }
    }

    tasks.withType<com.github.jengelman.gradle.plugins.shadow.tasks.ShadowJar> {
        // EDC discovers extensions through META-INF/services: they must be merged, not overwritten.
        mergeServiceFiles()
        // Shadow 9 drops duplicate entries before merging unless duplicates are included.
        duplicatesStrategy = DuplicatesStrategy.INCLUDE
        archiveFileName.set("connector.jar")
        manifest {
            attributes["Main-Class"] = "org.eclipse.edc.boot.system.runtime.BaseRuntime"
        }
    }
}
