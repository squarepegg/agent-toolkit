package com.example.payments.workflow

import com.example.payments.database.InvoiceStateWriter

// TEST SCAFFOLDING: the permitted caller of InvoiceStateWriter.
class RecordPayment(private val writer: InvoiceStateWriter) {
    fun record(customerId: String, invoiceId: String) = writer.write(customerId, invoiceId)
}
