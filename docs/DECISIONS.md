# Decisions: where each one stands

What the builders chose on Bhavik's behalf, and what he said about it. "Accepted" is used only where he said so himself, with
the date. Merging a pull request is not the same as marking each choice in it, so those stay **Pending** until he does.
Update the row when he decides; don't add a second one.

| Choice | From | Status | What the hub does now |
|---|---|---|---|
| A new trade against the hub's verdict is warned about, never refused | PR 130 | **Accepted** 22 Dec 2026 ("Warn, but let me send it") | Amber line on the ticket. It needs the tick, like every amber line |
| Bull call spread and call diagonal cards stay, with their test result on the card | PR 133 | **Accepted** 22 Dec 2026 (card) | The tested line is the card's first note |
| The ZEBRA card stays, though with his real commission it only breaks even at a normal bid-ask | PR 138 | Pending | Shown, with that result as the card's first note |
| The new layout as a whole, on PC and phone | PR 136 | **Accepted** 23 Dec 2026 ("Merge and deploy") | Today, Book, Ideas, Review |
| The first area is called "Today", not "Now" | PR 136 | Pending | "Today" |
| The old Desk page (`/desk`) stays | PR 136 | Pending | Still there; nothing new is built on it |
| All layout steps in one pull request | PR 136 | Pending | Done that way. Claude's threads have one branch each |
| A close may go out on old or model prices, with a warning | PR 133 | Pending | Warned, never refused. Refusing could trap you in a trade |
| With the market shut, a new trade may be staged on last session's closing prices | PR 133 | Pending | Allowed; the ticket shows the time of the prices |
| The avoid list never blocks a close | PR 133 | Pending | The line is shown, the close goes through |
| Signal log follows a sample of ideas, not all of them | PR 125, 133 | Pending. Muse suggests all | Sample, named beside the averages (`signals.SAMPLE`). Claude would keep it: the ideas left out are mostly the same bet a few strikes apart |
| The same daily bar sent again within 2 hours stays "early" | PR 133 | Pending | 2 hours (`core/bars.SAME_BAR`) |
| Cash-secured put in the SMSF when the cash is unknown or old | PR 133, 138 | **Changed**, then **Accepted** 23 Dec 2026 (card; the other option was to keep the warning) | Was a warning. Now refused in the SMSF; in MGN it needs the tick and reads "on margin" |
| Check list beside Send | PR 136 | **Changed** 23 Dec 2026, Pending | Was: amber lines could be sent past. Now: red = no send; any amber or missing line = one tick for all of them |
| No answer from TWS about a staged order is normal | PR 137 | Pending | Reads "Sent to TWS: press Transmit there". The hub no longer claims it has seen the order |
