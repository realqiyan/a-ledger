# Whole-source option booking

The application owns broker parsing, option terms, source keys, notes and user
commands. The SDK owns historical journal computation, corrections, lots and
accounting queries. Each imported source is booked whole into the selected
portfolio. Users split input before recording when needed.

Source identity is `(source_system, external_key)`, independent of portfolio.
Unprocessed sources may be deleted. Successful posting or an existing recorded
association permanently prevents deletion, including after correction/reversal.
`source_processing` is the application idempotency record; its references and
application transaction details share the SDK's outer database transaction.

Preview freezes content, portfolio, business state and SDK state. Submission uses
that preview token and validates state again; any relevant change requires another
preview. A completed identical retry returns the durable original receipt.

Book known facts with notes for accepted discrepancies. When facts change, correct
the ledger through the common preview/commit flow. There is no independent
verification workflow or execution-allocation subsystem. Existing verification
and allocation evidence remains available as immutable historical audit materials.
Lot selection and cost/fee allocation inside accounting remain SDK responsibilities.

Ledger pages read SDK facts and totals; source pages read application records and
join details through explicit SDK identities. a-options retains its explicit
HALF_EVEN/REMAINING policies and fee-inclusive ETF cost choices.
