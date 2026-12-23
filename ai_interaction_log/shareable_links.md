# AI interaction log

## How to read this record

The project used OpenAI Codex for design discussion, code changes, debugging, testing and documentation. The timeline below is an editorial summary. The linked exports preserve the recorded wording, including early proposals, corrections and progress updates. The exports overlap and have different endpoints.

## Development timeline

| Stage | Decision or observation | Record |
| --- | --- | --- |
| 1. Define the assignment | The developer explored how a Python pipeline could draft a procedure from evidence and run offline for interviewers. The early architecture discussion includes provider options considered during design. | [Assignment and architecture discussion](transcripts/project-thread-export.md#proposed-project-architecture) |
| 2. Build and run the pipeline | The developer chose Groq for live reviews and deterministic Mock decisions for offline use. The implementation conversation follows setup, the CLI and early handoff tests. | [Main thread, lines 400–463](transcripts/final-project-thread.md) |
| 3. Investigate an evidence gap | A handoff test exposed the need to review sections independently. Removing evidence for plan contents should leave that question open while preserving the supported applicability section. | [Main thread, lines 615–653](transcripts/final-project-thread.md) |
| 4. Exercise college scenarios | The developer requested synthetic college cases. The discussion follows the input, expected procedure and treatment of unsupported claims and missing local policy. | [College workflow and six cases](transcripts/project-thread-export.md#proposed-workflow-for-the-college-sop-assignment) |
| 5. Compare provider behaviour | A later evaluation used the hostel-log question to compare general privacy guidance with the evidence needed to identify authorised readers. | [Mock and Groq comparison](../evaluation/provider_comparison.md) |

## File index

- [Project thread export](transcripts/project-thread-export.md) covers the assignment discussion through college test implementation. Its header describes omissions and redactions.
- [Final main-thread conversation export](transcripts/final-project-thread.md) includes the later audit, training-policy discussion, interview preparation and clean-ZIP verification.

## Disclosure status

The shareable conversation URL is pending.
