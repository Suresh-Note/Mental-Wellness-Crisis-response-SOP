# AI interaction log

## How to read this record

In the two earlier text exports under `transcripts/archive/`, `[local-user]` replaces the Windows username for privacy.

The project used OpenAI Codex for design discussion, code changes, debugging, testing and documentation. The timeline below is an editorial summary. The linked exports preserve the recorded wording, including early proposals, corrections and progress updates. The exports overlap and have different endpoints.

## Development timeline

| Stage | Decision or observation | Record |
| --- | --- | --- |
| 1. Define the assignment | The developer explored how a Python pipeline could draft a procedure from evidence and run offline for interviewers. The early architecture discussion includes provider options considered during design. | [Assignment and architecture discussion](transcripts/project-thread-export.md#proposed-project-architecture) |
| 2. Build and run the pipeline | The developer chose Groq for live reviews and deterministic Mock decisions for offline use. The implementation conversation follows setup, the CLI and early handoff tests. | [Implementation conversation](transcripts/archive/project-conversation.md) |
| 3. Investigate an evidence gap | A handoff test exposed the need to review sections independently. Removing evidence for plan contents should leave that question open while preserving the supported applicability section. | [Recorded terminal session](transcripts/archive/terminal-output.txt) |
| 4. Exercise college scenarios | The developer requested synthetic college cases. The discussion follows the input, expected procedure and treatment of unsupported claims and missing local policy. | [College workflow and six cases](transcripts/project-thread-export.md#proposed-workflow-for-the-college-sop-assignment) |
| 5. Compare provider behaviour | A later evaluation used the hostel-log question to compare general privacy guidance with the evidence needed to identify authorised readers. | [Mock and Groq comparison](../evaluation/provider_comparison.md) |

## File index

### Where to look inside the records

| File | Location | What the reviewer will find |
| --- | --- | --- |
| Project thread export | Lines 424, 1484 and 1524 | Retrieval loop, proposed campus workflow and expected behaviour of six synthetic cases. |
| Earlier project conversation | Lines 570 and 1183 | Seven passing tests reported at that stage, followed later by documentation work. |
| First screenshot | Earlier conversation, line 146 | Attachment accompanying the developer's introduction of the assignment brief. |
| Second screenshot | Earlier conversation, line 289 | Attachment accompanying the build request, immediately before the handoff implementation discussion. |
| Terminal output | Lines 85–86 and 275–278 | Installation succeeded and three evaluation cases passed. A subsequent pytest invocation combined two commands and produced an argument error. The later seven-test result is recorded in the conversation. |

- [Project thread export](transcripts/project-thread-export.md) covers the assignment discussion through college test implementation. Its header describes omissions and redactions.
- [Earlier conversation export](transcripts/archive/project-conversation.md) is dated 11 December 2026 IST and ends during the Part 7 documentation work.
- [First attachment](transcripts/archive/attachment-1.png) and [second attachment](transcripts/archive/attachment-2.png) are displayed at their original positions in the earlier export.
- [Terminal output](transcripts/archive/terminal-output.txt) preserves the commands and results supplied during development. Test counts there refer to that stage of the project.

## Disclosure status

Shareable conversation URL: pending.

The [final main-thread conversation export](transcripts/final-project-thread.md) includes the later audit, training-policy discussion, interview preparation and clean-ZIP verification. The earlier snapshots remain available above.
