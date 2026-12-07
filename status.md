# SchoolNote requirements status

## F7 — School absence policy

Implemented in the root portal. Both the parent and provider submission forms link to the same page. It covers the sample absence rules, deadlines, accepted reasons, and instructions for writing and sending a valid note. The published rules are labeled as fictional classroom policy.

## F8 — Note status email

Implemented in the root portal. The account that submitted the note receives a receipt and each approved, rejected, or returned-for-correction status. Staff comments are included in decision emails. The local classroom inbox uses fictional addresses and shows messages to their intended recipients. STARTTLS SMTP is available for a configured relay.

The application adds an empty queue to existing demo databases when it starts. The worker retries failed deliveries without holding up submission or review requests. The [classroom walkthrough](README.md#f7-and-f8-classroom-walkthrough) covers setup and presenter steps.

## Verification

The 63 root tests cover policy links, both sender roles, all four email events, inbox permissions, rollback, and retries. The 20 Lab 5 service tests and 14 Lab 5 HTTP tests also passed. In the browser rehearsal, the policy opened by keyboard with the form values preserved, the policy and inbox fit a 320-pixel viewport, and the review comments appeared in the correct sender inboxes. A local STARTTLS relay accepted a receipt and approval from SMTP mode.

## Presentation scope

The root portal uses the existing parent, provider, and attendance staff workflows. The classroom demo uses the separate demo database specified in the walkthrough. School approval of policy wording and relay configuration are rollout dependencies. N1–N3 remain team requirements.
