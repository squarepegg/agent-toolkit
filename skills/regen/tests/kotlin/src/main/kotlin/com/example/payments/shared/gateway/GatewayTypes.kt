package com.example.payments.shared.gateway

// TEST SCAFFOLDING: framework-free stand-ins for the shared Gateway types.
data class CachedRateCard(val version: String, val currency: String, val tableId: String)

data class GatewayCharge(val chargeId: String)
