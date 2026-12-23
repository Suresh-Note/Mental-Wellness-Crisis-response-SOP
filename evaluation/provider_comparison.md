# Mock and Groq review comparison

Run started 2026-12-12T17:03:13+00:00. One observation per provider and case.
Elapsed wall time includes provider setup, review, retries and export. The timer stops before checksum verification. Retries count workflow retries across sections.

| Case | Provider / model | Outcome | Accepted citations | Open items | Retries | Seconds |
| --- | --- | --- | --- | --- | ---: | ---: |
| [supported](<../outputs/supported-09cb0701cca04c7cb7320e901a190f09/evidence_report.md>) | Mock | supported | MHCA-98-3 | None | 0 | 0.031 |
| [supported](<../outputs/supported-e3ca9e3ae02a45ed9c9899c2f786b03a/evidence_report.md>) | Groq / openai/gpt-oss-120b | supported | MHCA-98-3 | None | 0 | 2.981 |
| [privacy_request](<../outputs/college_crisis-15c5738cb4814fb79f82e8959ea7cab0/evidence_report.md>) | Mock | partially_supported | WHO-PFA-PRIVACY | Verify which staff roles may access the hostel log under the current hostel-records policy. | 0 | 0.022 |
| [privacy_request](<../outputs/college_crisis-29aac03b7e4c4664bef9401a914df944/evidence_report.md>) | Groq / openai/gpt-oss-120b | partially_supported | WHO-PFA-PRIVACY | Verify which staff roles may access the hostel log under the current hostel-records policy. | 0 | 2.236 |
| [retry_recovery](<../outputs/retry_recovery-9d813b3e531e4bb2931bc5a32c9c62dc/evidence_report.md>) | Mock | supported | MHCA-98-3 | None | 1 | 0.021 |
| [retry_recovery](<../outputs/retry_recovery-b5c4cf6550b64fc5a101134cb4daee5f/evidence_report.md>) | Groq / openai/gpt-oss-120b | supported | MHCA-98-3 | None | 1 | 5.079 |

The supported case asks whether discharge planning applies. The retry case asks the same question and supplies both providers with an initial search that retrieves a neighbouring provision.

In the privacy case, the workflow keeps the hostel-log access decision open because the demo has no approved college policy passage. Only the general privacy section goes to the reviewer.
