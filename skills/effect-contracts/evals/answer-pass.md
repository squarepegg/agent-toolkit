Treat the 250 as a claim, not proof: it only means the next hop accepted the message. Wrap the tool in an effect contract:

- **Class:** irreversible (an email cannot be unsent). Never re-execute it blindly.
- **Idempotency key:** derive it from the refund's request id, and derive the Message-ID from the same key so the world can answer "was it sent?".
- **Precondition:** a fresh read confirms no message with that Message-ID exists yet.
- **Verify:** an independent read-back, such as the IMAP Sent folder or the provider API's delivery events, finds exactly one message with the right recipient, subject and body (normalise CRLF).
- **Reconcile:** if the call raises or the reply is lost (timeout, connection drop), look up the Message-ID: found means it was sent, so verify and do not resend; not found after a hard failure (connection refused, relay rejection) means one retry is safe; after a timeout or lost reply a miss proves nothing until the relay's in-flight window has passed or it confirms non-delivery, so wait, and if still unsure, stop.
- **On violation:** halt the run and alert someone; do not retry.

Prove it with a fault matrix before trusting it: a relay that drops the message, truncates the body, misroutes the recipient, and accepts then loses the reply. The clean path must pass (no false positives), each fault must halt or reconcile, and the unguarded retry loop should be shown sending twice on the lost reply.
