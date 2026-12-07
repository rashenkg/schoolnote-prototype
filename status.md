# SchoolNote requirements status

## F3 — Correction resubmission

The original parent or provider sees staff feedback on a note awaiting correction. The sender can revise and resubmit it under the same note number. The app saves the previous document, keeps review history, reopens staff review, and queues a receipt for that correction. Stale or repeated requests cannot apply to a newer correction cycle.

## F7 — School absence policy

Implemented in the root portal. Both the parent and provider submission forms link to the same page. It covers the sample absence rules, deadlines, accepted reasons, and instructions for writing and sending a valid note. The published rules are labeled as fictional classroom policy.

## F8 — Note status email

Implemented in the root portal. The account that submitted the note receives a receipt and each approved, rejected, or returned-for-correction status. Staff comments are included in decision emails. The local classroom inbox uses fictional addresses and shows messages to their intended recipients. STARTTLS SMTP is available for a configured relay.

The application adds an empty queue to existing demo databases when it starts. The worker retries failed deliveries without holding up submission or review requests. The [classroom walkthrough](README.md#f7-and-f8-classroom-walkthrough) covers setup and presenter steps.

## F6 — Edit or withdraw a note

Implemented in the root portal. While a note is Pending and unreviewed, the parent who sent it can edit it (the form opens with the current answers) or withdraw it. Each change first saves the current version in `note_versions`, and parents and staff can download every saved version. Reviewed and withdrawn notes are locked by the API and by database triggers. Withdrawn notes stay in the history, and staff can no longer review them. Edits and withdrawals send no email. The [walkthrough](README.md#f6-and-f9-classroom-walkthrough) covers the presenter steps.

## F9 — Technical help

Implemented in the root portal. Parents send a help request from **Get help** and see replies there. Staff at the parent's school see requests under **Help requests** with an open count, reply, and set Open, In progress or Resolved. Requests stay within the family and the school.

Existing demo databases gain the new tables when the application starts, and `note_metadata` is rebuilt once to allow the withdrawn status with every row kept.

## Verification

All 93 root tests passed with F3, along with 20 Lab 5 service tests and 14 Lab 5 HTTP tests. The new tests cover parent and provider corrections, original sender scope, version downloads, retained and replaced files, stale and competing submissions, receipt rollback, and the notification database upgrade.

The F3 browser rehearsal verified parent and provider correction forms, prefilled content and staff feedback, resubmission with the same note number, staff approval with an earlier version available, and the expected captured emails.

The browser rehearsal covered the four signed-in roles. Maria opened the policy by keyboard with her form intact, edited and withdrew a pending note, and sent a help request. Dr. Sam submitted a provider note. Casey recorded all three review decisions and resolved the help request. The expected review comments appeared in the two sender inboxes, and Maria could see that her help request was resolved. An upgrade of a copy of the previous demo database preserved attendance, notes, review history, and five captured emails.

## Presentation scope

The root portal uses the existing parent, provider, attendance staff, and administrator workflows. The classroom demo uses the separate demo database specified in the walkthrough. Teacher access (part of F5) and N1–N3 remain team requirements. School approval of policy wording and relay configuration are rollout dependencies.
