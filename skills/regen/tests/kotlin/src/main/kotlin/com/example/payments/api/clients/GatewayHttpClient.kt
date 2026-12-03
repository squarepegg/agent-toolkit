package com.example.payments.api.clients

// TEST SCAFFOLDING: a minimal client with the retry/classification policy that
// GatewayWireContractTest states at the wire, so that test can run against RawHttpStub.
// Policy: a dropped connection is retried up to maxConnectionRetries; a timeout or an HTTP
// error status is never retried; 401/403 are auth rejections, everything else is an outage.

import com.example.payments.api.config.GatewayConfig
import com.example.payments.api.exceptions.GatewayAuthRejectedException
import com.example.payments.api.exceptions.GatewayUnreachableException
import com.example.payments.shared.gateway.CachedRateCard
import com.example.payments.shared.gateway.GatewayCharge
import java.io.IOException
import java.net.URI
import java.net.http.HttpClient
import java.net.http.HttpRequest
import java.net.http.HttpResponse
import java.net.http.HttpTimeoutException
import java.time.Duration

/** The single place that builds clients (the rule in ArchitectureConstraintsTest). */
fun newGatewayHttpClient(): HttpClient = HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1).build()

class GatewayHttpClient(private val config: GatewayConfig) : AutoCloseable {
    private val http = newGatewayHttpClient()

    @Suppress("UNUSED_PARAMETER")
    suspend fun chargeInvoices(
        rateCard: CachedRateCard,
        invoiceIds: List<String>,
        customerId: String,
        apiKey: String,
    ): List<GatewayCharge> {
        val request =
            HttpRequest.newBuilder(URI.create(config.baseUrl + "/charges"))
                .timeout(Duration.ofMillis(config.timeoutMs))
                .header("Authorization", "Bearer $apiKey")
                .POST(HttpRequest.BodyPublishers.ofString("""{"customer":"$customerId","invoices":${invoiceIds.map { "\"$it\"" }}}"""))
                .build()
        var attempt = 0
        while (true) {
            try {
                val response = http.send(request, HttpResponse.BodyHandlers.ofString())
                return when (val status = response.statusCode()) {
                    in 200..299 -> Regex("\"chargeId\":\"([^\"]+)\"").findAll(response.body()).map { GatewayCharge(it.groupValues[1]) }.toList()
                    401, 403 -> throw GatewayAuthRejectedException("gateway rejected credentials: $status")
                    else -> throw GatewayUnreachableException("gateway status $status")
                }
            } catch (e: HttpTimeoutException) {
                throw GatewayUnreachableException("gateway timed out", e)
            } catch (e: IOException) {
                if (attempt++ >= config.maxConnectionRetries) throw GatewayUnreachableException("gateway connection failed", e)
            }
        }
    }

    // JDK HttpClient is closeable only on 21+, which is the pinned toolchain.
    override fun close() = http.close()
}
