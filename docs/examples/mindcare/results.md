# MindCare Mental Wellness (Demo)

These 15 examples use fictional service policies. India is a sample jurisdiction label. No organisation has approved these clauses, and this exercise does not establish legal compliance or suitability for patient care.

## What the software checked

The offline Mock run used the stress and sleep case and the 12-chapter sample profile in an isolated copy of the configuration. The service audit moved from 72.18 to 100 out of 100. All 15 sample clauses matched. Professional review remains pending and publication is blocked.

The last column shows the result of changing just that policy's checksum in a separate test. Each time the other 14 clauses still matched. The example outcomes describe what a reviewer could look for in a practice exercise. No staff actions were observed or verified.

| ID | Topic | Owner | Example outcome | Sample check | Changed checksum |
| --- | --- | --- | --- | --- | --- |
| POL-09 | CH-01/Service scope | Service director | A request outside the assigned role is routed to the supervisor. The record identifies who can take it. | Matched | Rejected |
| POL-10 | CH-02/Clinical ownership | Clinical director | The incoming clinician accepts the handover and records the next action and due time. | Matched | Rejected |
| POL-05 | CH-03/Physical symptoms | Medical lead | The record separates reported symptoms from interpretation and includes the medical reviewer's acknowledgement. | Matched | Rejected |
| POL-06 | CH-03/Assessment protocol | Assessment lead | The assessment separates observations from conclusions and identifies who will review outstanding questions. | Matched | Rejected |
| POL-03 | CH-05/Emergency route | Emergency planning lead | The exercise identifies an unavailable primary route and records the backup route from the test directory. | Matched | Rejected |
| POL-04 | CH-05/Emergency transfer | Emergency care lead | The first team declines the transfer. The log shows who retained responsibility until the next team accepted. | Matched | Rejected |
| POL-11 | CH-06/Referral criteria | Referral coordinator | A declined referral goes back to the referring clinician with a documented alternative and an owner. | Matched | Rejected |
| POL-01 | CH-07/On-call cover | Duty manager | The primary on-call role is unavailable. The backup accepts and the handover time is recorded. | Matched | Rejected |
| POL-02 | CH-07/Escalation if unreachable | Clinical lead | A missed check-in has a contact log, a named role responsible for the next attempt and a review time. | Matched | Rejected |
| POL-07 | CH-08/Consent and exceptions | Privacy officer | A request with withdrawn consent goes to the designated reviewer. The log records the decision and its basis. | Matched | Rejected |
| POL-08 | CH-09/Record controls | Records manager | A user without the required role is denied access. The test record stays protected during a retention hold. | Matched | Rejected |
| POL-12 | CH-10/Discharge arrangements | Discharge coordinator | The simulated handover records receipt of the plan and assigns each outstanding task. | Matched | Rejected |
| POL-13 | CH-10/Follow-up ownership | Continuity lead | The follow-up clinician records the agreed contact method and the next action after a missed appointment. | Matched | Rejected |
| POL-14 | CH-11/Competency review | Training lead | The assessor records a missed handover step and schedules another exercise before sign-off. | Matched | Rejected |
| POL-15 | CH-12/Clinical governance | Governance lead | The document owner marks the old copy withdrawn and confirms the current version and next review date. | Matched | Rejected |

## Files

- [Sample policy entries](sample_register.json) contain the 15 clauses, roles, dates and fictional source references. The sample profile uses the reserved harbour.example.invalid host. Its URLs are placeholders for tests.
- [Sample checksums](sample_approvals.json) match these example entries only. A matching checksum detects changes to the entry. It cannot authenticate a reviewer or prove approval.
- [Review checklist](../../../config/service_policy_drafts.json) lists the evidence and exercise for each topic.

The built-in sample defaults to Harbour Practice. The local MindCare example adds an explicit `"profile": "sample"` marker to the sample checksums in `policies/approvals.json`. This supplies fictional evidence only in sample mode. Keep the live policy drafts and approvals separate.
