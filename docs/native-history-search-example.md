# Search a saved native answer by phrase

[`find_native_answer.py`](../examples/find_native_answer.py) searches assistant text and command output from one saved Codex conversation using only the Python standard library. Each match retains its original thread, turn and item IDs, plus the first 200 characters of original text.

## Choose the native search scope first (Codex 0.171)

`thread/list.searchTerm` filters extracted titles. Codex also has experimental native message-body search; the title filter and this snapshot exercise are separate interfaces.

| Evidence you need | Route |
| --- | --- |
| A remembered conversation title | `thread/list` with `searchTerm`. |
| A user/assistant phrase across eligible saved histories | Experimental `thread/search`: each result has `thread` and one verified message `snippet`. |
| Exact message occurrences in one paginated thread | Experimental `thread/searchOccurrences`: user text and partial/final assistant answers. |
| Tool output in a known conversation | `codex resume <thread-id>` → **F3 Find** searches the detailed transcript, including collapsed tool text, and requests earlier history as needed. |
| Assistant text or captured command output in one supplied snapshot | The Python exercise below searches `agentMessage.text` and `commandExecution.aggregatedOutput` for items present in that file. |

For an existing app-server client, enable experimental methods on the connection:

```json
{"id":0,"method":"initialize","params":{"clientInfo":{"name":"history_scope_example","title":"History scope example","version":"1.0"},"capabilities":{"experimentalApi":true}}}
```

After the initialization response, send the notification, then a search request as separate messages:

```json
{"method":"initialized"}
{"id":3,"method":"thread/search","params":{"searchTerm":"retry budget","limit":25,"currentAccountOnly":false}}
```

Take a returned `data[].thread.id`. For a paginated thread, request exact occurrences:

```json
{"id":4,"method":"thread/searchOccurrences","params":{"threadId":"<paginated-thread-id>","searchTerm":"retry budget","limit":50}}
```

Global search defaults to interactive, non-archived histories; `sourceKinds`, `archived`, `currentAccountOnly` and `includeAttachedThreads` control eligibility. Its default/maximum `limit` is **25/100 results per page**; occurrences use **50/250 per page**. These are page sizes, not total-history coverage limits. Continue with `nextCursor` as the next request’s `cursor`, keeping the query, selected eligibility and sort fields unchanged. For occurrences retain the same `threadId` and `searchTerm`.

Each occurrence supplies `turnId`, `itemId`, `snippetMatchRange` (start-inclusive/end-exclusive UTF-16 offsets within `snippet`) and `turnCursor`, an inclusive cursor for `thread/turns/list`. Use those identities to inspect the original item; `nextCursor` instead continues the occurrence search.

Tool-only command/MCP/dynamic-result items are outside these two API search scopes. Known-thread transcript Find and searching supplied command output remain useful for that evidence. F3 uses **Ctrl+P** for older matches, **Ctrl+N** for newer, **Enter** to accept and **Esc** to cancel or return to latest. **Ctrl+T** opens the transcript pager, where F3 or `/` also starts Find; custom bindings follow `/keymap`.

Immutable 0.171 sources: [initialization][native-initialize] · [wire methods][native-wire] · [search fields and occurrence identities][native-fields] · [global page size][native-global-limit] · [occurrence page size][native-occurrence-limit] · [searchable message types][native-message-types] · [global snippet verification][native-global-messages] · [transcript Find][native-find] · [default keys][native-keys] · [pager keys][native-pager-keys] · [Find navigation][native-find-navigation].

[native-wire]: https://github.com/openai/codex/blob/ccf9be8cc458bd6b8336fe84d68d8893f2691a5e/codex-rs/app-server-protocol/src/protocol/common.rs#L881-L916
[native-fields]: https://github.com/openai/codex/blob/ccf9be8cc458bd6b8336fe84d68d8893f2691a5e/codex-rs/app-server-protocol/src/protocol/v2/thread.rs#L1550-L1757
[native-global-limit]: https://github.com/openai/codex/blob/ccf9be8cc458bd6b8336fe84d68d8893f2691a5e/codex-rs/app-server/src/request_processors/thread_processor.rs#L67-L68
[native-occurrence-limit]: https://github.com/openai/codex/blob/ccf9be8cc458bd6b8336fe84d68d8893f2691a5e/codex-rs/app-server/src/request_processors/thread_processor.rs#L6336-L6337
[native-message-types]: https://github.com/openai/codex/blob/ccf9be8cc458bd6b8336fe84d68d8893f2691a5e/codex-rs/thread-store/src/local/thread_history/search.rs#L311-L368
[native-global-messages]: https://github.com/openai/codex/blob/ccf9be8cc458bd6b8336fe84d68d8893f2691a5e/codex-rs/rollout/src/search.rs#L321-L367
[native-find]: https://github.com/openai/codex/blob/ccf9be8cc458bd6b8336fe84d68d8893f2691a5e/codex-rs/tui/src/transcript_view/search.rs#L1-L6
[native-keys]: https://github.com/openai/codex/blob/ccf9be8cc458bd6b8336fe84d68d8893f2691a5e/codex-rs/tui/src/keymap.rs#L1908-L1910

[native-initialize]: https://github.com/openai/codex/blob/ccf9be8cc458bd6b8336fe84d68d8893f2691a5e/codex-rs/app-server-protocol/src/protocol/common.rs#L2918-L2970

[native-pager-keys]: https://github.com/openai/codex/blob/ccf9be8cc458bd6b8336fe84d68d8893f2691a5e/codex-rs/tui/src/keymap.rs#L2153-L2164
[native-find-navigation]: https://github.com/openai/codex/blob/ccf9be8cc458bd6b8336fe84d68d8893f2691a5e/codex-rs/tui/src/transcript_view/search_footer.rs#L45-L106

## Run the synthetic example

From the repository root:

```sh
python3 examples/find_native_answer.py examples/native-answer-snapshot.json "retry budget"
```

The [synthetic snapshot](../examples/native-answer-snapshot.json) supplies the question, response and exact runnable Python probe from the [two-case browser sample](find-past-answer.md#first-task-read-the-decision-and-its-own-evidence). The stub compares injected 503→200 and 400→200 responses with a cap of two simulated attempts. A separate no-output command keeps the null-output example. Expected output:

```json
{"threadId": "synthetic-checkout-thread", "turnId": "synthetic-turn", "itemId": "synthetic-answer", "preview": "The retry budget is two total simulated attempts: the initial simulated attempt plus at most one retry. This synthetic stub maps HTTP 503 to transient; 503→200 took two simulated attempts. It maps HTT"}
```

`retry budget` occurs in the response, so this query returns `synthetic-answer`. To find the command output directly, search `case=503_then_200`; that returns `synthetic-command` in the same `synthetic-checkout-thread` / `synthetic-turn`.

Search uses NFKC normalization followed by casefold and literal substring matching. Fullwidth `ＲＥＴＲＹ ＢＵＤＧＥＴ` returns the same answer ID. The phrase `.*` returns zero matches: punctuation is literal. Null text/output is treated as empty. Preview text and IDs stay in their original form.

### Read the matching task's own evidence

The search preview is the first 200 original characters, not the full answer or result. In the snapshot's `synthetic-turn`, read `synthetic-question`, the full `synthetic-answer`, and `synthetic-command`'s `command` and `aggregatedOutput`. The stored command is the same runnable [injected-status probe](../examples/browser-preview.md#rerun-the-two-case-policy-probe). Its captured output is:

```text
SYNTHETIC checkout retry-policy stub — café🙂.
budget_total_attempts=2 (initial call plus at most one retry)
case=503_then_200 first_error_class=transient attempts=2 observed=503,200 final_status=200
case=400_then_200 first_error_class=permanent attempts=1 observed=400 final_status=400
covered=injected HTTP 503/400/200 mapping only
```

Carry this next-check note back to the task:

> The earlier stub capped total simulated attempts at two: 503→200 retried once; 400 stopped after one simulated attempt. First identify today's actual error status/code and its class mapping; keep the fresh-network/root-cause check.

For your own known native thread, `codex resume <SESSION_ID>` → **F3** reaches the response and detailed command output without a Desk install. Read that original's answer and supplied result before choosing today's check. [Native Find steps](choose-history-workflow.md#find-evidence-in-a-known-conversation-without-desk). Reuse the same checked executable and native home as the original read; that guide includes bundled paths and Desk home overrides.

## Use a native snapshot

Save the **`result` object** from a `thread/read` JSON-RPC response as `snapshot.json`. Use an app-server client launched with the same checked Codex executable and native home as that original; [same-binding steps](choose-history-workflow.md#keep-the-same-executable-and-native-home) cover Desktop paths and an explicit `CODEX_HOME`. Request the saved turns/items with `includeTurns: true` from the initialized client:

```json
{"id":2,"method":"thread/read","params":{"threadId":"<saved-thread-id>","includeTurns":true}}
```

The input has a top-level `thread` with its original `id` and `turns` array. Each turn has an `id` and `items` array; each item has its original `id` and `type`. The example searches `agentMessage.text` and `commandExecution.aggregatedOutput` strings, keeping one JSON output line per matching item.

```sh
python3 examples/find_native_answer.py snapshot.json "phrase from your saved answer"
```

`thread/list`'s `searchTerm` filters the extracted conversation title. This example searches the supplied body instead. Use the returned thread/turn/item IDs to locate the original answer in that snapshot or a fresh native history read.

[Native read contract, Codex 0.171](https://github.com/openai/codex/blob/rust-v0.171.0/codex-rs/app-server-protocol/schema/json/v2/ThreadReadParams.json) · [Browser history search and original reader](find-past-answer.md)
