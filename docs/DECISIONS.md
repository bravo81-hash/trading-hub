# Decisions: where each one stands

What the builders chose on Bhavik's behalf, and what he said about it. "Accepted" is used only where he said so himself, with
the date. Merging a pull request is not the same as marking each choice in it, so those stay **Pending** until he does.
Update the row when he decides; don't add a second one.

| Choice | From | Status | What the hub does now |
|---|---|---|---|
| A new trade against the hub's verdict is warned about, never refused | PR 130 | **Accepted** 22 Dec 2026 ("Warn, but let me send it") | Amber line on the ticket. It needs the tick, like every amber line |
| Bull call spread and call diagonal cards stay, with their test result on the card | PR 133 | **Accepted** 22 Dec 2026 (card), on that day's numbers. The replay with his real commission is a little worse: bull call -11.8% (was -9.5%), diagonal -4.8% (was -4.5%), crossing the bid-ask | The tested line is the card's first note |
| The ZEBRA card stays, though with his real commission it only breaks even at a normal bid-ask | PR 138 | Pending | Shown, with that result as the card's first note |
| The new layout as a whole, on PC and phone | PR 136 | Pending. He asked for it ("Pick the best from all these and yours and then build it", 23 Dec 2026) and had it merged; he has not said yet whether it works for him. It stood here as accepted for a day, against the rule above | Today, Book, Ideas, Review |
| The first area is called "Today", not "Now" | PR 136 | Pending | "Today" |
| The old Desk page (`/desk`) is gone; its good parts are in the hub | PR 136, 24 Dec 2026 | **Accepted** 24 Dec 2026 ("incorporate properly of their features and functionalities ... then we don't need to have that html in the app"), if it makes things better overall | Ideas → Strategies, the Modeler's chart, and ideas for a held trade. An old bookmark opens Strategies |
| All layout steps in one pull request | PR 136 | Pending | Done that way. Claude's threads have one branch each |
| A close may go out on old or model prices, with a warning | PR 133 | Pending | Warned, never refused. Refusing could trap you in a trade |
| With the market shut, a new trade may be staged on last session's closing prices | PR 133 | Pending | Allowed; the ticket shows the time of the prices |
| The avoid list never blocks a close | PR 133 | Pending | The line is shown, the close goes through |
| Signal log follows a sample of ideas, not all of them | PR 125, 133 | Pending. Muse suggests all | Sample, named beside the averages (`signals.SAMPLE`). Claude would keep it: the ideas left out are mostly the same bet a few strikes apart |
| The same daily bar sent again within 2 hours stays "early" | PR 133 | Pending | 2 hours (`core/bars.SAME_BAR`) |
| Cash-secured put in the SMSF when the cash is unknown or old | PR 133, 138 | **Changed**, then **Accepted** 23 Dec 2026 (card; the other option was to keep the warning) | Was a warning. Now refused in the SMSF; in MGN it needs the tick and reads "on margin" |
| Check list beside Send | PR 136 | **Changed** 23 Dec 2026, Pending | Was: amber lines could be sent past. Now: red = no send; any amber or missing line = one tick for all of them |
| No answer from TWS about a staged order is normal | PR 137 | Pending | Reads "Sent to TWS: press Transmit there". The hub no longer claims it has seen the order |
| Tickets sent today count toward the size caps until the book shows them | fourth review | Pending | The size line names them: "With it and ticket #12, ..." |
| A long put covers a short put only inside the same order | fourth review | Pending | Two separate orders: the short put needs its full cash, since one can fill without the other |
| Changing the account or the structure sets the lots back to 1 and clears the tick | fourth review | Pending | Done that way |
| Paper trades are judged on the price in the last 15 minutes, which stands in for the close | PR 133, fourth review | Pending. Muse suggests yesterday's close | Last 15 minutes. Yesterday's close would act a full day late |
| The phone calls a reading old after 45 minutes in the session | PR 136 | Pending | 45 minutes. The PC is stricter, but the copy itself is only made about every 10 minutes |
| Python packages are pinned by version, without file hashes | PR 138 | Pending | `backend/constraints.txt` |
| A stock idea built before the close can still say Take | fifth review | Pending. Muse suggests lowering it | Stays Take, with "before the close" beside the price. He trades in the last hour, so nearly every idea would be lowered |
| Limits are values he types, tries and then keeps | 24 Dec 2026 | **Accepted** 24 Dec 2026 ("build in a way where I can input values myself and test it out as I go and once I'm happy with it, I'll keep it") | Book → Limits → Try values. A trial changes nothing in force |
| The three limits that lead the page: one bad trade, a 5% day, a 10% crash | 24 Dec 2026 | Pending | Shown first, off until he sets them. The older worst-case limits stay as they were until he switches them off |
| A kept value that is looser waits for the next US session; a tighter one applies now | 11 Nov 2026, kept 24 Dec 2026 | Pending for the new page | Same rule as before, said beside the Keep button |
| What a "bad result" is: A14 28% of margin (measured), a card with a stop 1.4 times it, a bare short put its stock 20% lower, anything else all it can lose | 24 Dec 2026 | Pending. Only the A14 share is measured, the rest is judgement | The A14 share is a value he can change on the page |
| A roll goes to Stage as one order, never more lots than he holds | 24 Dec 2026 | Pending | Stocks and ETFs. TWS may fill it as one combo only |
| Each trade gets its whole plan before it is sent, for index and stock strategies | 24 Dec 2026 | **Accepted** 24 Dec 2026 ("I want that whole trade plan defined at the start and that's for index as well as stocks with all the strategies we have in the app") | Saved with the ticket, checked every day after |
| New features are drawn, not only written | 24 Dec 2026 | **Accepted** 24 Dec 2026 ("make this and any other features I ever ask very visually informative as best as possible") | A picture first, words in the tooltip |
| A structure the hub has no rule for gets a general guide: half of the most it can make, half of the most it can lose, out with 21 days left | 24 Dec 2026 | Pending. Judgement, not tested | Marked "General guide"; he can type his own numbers |
| His own target, stop or date on a trade takes the place of the hub's on every page | 24 Dec 2026 | Pending | Marked "yours". An empty box is the hub's number again |
| "How it ends" is a simulation from today's option prices, with no trend | 24 Dec 2026 | Pending | Said in its tooltip. It is not a test and shows no edge |
| Strategies the tests rejected, and ones only a video vouches for, are listed with the reason and offered nowhere | 24 Dec 2026 | Pending | Ideas → Strategies → Looked at, not used. Any of them can still be built by hand in the Modeler |
| Ideas for a held trade are a short fixed list per shape | 24 Dec 2026 | Pending. Judgement, not tested | The first three are priced when he opens the trade. No idea leaves a short call uncovered or rolls a put for a debit |
| "Fits" in the Modeler never contradicts the verdict | 24 Dec 2026 | Pending | What the verdict says to stand aside from loses its "fits" mark |
| ONE stays as the trade book; the hub adds Optiverse's best ideas on ONE's data | 24 Dec 2026 | **Accepted** 24 Dec 2026 ("Keep ONE, add Optiverse ideas") | No trade book of the hub's own for now |
| A stressed stock moves by its one-year beta to SPX, RUT 1.2 times | 24 Dec 2026 | Pending. Judgement | In a crash stocks often move more alike than their beta says; said in the tooltip as how it is done |
| In the stress test a volatility jump reaches long options less, by the square root of time | 24 Dec 2026 | Pending. Rule of thumb, not measured | Limits and Overnight gap still move every option by the full amount, so they are the stricter pages |
| A trade's result is shared between time, price and volatility by their average effect in every order | 24 Dec 2026 | Pending | The parts always add up. A fill in the day uses a price between the two closes around it |
| The phone shows plans, stories, repair ideas, the stress test and the limits, but the Modeler, Stage and changing a limit stay on the PC | 24 Dec 2026 | Pending | View only. The phone never sends or prepares an order |
| Ideas for the phone are worked out once an hour, never in the last hour, for at most 8 trades | 24 Dec 2026 | Pending | Stock trades that say close or roll come first, then the ones he flagged. Each shows when it was worked out |
| A risk graph opens on every strike with room beside it, the breakevens, and 1.5 expected moves to the first expiry | 24 Dec 2026 | Pending | Zoom out shows down to half and up to one and a half times the price. The "Worst" column keeps its ±10% |
| The volatility slider on risk graphs moves later options less, as the stress test does | 24 Dec 2026 | Pending. Rule of thumb, not measured | What each expiry gets is shown beside the slider. With the slider at zero nothing changes |
| Phone alerts are off until he turns them on; then 06:00 to 22:00 Melbourne time, for target, stop and exit date | 24 Dec 2026 | Pending. He asked for "all five", the hours are a guess | He changes them on the bell. An alert from the night goes out at the first allowed minute, only if it is still true |
| The five ideas taken from ONE, Optiverse and OptionStrat | 24 Dec 2026 | **Accepted** 24 Dec 2026 ("All five now") | Phone alerts, exit orders, Trade finder, best and worst so far, Greeks and dragging on the graph. Left out: options flow, dealer gamma, price chasing, ONE's backtester |
| The Trade finder ranks what pays if his view is right | 24 Dec 2026 | Pending. Not a test and no edge | Said on the page. Fees and a quarter of the spread are taken off |
| Best and worst count from fully live prices, never in the first 15 minutes | 24 Dec 2026 | Pending | Wide opening quotes would leave a high or low that nobody could have traded |
| From Tented: only conditions of his own with the planned change saved beside them | 24 Dec 2026 | Pending. He asked what is worth bringing over | Left out: its AI assistant and sending orders by itself. An alert of the hub never prepares or sends an order |
| His own alerts follow the phone's alert hours unless "Wake me" is on for that alert | 24 Dec 2026 | Pending | One that came true in the night goes out at the first allowed minute, at most 24 hours later |
| A condition counts as held only while the hub keeps reading it: a gap over 12 minutes starts the count again | 24 Dec 2026 | Pending | Missing prices never make an alert come true |
| One hub on the Mac Mini, one IBKR login, the trading PC opens it in the browser | 24 Dec 2026 | **Accepted** 24 Dec 2026 ("One hub on the Mac, one IBKR login") | The PC's own hub stays as it is until the Mac has been tried, and as a spare after |
| The hub uses the PC's TWS whenever that one holds the login, and stages only into the TWS it reads from | 24 Dec 2026 | Pending | It moves within about a minute. Staged orders he has not transmitted are removed by TWS when it moves |
| The private link is Tailscale, and the hub answers only his own login on it | 24 Dec 2026 | Pending. He has not said which remote access app he uses | Nothing listens on the network. No other link or public address is accepted |
| A trade that can lose without limit and brings in no credit gets no stop from the hub | 24 Dec 2026 | Pending | The plan says so and asks for his own number, as no tested one exists |
| Put rolls that pay under 1% a month are shown with that said, not hidden | 24 Dec 2026 | Pending | He asked for ideas on every long-dated short put (PR 149) |
| The launcher waits longer after each failed start, and has no switch to keep the hub down | 24 Dec 2026 | Pending | Closing TWS ends the launcher's watch as before |
| Nothing lost with the old desk page is rebuilt: its what-if lab, typed VIX, daily drill, offline copy on the phone | 24 Dec 2026 | Pending | The Modeler and Strategies cover most of it |
| Reading positions from this computer needs no token, only changing something does | 24 Dec 2026 | Pending. Raised in two reviews | The hub answers only this computer and his own Tailscale login |
| A sold call with nothing behind it: stopped in SMSF and as a leftover, a warning in MGN | 24 Dec 2026 | Pending | |
| A late or frozen quote needs his tick, never a refusal | 24 Dec 2026 | Pending. Follows "warn, but let me send it" | |
| A strategy that sells an option over earnings loses its "fits" mark in the Modeler | 24 Dec 2026 | Pending | He can still model and send it. An unknown date is said |
| Day mode is a warm sand tone, nothing on it is white, on the PC and the phone | 24 Dec 2026 | Pending. He asked for less bright, then "make it even warmer"; the exact shade is a guess | Numbers on colored table cells are dark ink there. Dark mode keeps its colors |
| From the old apps: correct HV7 and the Flyagonal, add a fall-from-peak level per account | 25 Dec 2026 | **Accepted** 25 Dec 2026 ("Fix the mix-ups, add the fall line") | The level is off until he types one, and only warns |
| The fall is measured on weekly account values in the account's own currency | 25 Dec 2026 | Pending. His November reviews suggested US$ | The hub stores no daily exchange rate. A fall inside a week shows when the week's last value does |
| A looser fall level waits for the next US session, as the other limits do | 25 Dec 2026 | Pending | A tighter one counts at once |
| The phone app follows the phone's day or night setting until he taps the sun or moon | 25 Dec 2026 | Pending | His tap is remembered on that phone |
| The "when to hedge" light is the S&P under its 200-day average, on at a close 1% under it and off at one 1% over it | 25 Dec 2026 | **Accepted** 25 Dec 2026 (he picked the 200-day light with a 1% band) | A light to look at, never an order. Tested on SPX since 1990: `docs/research/HEDGE_TRIGGERS.md` |
| VIX over VIX3M is shown as a warning only | 25 Dec 2026 | Pending | Shorting only while it was on still left a −43% fall, and the S&P often bounced hard on those days |
| "Too long" is 1.5 × net value after a 5% fall unless he types his own | 25 Dec 2026 | Pending. Judgement, not tested | He types his line on the page; the phone shows the same one |
| No hedge size while a trade, a US share or an index future has no price | 25 Dec 2026 | Pending. My default after Muse's review | A size from part of the book would look right and be wrong |
| The SMSF is offered only SPY puts or SH to hedge a long book, and SPY shares for a short one | 25 Dec 2026 | Pending | An SMSF at IBKR is a cash account: nothing sold short and no futures. A hedge for all accounts together sits in the largest account that may sell short, and its gain lands there: it can't cover a loss in the SMSF |
| The index dips (SPY, QQQ, IWM in shares) go into the hub and TradingView | 25 Dec 2026 | **Accepted** 25 Dec 2026 ("Sure, do it") | Advice only: he places the orders in TWS himself |
| Dip size: 20% of the account per ETF, 40% with the strict signal, both halved for the first 20 trades | 25 Dec 2026 | Pending. My default from the test | He switches the halving off in System → Settings |
| The strict signal restarts the dip trade's ten days | 25 Dec 2026 | Pending. Simplest rule that keeps the tested result | One position per ETF with one clock |
| Index dips are on by default among the phone alerts, inside his alert hours | 25 Dec 2026 | Pending | Only when alerts are on. Never sent after the open the order is for |
| All dips together over 100% of an account are warned about, not capped | 25 Dec 2026 | Pending. A hard cap is his to choose | Three strict signals at full size are 120%, so borrowed money in a margin account. The SMSF is held to its free cash |
| Falling market: the MES switch, a managed futures slice and bear put spreads, in the hub and on the phone | 25 Dec 2026 | **Accepted** 25 Dec 2026 (he picked "All three, with bear put spreads") | The spread is labelled break-even, only for his own bearish view |
| The managed futures slice is 10% of each account, a third each in DBMF, KMLM and CTA, topped up when 25% off target | 25 Dec 2026 | Pending. The test used 20% on top of a full book; 10% paid from the account was not tested | System → Settings → Stocks changes the 10% |
| The bear put spread is on XSP, 1% of the account at most | 25 Dec 2026 | Pending. Judgement | The 1% counts the debit and the costs. European style, so the SMSF can hold it too |
| A read of positions or P&L gives up after 2 minutes, of prices and Greeks after 5; two positions reads without an answer reconnect to TWS | 25 Dec 2026 | Pending | Prices take about 25 seconds, once 158 after a restart |
| A strike dragged onto one without a bid and ask goes back by itself; one picked in the leg list stays, with the reason | 25 Dec 2026 | Pending | |
| The hub fetches the daily closes of held stocks from Yahoo after each session without being asked | 25 Dec 2026 | Pending | One short request, no TWS data lines. Everything else on Stocks still waits for Refresh |
| Leaders is in the hub as a heuristic list, not as a strategy with a size | 25 Dec 2026 | Pending. He asked to add it "if it's worthy" | 15.5% a year since 2010 against 14.0% for the index fund, deeper falls, not proven. The page names SPMO, a fund that does the same |
| The SK template is shown beside each stock and does not pick | 25 Dec 2026 | Pending. He asked to mix them only if it does better | Mixed in, it lowered the result in both halves of the test |
| A cap on how much of the account Leaders may take | 25 Dec 2026 | Pending. Asked for in a review; not built | The page gives no size. The test held 20 equal parts |
| From Option Samurai, Optioneer and Option Omega: only Optioneer's P&L calendar | 26 Dec 2026 | **Accepted** 26 Dec 2026 ("go ahead with the one from optioneer") | Left out: market-wide premium scans, open interest report, roll helper, wheel tracker, auto-trading. He looks at Option Omega (backtests on recorded prices) himself |
| The P&L calendar opens first on the P&L history page, before Weekly | 26 Dec 2026 | Pending | Book → P&L → Calendar & history |
| Weighted vega uses √(30 ÷ days left) from 30 days up, and the cube root under 30 days | 26 Dec 2026 | Pending. He asked for Ron Bertino's weighted vega | Bertino uses the square root everywhere. On 51 recorded SPX days that gives too much under 30 days (7 days: rule 2.1, measured 1.6, cube root 1.6). Few days, so heuristic |
| The first degree Greeks stand under every risk graph until he picks something else; vega there is the weighted one | 26 Dec 2026 | Pending | Plain vega stays on the strip and as a dotted line. In a low graph only the strip shows |
| From Optiverse, second look: only what belongs on the risk graph was built | 26 Dec 2026 | Pending. List sent to him | Worth having next: a range of likely results for the whole book and which trades cause it, a hedge finder that compares puts and spreads by cost, how well trades were closed. Left out: price ladder, automatic price chasing, dealer gamma, options flow |
| SPX and RUT risk graphs let volatility move with the price, as measured; stock graphs keep it still | 27 Dec 2026 | **Accepted** 27 Dec 2026 ("Yes" to one honest answer for a market fall) | On by default, with a switch on the graph. The Greeks in numbers still hold volatility still, as TWS does |
| 0.65 points of 30-day volatility per 1% on a strike he holds; the crash row takes the whole 1.5 | 27 Dec 2026 | Pending. Measured on 51 days, the worst a fall of 4.4% | Between the SPX and RUT results and nearer to the falls. To be measured again when more days are recorded |
| F49 warns when VIX is 70% or more of its 60-session high, and never blocks | 27 Dec 2026 | **Accepted** 27 Dec 2026 | Model prices, one of nine readings tried. The size stays his choice |
| The volatility page opens on "By strike & skew"; the VIX curve and the recorder are its second tab | 27 Dec 2026 | Pending | |
| Recorded volatilities hit by BUG-137 are worked out again; the recorded bids and asks stay as they are | 27 Dec 2026 | Pending | 68 of the hub's own expiries. Can be done again from the quotes at any time |
| Likely results come from every past move since 1990, sized to today's VIX, not from the last few years as they were | 27 Dec 2026 | Pending. Tested on the S&P alone | Sized, the 1 in 20 line was passed on 5% to 9% of days, weeks and months, calm or wild. As it was: 1% to 13% |
| The hedge finder starts at a cost of a quarter of what time earns the book a day, never over 5% of net value a year | 27 Dec 2026 | Pending. Judgement, not tested | He drags it to any amount |
| The hedges that cost nothing a day (MES, SH) are shown at the size that helps as much as the best paid one | 27 Dec 2026 | Pending | Listed apart, with "they lose the other way" |
| "Closed early" is a share of the time to expiry (25, 50 or 75%), never a share of the profit | 27 Dec 2026 | Pending | By profit it would only pick out the trades that went well |
| The hedge finder offers no size that takes more than the account has spare; a sold leg counts with all it can lose | 27 Dec 2026 | Pending | Without a known spare amount sizes stop only at the whole net value, and the page says so beside the size |
| Likely results says how often the line was really passed in the test: 1 day in 16, 1 week in 17, 1 month in 14 | 27 Dec 2026 | Pending | The line itself is still drawn past the worst twentieth |
| An index dip buy not sent yet is held back when its ETF can no longer be judged; a reminder to sell stays | 27 Dec 2026 | Pending | |
| Hedges are ranked by the lesser of two gains: volatility as measured, and the whole VIX change on every strike | 27 Dec 2026 | Pending | A size is offered only if it helps in both |
| The Size line shows the larger of the page's figure and the hub's own, where orders that can fill alone add up | 27 Dec 2026 | Pending | Two spreads sent as two orders show more than the same legs sent as one |
| A price counts as live only when TWS says so | 27 Dec 2026 | Pending | One TWS says nothing about shows as not live |
| Send to Stage shows S&P exposure and margin of the whole book before and after the order | 28 Dec 2026 | **Accepted** 28 Dec 2026 ("All five") | Margin is an estimate; TWS has the real one |
| One risk budget over all strategies, which warns and never refuses | 28 Dec 2026 | **Accepted** 28 Dec 2026 ("All five") | |
| The risk budget starts at 25% of each account | 28 Dec 2026 | Pending. Judgement, not tested | Changed on Book → Limits |
| Rolling a sold put or call he already holds: only what the roll adds is checked, in the SMSF too, and Stage says what was not checked | 28 Dec 2026 | Pending | Refusing it would block the roll that takes risk off |
| The budget bar counts what is held; tickets on the way are named beside it, and Send to Stage counts them | 28 Dec 2026 | Pending | A ticket may never fill |
| Six-fund monthly trend page, PC and phone | 28 Dec 2026 | **Accepted** 28 Dec 2026 ("All five") | A diversifier, not a money-maker |
| Its slice starts at 10% of each account | 28 Dec 2026 | Pending. Judgement | System → Settings → Stocks |
| F49 on watch only: scored and logged, never a go | 28 Dec 2026 | **Accepted** 28 Dec 2026 ("All five") | No edge since 2018 once volatility is corrected. One switch in Settings brings it back; open F49 trades keep their exit plans |
| Removed: the macro "support starter" and the looser bounce note | 28 Dec 2026 | **Accepted** 28 Dec 2026 ("All five") | Both trailed the tested rule beside them |
| On Send to Stage the checks that are fine share one line | 28 Dec 2026 | Pending | Makes room for the before and after strip without scrolling |
| Iron flies and F49: out at a loss of 10% of margin. It shows on Exit plans, Today, Manage and the phone, and the Risk budget counts it with 40% more | 28 Dec 2026 | **Accepted** 28 Dec 2026 ("10% loss as a stop") | "Of margin" is how the hub's other stops are measured; he gave the number. Not tested. No target or time stop for iron flies: he gave none. Index iron flies only, which is what he was asked about: one on a stock keeps the general guide |
| Greeks under a risk graph stay as lines until he presses ONE; then every graph shows rows as OptionNet Explorer does | 28 Dec 2026 | Pending. He asked to have both | One switch for all graphs, kept on each computer or phone |
| In the ONE view: blue above zero, red below, today's date first, and no strip of Greeks as the box has the same numbers | 28 Dec 2026 | Pending | The later dates come with a click on the date |
| Small option hedges are SPY, not XSP, everywhere on the hedge pages | 29 Dec 2026 | Pending | Stage has no route for XSP, and the text and the ticket should say the same. SPY options can be exercised early and end in shares; XSP settles in cash |
| A hedge can be sent as MES, ES, SPY shares or SH, and nothing else that isn't an option | 29 Dec 2026 | Pending. He asked for staging of hedges | One ticket takes at most 50 lots or MES, 20 ES, 10,000 shares. The SMSF gets no futures and sells nothing short |
| A hedge gets no entry verdict, no trade plan and no line in the signal record | 29 Dec 2026 | Pending | Those judge new trades. A hedge comes off when its reason is gone, not at a target |
| In the Crash row, stock options take the extra volatility only where it costs money | 29 Dec 2026 | Pending | Only SPX and RUT were measured, so a gain on stocks from a bigger jump has nothing behind it. Index hedges keep theirs |
| An option gone from IBKR without a fill is believed closed or expired while the account still shows more other options than went missing | 29 Dec 2026 | Pending | Otherwise the positions read may be unfinished, and Limits room says so |
| Two trades holding the same contract: a closing order goes to the trade whose other legs it closed; true twins are a guess, and the note says "or its twin" | 29 Dec 2026 | Pending | The account's figures are right either way. A guessed trade gets no line in the daily history |
| Until ONE has a trade as it is now, its margin is the most it can lose (closed losses in, closed gains not), where it has one expiry and a floor; one that only changed size keeps ONE's margin, scaled | 29 Dec 2026 | Pending | Others show no margin and no % until ONE has them |
| Trades made today are a note in the session and amber after the close | 29 Dec 2026 | Pending. He records after the close | |
| A combined risk graph ends at the first expiry among its trades | 29 Dec 2026 | Pending | Going on would need a guess about what the expired options turned into. The page names the date |
| A combined risk graph holds open option trades only, not shares or futures beside them | 29 Dec 2026 | Pending | Said in the info text. Exposure & hedge counts them |
