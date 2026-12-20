# Safety checks

Run on 20 December 2026 before enabling local monitoring. All seven cases passed at the local software boundary. No orders were sent. The broker incident cases inject status flags. They cannot prove an exchange will honor a stop, prevent a duplicate, or deliver a fill.

| Test | What happened | Protection verified |
|---|---|---|
| Flash crash | Real Binance candles ending 12 March 2020 at 10:48 UTC classified as free fall. The strategy waited. | Defensive states suppress new signals and Shield independently blocks entry. |
| Duplicate order | Two incident notices for the same test reference across a database reopen produced one latched incident. | The reference is unique on disk. Both notices stay in the audit log. No resubmission path exists. |
| Missed stop | An injected missed-stop notice caused an unresolved stop warning and a block. | Freeze for reconciliation. Never assume the position closed or send a corrective order. |
| Stale feed | Replayed the real candles with the clock advanced by 91 seconds. Validation rejected the feed. | Reject ages above 90 seconds, incomplete history and future timestamps. |
| API timeout | A simulated market-data timeout produced an unknown regime and one blocked cycle. An uncertain order status also locked Pilot. | Log the warning. Retry only public observation on the next cycle. Never retry an order. |
| Timezone error | Deliberately adding 5½ hours to UTC caused clock rejection. The correct India conversion preserved the instant. | Use UTC for comparisons and Asia/Kolkata for schedules and day limits. Stop on clock differences over five seconds. |
| Partial fill | A simulated partial-status flag kept account profit unknown even with a test approval flag. | Persist the incident, block further action and require reconciliation. No invented credit or automatic remainder. |

Additional checks cover exact daily and peak loss boundaries, size and stop rejection, permission and benchmark lock, duplicate daily delivery, defensive regime suppression, trade-to-report reconciliation and six valid TOML role definitions.

The source for the flash-crash and clock cases is the [March 2020 Binance Spot one-minute archive](https://data.binance.vision/data/spot/monthly/klines/BTCUSDT/1m/BTCUSDT-1m-2020-03.zip). The [manifest](evidence.json) provides its retrieval time and checksum. No synthetic prices or fills were used. The strategy replay is a separate estimate.
