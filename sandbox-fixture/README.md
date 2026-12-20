# FreshDocs sandbox fixture

**Synthetic test data only.** Copy these initial files into a dedicated disposable GitHub repository before enabling branch protection. Then create a source PR that adds `currency: string;` inside the PaymentRequest interface in src/payment.ts, leaving docs/payments.md unchanged. Have a different authorized collaborator approve the source PR, then merge it as a human. Expected proposed doc change: required fields amount and currency. Actual LLM output may abstain or be incorrect; inspect and record the result, never loosen safety thresholds to make the test pass.
