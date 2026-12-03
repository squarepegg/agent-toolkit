package com.example.payments.api.exceptions

// TEST SCAFFOLDING: stand-ins for the fictional Payments service's exception types.
class GatewayUnreachableException(message: String, cause: Throwable? = null) : RuntimeException(message, cause)

class GatewayAuthRejectedException(message: String) : RuntimeException(message)
