package com.example.payments.api.clients

/**
 * Durable evaluations (from eval-tiering, 2026-10-14).
 *
 * Requirement: the Gateway client's retry and error-classification policy, stated at the
 * wire, so it survives a rewrite of GatewayHttpClient or retryOnConnectionReset.
 * Source: implementation-memory-audit 2026-10-14 rows #1, #2, #6; PR-B; commit-B.
 * Survives a rewrite because: it asserts what Gateway observes (request count) and how the
 * outcome is classified, not which internal function ran.
 *
 * Twin of GatewayRetryTest (internal helper, Micronaut exception types). Keep both.
 */

import com.example.payments.api.config.GatewayConfig
import com.example.payments.api.exceptions.GatewayAuthRejectedException
import com.example.payments.api.exceptions.GatewayUnreachableException
import com.example.payments.shared.gateway.CachedRateCard
import com.example.payments.shared.gateway.GatewayCharge
import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.collections.shouldHaveSize
import io.kotest.matchers.shouldBe
import kotlinx.coroutines.runBlocking
import org.junit.jupiter.api.Test

class GatewayWireContractTest {
    private val rateCard = CachedRateCard(version = "v1", currency = "USD", tableId = "rates-1")
    private val oneCharge = """{"charges":[{"chargeId":"c-1","status":"captured"}]}"""

    /** One call through a fresh client, closed afterwards (it is not Micronaut-managed). */
    private suspend fun call(
        stub: RawHttpStub,
        retries: Int = 1,
        timeoutMs: Long = 200,
    ): List<GatewayCharge> {
        val client =
            GatewayHttpClient(
                GatewayConfig().apply {
                    baseUrl = stub.baseUrl
                    this.timeoutMs = timeoutMs
                    maxConnectionRetries = retries
                },
            )
        try {
            return client.chargeInvoices(rateCard, listOf("inv-1"), "cust-1", "key")
        } finally {
            client.close()
        }
    }

    @Test
    fun `a connection dropped before the response is retried once and the call succeeds`(): Unit =
        runBlocking {
            RawHttpStub(StubAction.Drop, StubAction.Respond(200, oneCharge)).use { stub ->
                call(stub) shouldHaveSize 1
                stub.requests shouldHaveSize 2
            }
        }

    @Test
    fun `with retries disabled a dropped connection is an outage and Gateway sees one request`(): Unit =
        runBlocking {
            RawHttpStub(StubAction.Drop).use { stub ->
                shouldThrow<GatewayUnreachableException> { call(stub, retries = 0) }
                stub.requests shouldHaveSize 1
            }
        }

    @Test
    fun `a response slower than the timeout is never retried`(): Unit =
        runBlocking {
            RawHttpStub(StubAction.Stall(millis = 600)).use { stub ->
                shouldThrow<GatewayUnreachableException> { call(stub, retries = 3, timeoutMs = 200) }
                stub.requests shouldHaveSize 1
            }
        }

    @Test
    fun `an http error status is never retried`(): Unit =
        runBlocking {
            RawHttpStub(StubAction.Respond(503)).use { stub ->
                shouldThrow<GatewayUnreachableException> { call(stub, retries = 3) }
                stub.requests shouldHaveSize 1
            }
        }

    @Test
    fun `gateway 401 and 403 are auth rejections, not outages`(): Unit =
        runBlocking {
            for (status in listOf(401, 403)) {
                RawHttpStub(StubAction.Respond(status)).use { stub ->
                    shouldThrow<GatewayAuthRejectedException> { call(stub) }
                    stub.requests.size shouldBe 1
                }
            }
        }
}
