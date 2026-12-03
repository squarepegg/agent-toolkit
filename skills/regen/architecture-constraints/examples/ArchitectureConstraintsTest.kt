package com.example.payments.api.architecture

// Fitness functions (from architecture-constraints, 2026-10-14). Each carries a provenance header;
// check_provenance.py (regen-skill) validates the headers.
// Scope: classes on the api-service classpath (api-service, database, shared). payments-workflow
// is a separate deployable and is not imported here.

import com.tngtech.archunit.core.domain.JavaClasses
import com.tngtech.archunit.core.importer.ClassFileImporter
import com.tngtech.archunit.core.importer.ImportOption
import com.tngtech.archunit.lang.ArchRule
import com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noClasses
import io.micronaut.http.client.HttpClient
import io.micronaut.http.client.HttpClientConfiguration
import org.junit.jupiter.api.Test
import java.net.URL

class ArchitectureConstraintsTest {
    private val classes: JavaClasses =
        ClassFileImporter()
            .withImportOption(ImportOption.DoNotIncludeTests())
            .importPackages("com.example.payments")

    /**
     * @fitness
     * Rule: Only payments-workflow (and the database module itself) may use InvoiceStateWriter.
     * Reason: dunning state has one logical writer. RecordPayment does read-modify-write, and
     *   the workflow engine serialises it per customerId-invoiceId key (WorkflowClient.kt:47). A second writer
     *   would race that read-modify-write and corrupt the dunning counters.
     * Set by: the platform team, 2026-05-21
     * Source: deletion-test 2026-10-14 (mutation ownership)
     * Revisit when: refund recording (PRD stretch) needs to write refundedInPeriod, or dunning
     *   state moves out of the relational database.
     * Regeneration test: yes — a regenerated api-service writing dunning directly would pass
     *   every test and double-apply or lose dunning attempts under concurrency.
     */
    private val onlyWorkflowWritesDunning: ArchRule =
        noClasses()
            .that()
            .resideOutsideOfPackages("com.example.payments.workflow..", "com.example.payments.database..")
            .should()
            .dependOnClassesThat()
            .haveFullyQualifiedName("com.example.payments.database.InvoiceStateWriter")
            .because("dunning state has a single logical writer (RecordPayment via the workflow engine)")

    /**
     * @fitness
     * Rule: payments-shared depends on no framework: no Micronaut, Koin, the workflow SDK, the Postgres driver or Micrometer.
     * Reason: shared is consumed by two runtimes, api-service (Micronaut) and payments-workflow
     *   (Koin + the workflow SDK). A framework dependency in shared drags one runtime into the other.
     * Set by: the platform team, recorded in the project README
     * Source: README "Pure-Kotlin types + interfaces (no Micronaut deps)"; payments-shared/build.gradle.kts
     * Revisit when: api-service and workflow merge into one runtime.
     * Regeneration test: yes — a regenerated shared using Micronaut annotations would break the workflow build.
     */
    private val sharedIsFrameworkFree: ArchRule =
        noClasses()
            .that()
            .resideInAPackage("com.example.payments.shared..")
            .should()
            .dependOnClassesThat()
            .resideInAnyPackage(
                "io.micronaut..",
                "org.koin..",
                "io.temporal..",
                "org.postgresql..",
                "io.micrometer..",
            )

    /**
     * @fitness
     * Rule: Gateway HTTP clients are built only by newGatewayHttpClient (GatewayHttpClient.kt).
     * Reason: Gateway sits behind a cross-cluster LB that reaps idle connections. The factory applies
     *   idle-pool eviction; callers pair it with retryOnConnectionReset. A client built elsewhere
     *   silently loses the hardening.
     * Set by: the platform team, 2026-06-11
     * Source: production incident (prod: ~6 failed charge attempts in ~7h); audit 2026-10-14 #2, #3
     * Revisit when: Gateway is reached in-cluster without an idle-reaping LB, or the client library changes.
     * Regeneration test: yes — the regression is invisible in tests and shows up as sporadic failed charges in prod.
     */
    private val onlyFactoryBuildsMicronautClients: ArchRule =
        noClasses()
            .that()
            .doNotHaveFullyQualifiedName("com.example.payments.api.clients.GatewayHttpClientKt")
            .should()
            .callMethod(HttpClient::class.java, "create", URL::class.java)
            .orShould()
            .callMethod(HttpClient::class.java, "create", URL::class.java, HttpClientConfiguration::class.java)
            .orShould()
            .dependOnClassesThat()
            .haveFullyQualifiedName("io.micronaut.http.client.DefaultHttpClientConfiguration")

    /**
     * @fitness
     * Rule: HealthController (/healthz, /readyz) depends on no downstream (Gateway, the database, the workflow engine, rate
     *   cache) and not on RateRegistry.
     * Reason: probing a dependency pulls pods out of service when the right behaviour is to accept and queue the charge
     *   (202 { status: "queued", degraded: true }). Gating readiness on the rate registry deadlocks
     *   rollouts: no traffic reaches an unready pod, so it never becomes ready.
     * Set by: the platform team, recorded in HealthController KDoc
     * Source: HealthController.kt:8-23 (KDoc; the registry deadlock is :15-22); design doc §12 (local only)
     * Revisit when: readiness needs a dependency that cannot be queued, or a service-level Gateway credential exists.
     * Regeneration test: yes — "improving" readyz to check Gateway is a plausible regeneration and breaks rollouts.
     */
    private val readinessIsDependencyFree: ArchRule =
        noClasses()
            .that()
            .haveSimpleName("HealthController")
            .should()
            .dependOnClassesThat()
            .resideInAnyPackage(
                "com.example.payments.api.clients..",
                "com.example.payments.api.providers..",
                "com.example.payments.database..",
                "com.example.payments.shared.gateway..",
                "org.postgresql..",
            ).orShould()
            .dependOnClassesThat()
            // lives in api.services; gating /readyz on it being populated is the deadlock in the KDoc
            .haveFullyQualifiedName("com.example.payments.api.services.RateRegistry")

    @Test fun `only workflow writes dunning state`() = onlyWorkflowWritesDunning.check(classes)

    @Test fun `payments-shared is framework-free`() = sharedIsFrameworkFree.check(classes)

    @Test fun `only the Gateway factory builds Micronaut http clients`() = onlyFactoryBuildsMicronautClients.check(classes)

    @Test fun `readiness and liveness probe no dependency`() = readinessIsDependencyFree.check(classes)
}
