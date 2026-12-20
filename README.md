# START HERE

Open **Spot Observer** in your application menu. It opens the [Live test](reports/live-test.png) screen. A running test resumes on screen. Otherwise select **Start one-hour test**. The timed worker continues even when you close this window. Keep your computer awake and online.

No sign-in, credentials, deposit or code are required. The **Binance login ↗** button opens the [official website](https://accounts.binance.com/en/login) in your browser. That login is separate and never connects the observer to your account. Only enter your password on Binance itself. [Binance Login for third-party applications](https://developers.binance.com/en/docs/products/login/introduction) requires partner approval.

## How one pair is chosen

**Market scanner** runs every minute, even outside a timed paper test. I used BTC, ETH, SOL, BNB, XRP and DOGE against USDT. The list and the 0.10% maximum spread are in [rules.toml](rules.toml). The original exam covers Bitcoin. The Research tab tests each pair independently. These studies do not test the live scanner’s ranking method or the shared portfolio.

1. Scout checks the same closed minute and prior rolling hour for each symbol. A stale, missing, inactive, nervous or free-fall pair cannot qualify. Missing shared quote or clock evidence blocks selection.
2. Strategist checks the existing breakout and rebound rules. Only confirmed signals can be ranked. The scanner uses Binance’s current Spot quantity increments, minimum order values, available bid and ask sizes and the shared risk budget. Prices below the signal trigger or spreads above 0.10% fail.
3. The score measures the percentage move beyond the breakout high or rebound trigger minus the estimated round-trip cost expressed as a percentage. The table displays basis points (100 bp = 1%). Higher is better. Narrower spread wins a tie, then the symbol in alphabetical order. A score is a relative ranking of completed moves. It does not predict a gain or estimate the chance of winning.
4. **Only during an active paper session**, the highest-ranked eligible pair gets a fresh depth check before any hypothetical entry. If it fails, this minute is skipped. One 20 USDT budget covers the entire watchlist, with a planned 1% maximum loss per entry. While a hypothetical position is open, its original pair supplies all valuations and exits. No automatic switching or doubling up.
5. When no pair qualifies, the scanner waits. The reference chart is labeled separately. The local journal stores every pair's source, timing, classification, signal and reason. The next one-hour test uses the watchlist automatically. Prior single-pair reports stay unchanged.

[Binance Spot filters](https://developers.binance.com/en/docs/products/spot/filters) and [public market data](https://developers.binance.com/en/docs/products/spot/faqs/market_data_only) supply the inputs. The filters are used for research approximations only. Real fills and broker acceptance remain unknown.

## How the live test works

The new hour uses [Binance public Spot market data](https://developers.binance.com/en/docs/products/spot/faqs/market_data_only). Only fresh signals from closed watchlist minutes after the start can qualify for a hypothetical scenario. The current observer already uses the rolling 60-minute market context. No backtest trades or archive data are fed to the timed run. The chart shows new bids from the current reference or tracked pair and resets when the symbol changes.

The study starts at 20 virtual USDT. It calculates hypothetical entries at a newly observed ask and exits at a sampled bid with a 2% stop and a 4% target, using the wider existing research stop and the configured reward multiple. It includes the spread, an estimated 0.10% fee and 0.05% slippage each way. No borrowing or funding. The top of the book is sampled roughly every five seconds. Moves between samples can be missed. Insufficient size, an old signal or a bad feed can prevent estimates. The test uses a [public Binance WebSocket](https://github.com/binance/binance-spot-api-docs/blob/master/web-socket-streams.md#partial-book-depth-streams) to receive five levels of bids and asks for each pair. It samples only the selected or held pair. A stream quote must arrive after the scan, have a newer update ID and be at most three seconds old. Depth snapshots use local UTC receipt time. A background Binance time check must be at most five seconds old and within the configured clock tolerance.

If the stream is starting, disconnected, late or invalid, the test checks Binance’s public REST depth and clock endpoints. Each backup request has a two-second limit within the same five-second check. Temporary failures can retry twice if time remains. Each attempt checks for a fresh stream quote first. WebSocket reconnects run independently with increasing delays up to 30 seconds. Both feeds depend on Binance and a valid clock. A complete outage can still stop the study.

**Live test** shows the last quote source and the number of samples from each feed. The session journal records UTC connection changes, rejected checks, retry causes and remaining time. Detailed snapshots stay in the local study database. The desktop Python environment includes `websockets` (tested with 10.4). Without it the journal reports that the stream is unavailable and the test uses REST.

If neither source supplies a verified quote during an open scenario, the study stops and the result stays unknown. A position still open at the end is marked to the latest usable bid with estimated exit costs. No close is sent.

**End test early** stops only that study. **Safety → Record emergency stop** also prevents further studies until the owner authorizes recovery. Shield and Pilot remain locked at all times. This calculation cannot send orders to a Binance account or Testnet. The cash qualification rule is unchanged. This is a measurement of hypothetical outcomes, never an approval to trade.

When a test finishes, the latest summary appears in the Live test tab and in `reports/forward.md`. Each run also keeps its own dated-by-start-time Markdown report and time-stamped observations in the private local database. Zero signals is a valid outcome. No one-hour result can establish reliable profits.

**Keep observation only.** The original one-minute BTC strategy lost money in all six annual tests after estimated costs. The benchmark also makes qualification impossible. One USDT held in cash stays one USDT when measured in USDT. Its largest percentage decline is zero. A strategy can tie that result at best. Even an explicit order request cannot bypass this build.

## What is running

The local computer reads one-minute Binance Spot candles for the USDT watchlist. BTC/USDT remains the historical reference. There are no account trades or funds managed here. This is an observer with a hypothetical research ledger. The observer has no order route or real-account access. The phrase “go live” could only start a future safety review.

The parent Codex conversation coordinates six [specialists](reports/agents.md). The minute-by-minute work uses fixed calculations. Codex reviews a compact local audit at 02:00 India time using the requested Astra model and High effort. It cannot edit the strategy through the report writer. Each review uses six separate read-only Codex calls, two at a time. This consumes Codex capacity. The [completion log](reports/review-run.json) flags failed roles. The [review](reports/improvements.md) includes the local evidence if Codex is unavailable. No improvements are applied.

The user service starts automatically and restarts after process failure. The host needs power and internet. Sleep, shutdown and disconnected networking interrupt observations. The persistent review timer can catch up after downtime. There is no remote server. The daily note is prepared once per local day on the first cycle at or after 08:00, including a late startup. An uncertain Telegram delivery is recorded and never retried automatically.

## Inside the dashboard

- **Overview** shows the latest closed Binance minute, current regime, signal and reason for blocking. Missing chart minutes stay blank. The dashboard refreshes every 15 seconds.
- **AI team** shows the six roles and the most recent review. The **Coordinator** tab answers common questions locally using the journal and rules. It does not forward your chat to an AI service. For new work, use this project’s Codex conversation.
- **Research** compares all six pairs for the same UTC period and entry interval. Select a pair by name or in **Pair history** to see annual results for 1, 15 and 60 minutes. The [comparison report](reports/intervals.md) links to each pair’s source records. The night job checks for completed monthly archives and recalculates the studies when a new month closes or the research changes. Trading rules stay locked.
- **Journal** separates observed decisions from simulated trades and holds the daily note. Without Telegram the service requests a local desktop notification. If desktop notifications are unavailable, the note stays in Journal.
- **Safety** shows public access, thresholds and the additional emergency stop. Recording the stop leaves a persistent block in this project. This build cannot unlock trading, change an order or close a position.

## Optional private connections

- For daily messages, use [Telegram’s BotFather](https://t.me/BotFather) to create a private bot and start a private chat with it. Open Spot Observer and select **Safety → Set up private Telegram delivery**. Use the masked prompts for that bot token and your own numeric private chat ID. Saving authorizes the scheduled summary to that chat. Telegram cannot approve trades. No message is sent during setup.
- Optional Telegram credentials stay in the desktop keyring. Only setup markers live in the private configuration folder. A locked or unavailable keyring can prevent scheduled access. Never paste tokens or credentials into this project, Codex or a message. Revoke compromised credentials at the provider.

## How to read the historical comparison

Each annual simulation starts from 20 virtual USDT and chooses its stop using the same pair and interval in the previous full year. The first test year is 2020 for BTC, ETH, BNB and XRP, 2021 for DOGE and 2022 for SOL. Earlier partial years are excluded. The latest period ends at the last completed UTC month. Each result is independent. Do not add returns across pairs or years.

The [Binance Spot filter snapshot](data/research-filters.json) from 20 December 2026 at 14:41:27 UTC supplies estimated quantity increments for the additional pairs. Historical filters are unknown. The original BTC calculation keeps its configured step. The model retains a minimum of 5 USDT. Inactive, short and overlong candles create gaps. A gap clears the signal history, and an open position crossing one makes the estimate uncertain. Missing studies are shown as unavailable.

Run `python3 research.py` to refresh [the comparison](reports/intervals.md) from verified public archives. It downloads missing monthly data when a study needs rebuilding. The original Bitcoin exam and trade ledger remain separate.

## What the strategy tested

An hour of rising prices can lead to a breakout signal above the previous hour’s high. A sideways range can lead to a rebound signal near the low. Nervous and free-fall conditions suppress new entries. The two hypotheses use a take-profit distance twice the stop distance and a maximum simulated hold of three days. They approximate price action and short swings. The owner supplied no precise entry formula.

[Every test year and worst hour](reports/exam.md) · [Stress tests](reports/stress.md) · [Evidence and UTC timestamps](reports/evidence.json) · [Six role files](reports/agents.md) · [One rules file](rules.toml)

At the initial 20 USDT balance, the planned trade risk is 0.20 USDT, the daily stop is 0.60 USDT, and the peak loss limit initially equals 3 USDT. Actual losses can exceed these levels. The daily ambition of 7–14% never influences sizing. USDT cash ignores changes in the value of USDT against other currencies.

## Checks before any future trading design

- **Does each role have one job?** Yes. The parent collects the six outputs. A role cannot release an order.
- **Did the defensive switch always react in time?** No. There were early signals in three worst-hour windows. Do not rely on the regime filter as a stop.
- **Can this version trade without consent?** No. It has no order route. A future version would need action-specific permission, broker reconciliation and a separate security review.
- **Was performance consistent?** All six combined tests failed. The breakout-only variation had one positive year and failed the drawdown test.
- **Are messages understandable?** The daily note explains the result in plain language. Only the owner can confirm clarity.

Ask the coordinator in this project to pause the observer, review a report or prepare a proposed change. Opening rules does not change deployed behavior. After explicit approval, changed rules require a new exam, tests and service reload. The historical results describe the original assumptions only.

## WHY THIS COULD FAIL

| Risk | Response |
|---|---|
| Costs overwhelm small trades | Keep the lock. Validate exact fees, quantity increments, minimums and liquidity before any future test. |
| Missing candles or sudden drops hide losses | Reject stale inputs. Check gaps, adverse fills and delay on separate data. |
| A single profitable year looks persuasive | Keep independent out-of-sample tests and a fresh untouched period for any new idea. |
| Cash has no drawdown in its own unit | Keep this mandate blocked unless the owner separately approves a different evaluation rule. |
| This computer goes offline | Review timestamps and use a dedicated always-on host with outage alerts before relying on continuity. |
| Messages or account access fail | Read the local record, verify the private keyring and reconcile manually. Never infer a fill. |
