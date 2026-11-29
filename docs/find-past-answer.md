# Find an earlier investigation and read its own evidence

Before repeating a Codex investigation, find the original task’s decision and inspect what its supplied command or tool actually reported. Start with a remembered phrase, title or native conversation ID.

[Try the interactive browser sample](https://blucca.github.io/codex-desk/demo/) — use a synthetic two-case checkout retry-policy probe to choose the next investigation step. Search the printed result label `case=400_then_200`, read that command’s containing task and response, then compare both captured probe cases. No install is needed; sample preparation stays in this browser.

## First task: read the decision and its own evidence

In the synthetic scenario, a checkout failure has returned. You are considering raising the budget from two simulated attempts to three, but remember only the printed result label **case=400_then_200**, not the conversation title. Before changing the cap, find that command result and what the earlier investigation checked.

1. Choose **Find a decision in past work → Index existing Codex history**, search `case=400_then_200`, then choose the matching command result’s **Read original conversation**. For your own history, search a phrase from the investigation you need; a known ID or title can use [direct original lookup](find-original-by-id-or-instruction.md).
2. Choose **Read containing task** to read the original question: compare injected **503→200** and **400→200** responses with a cap of two. **Read this task response** explains that the budget counts the initial simulated attempt plus at most one retry.
3. Choose **Read this task’s evidence → Read full original item**. Read the runnable Python command and its captured output (exit 0):

   ```text
   SYNTHETIC checkout retry-policy stub — café🙂.
   budget_total_attempts=2 (initial call plus at most one retry)
   case=503_then_200 first_error_class=transient attempts=2 observed=503,200 final_status=200
   case=400_then_200 first_error_class=permanent attempts=1 observed=400 final_status=400
   covered=injected HTTP 503/400/200 mapping only
   ```

4. **Choose today’s next check:** identify the actual error’s status/code and its transient/permanent mapping before changing the budget. **Keep the fresh-network/root-cause check.** The earlier stub retried once after 503 and stopped after 400; today’s failure needs its own error classification and investigation.

Carry this note back to the task:

> The earlier stub capped total simulated attempts at two: 503→200 retried once; 400 stopped after one simulated attempt. First identify today’s error class; keep the fresh-network/root-cause check.

Select the relevant response or output excerpt and choose **Copy excerpt with source** to keep its exact thread/turn/item identity in your IDE or notes. The sample source is `sample-checkout-thread` / `sample-checkout-turn`, with response `sample-checkout-answer` and command `sample-checkout-evidence`. [Exact command and rerun steps](../examples/browser-preview.md#rerun-the-two-case-policy-probe).

That next-step note finishes this history-read task. Continuing the conversation, saving a draft and returning later are optional. [Task help](https://github.com/blucca/codex-desk/issues/new?template=task-help.yml) asks for your investigation, the step reached, and its evidence or first blocker.

[Watch the synthetic first-task walkthrough](first-task.gif) — printed result label → matching command result → its exact task response → both probe cases → identify the error class and keep the fresh-network/root-cause check.

### If you already know the native thread

`codex resume <SESSION_ID>` → **F3** → `case=400_then_200` finds the same detailed command result within that native conversation. Read its task’s response and compare both cases for the same next-step decision. Desk’s sample begins with an unknown conversation title: explicitly index histories, select the matching command result, then read its exact containing task. [Native Find steps and bindings](choose-history-workflow.md#find-evidence-in-a-known-conversation-without-desk).
Use the same checked executable and native home as the original read; the linked steps cover bundled Desktop readers and a home passed to Desk through `--codex-home`.

The label `case=400_then_200` is generated from the injected statuses and appears only in the sample command’s stdout. Codex 0.171’s experimental global message search and message-occurrence API search user/assistant text; Desk’s explicit local index also searches supplied command/tool text in its bounded history window. [Native search scopes](native-history-search-example.md#choose-the-native-search-scope-first-codex-0171).

## If the original supplies messages but no command result

Some native originals supply user and assistant messages without command or tool
items. In **Read containing task**, choose **Read this task response** and copy
its exact text or **Copy source reference**. If that response contains the
remembered decision you need, use it to choose your next step. If your decision
depends on a command or tool result absent from **Read this task’s evidence**,
keep that check in today’s task until you obtain the result.

## If your expected investigation is missing

The first screen lists **current** native conversations. Content search starts
with Desk's retained cache; a new installation needs the explicit index step.

- **An archived conversation:** choose **Browse all conversations** (sidebar
  **Browse existing Codex sessions**), set **Native history** to **Archived
  conversations**, then use **Search titles**. Choose **Read original
  conversation** on its row. With its native ID, enter **Native conversation ID**
  and choose **Read original by ID**. Read its own task response and command/tool
  result using the first-task steps above. **Include archived sessions** in
  content search refers to saved Desk entries.
- **An older current conversation:** after the recent index finishes, choose
  **Index next older conversations** when available and submit the phrase again.
  A title or native ID can open its original directly.
- **Work from another Codex home:** relaunch with
  `--codex-home /the/home-used-for-that-work`. Use a separate `--state-dir` when
  switching to a separate set of histories; retain the original launch options
  to return to its cache and saved preparation.

If a content-index pass reports failed reads, its error shows the first unread
native conversation ID and the reported cause. Already indexed results remain
available. Correct the cause, finish an unfinished pass with **Continue indexing**, then
choose **Retry unread histories** to read the outstanding originals.
Reopening Desk retains that failure without starting another scan.

If recent history reports an error, read that error and choose **Retry** after
correcting its native setup. Check the launch command's
**`--codex`** and **`--codex-home`** options. Pass a different checked executable
or history location with those options. Start new work with **Open a project** when that
is your intended task.

## Install once, then find the answer

Use the [one-command installer](../README.md#install-the-preview) with your existing Codex CLI and sign-in. A working Desktop bundled reader is another option: follow the [macOS](find-desktop-answer.macos.md) or [Windows](find-desktop-answer.windows.md) guide and pass it with `--codex`, without installing a separate CLI. Desk opens the printed local browser URL. For another history location, append `--codex-home /your/codex-home` to the launch command.

The live catalog and original reader use `--codex-home`, otherwise `CODEX_HOME`, otherwise this launch environment's `~/.codex`. Content search uses the retained `--state-dir` database: changing the native home alone keeps previously indexed hits. When switching to a separate set of native histories, use a different `--state-dir` and retain the old database and launch options for its saved preparation. To read old cached originals, relaunch with their original home and state directory.

1. **Open content search.** On the first screen choose **Find a decision in past work**. In an open workbench, use **Search saved content** in the sidebar.
2. **Index unopened history.** Choose **Index existing Codex history**. This explicitly reads up to 200 recently updated native conversations into Desk's local cache. Watch the seen/indexed/unchanged/failed counts, then open **Index coverage and text limits** to see the retained coverage. Indexing does not create Desk conversation bindings or send a task.
3. **Search a remembered phrase.** Keep **All indexed projects** for the first search. Enter 2–200 characters actually present in your past answer or tool output—for example, `case=400_then_200`—and choose **Search** or press Enter. You can submit the query while indexing; the explicit scan's completion refreshes an unchanged submitted query once while the search dialog stays active. Pasting adjacent output lines preserves their line breaks; Shift+Enter adds a line and Enter searches. Search is literal, case-insensitive and Unicode-normalized. Plain phrases crossing simple `**bold**` formatting, a plain HTTPS link label or a single-backtick identifier such as `codex` separated by spaces in assistant answers also match. A clue such as `Example of Inline code` can also cross a single-backtick span containing two or more ASCII alphanumeric words joined by single spaces, separated from adjacent prose by spaces or message boundaries. In an assistant answer consisting of one paragraph of ASCII letters/digits separated by single spaces and single LF line breaks, a remembered phrase with spaces can cross those line breaks. The original retains its text, line breaks, formatting markers and URL. Choose an available **Project folder (optional)** to narrow subsequent searches to an exact folder. After editing the phrase or scope, choose **Search** to submit those changes.
4. **Read the original evidence.** Check the result's conversation, project folder and snippet, then choose **Read original conversation** on an indexed native result or a cached activity result with its original thread. The read-only reader opens its exact original turn/item and highlights the saved phrase. It works even after the project folder has been removed, without importing or resuming the thread. Your selected task and draft stay unchanged. **Next matches** / **Previous matches** reaches later result pages. **Back to search** or **Close** returns to the same query, page and results.
5. **Continue only when ready.** Choose **Continue this conversation** to resume the original native thread with **Current Codex settings**. The saved project folder must exist for this step. Write your next instruction and wait for **Draft saved locally**, or choose **Save as follow-up**. Use **Run task** or **Send next** when ready; relaunching with the same state directory restores the preparation. For Desk-cached work, **Open matching activity** uses its saved binding and profile.

## Reading a long conversation

The reader shows **40 original items per page**. **Previous items** and **Next items** replace the page; it initially selects the page containing the matching native turn and item. Messages and tool evidence are displayed as readable text, with command results expanded at the match.

Each item shows a window of up to **20,000 text characters**. For longer output, **Earlier text** and **Later text** reveal other windows; the character range and total stay visible. The reader reports unsupported or unreadable items. Turns that produced no items still show their native ID, status and reported error message; they are counted separately from original items. If the saved turn/item or phrase is missing from the fresh native read, it reports that accurately while keeping the rest of the conversation readable. **Retry read** retries a failed native read.

**Find in this original conversation** searches the complete readable text supplied by that native read, including other pages and text beyond the cached index prefix. Enter or paste literal text, including adjacent output lines, and choose **Find** or press Enter; Shift+Enter adds a line. **Next match** / **Previous match** (F3 / Shift+F3 while the reader is open) visits occurrences and highlights the original characters. No new native read or task is started by finding text.

**Copy full item text** copies the whole readable message/tool item, not just its visible 20,000-character window. **Copy source reference** copies the conversation, native thread/turn/item IDs and project folder for your current investigation. **Copy excerpt with source** copies one selected excerpt plus its native home/thread/turn/item identity, reported state and exact quote span as a single readable evidence block. Select text in the original item, then click the button or Tab to it and press Enter. You can paste the block into ordinary IDE work or notes without choosing or resuming a Desk destination. These copy actions leave your saved preparation unchanged.

**Previous items** and **Next items** move keyboard focus into the newly displayed page, including a final page without a saved-text match. Tab then reaches that page's item controls; F3 remains local to the original reader.

## What the index covers

- The initial pass reads up to 200 recent conversations. **Refresh recent history** starts at the current top and skips unchanged snapshots. **Index next older conversations** explicitly reads the next bounded group using retained native page progress; it never starts automatically. Cancellation and restart keep unread page rows for **Continue indexing**. **Retry unread histories** retries retained failed reads. An active older boundary is not rewound by recent refresh, and older cached evidence remains.
- Native snapshots retain the newest readable items first: up to **5,000 items** and **2,000,000 characters per conversation**, with **200,000 characters per item**. Coverage reports shortened, omitted, unsupported and unreadable items from the supplied native reads.
- Results include readable messages, command output, file changes and tool evidence, plus saved Desk drafts and follow-ups. The dialog shows **30 matching items per page**; use **Next matches** / **Previous matches** to reach the rest, or narrow the phrase/project. **Include archived sessions** includes locally archived Desk entries; opening one restores its entry.
- Indexed text stays in the local Desk SQLite database across restarts. **Cancel indexing** keeps already cached items; **Continue indexing** resumes a cancelled or interrupted pass. Closing the search dialog leaves an active scan running. Progress belongs to the launch Codex home; a different home starts its own recent pass.
- Completion preserves unsent edits, reader/result focus and navigation. If you closed the dialog or are inspecting an existing result, choose **Search** when you return to update the matches. A pending submitted search settles before its one fresh lookup; a newer submitted query takes precedence.

For work beyond the recent index window, choose **Index next older conversations** to extend content search explicitly, or use **Browse all conversations** on the first screen or **Browse existing Codex sessions** in the sidebar. Search its title and use **Load more** as needed. Choose **Read original conversation** on any catalog row to read that history without importing or resuming it, even when its folder is gone. **Back to search** keeps your title query and loaded rows. Resume it when the folder exists if you want to continue; opening the workbench caches readable evidence for content search.

[Python snapshot-search example: original thread/turn/item IDs](native-history-search-example.md)

[中文首次使用指南](first-project.zh-CN.md) · [Full workflow reference](workbench.md) · [Ask for task help](https://github.com/blucca/codex-desk/issues/new?template=task-help.yml)

### Copy an ID for a later original read

In a loaded original’s reader header, **Copy native conversation ID** copies its
complete bare ID. Paste that value into **Native conversation ID** when browsing
originals. The copied ID belongs to the original you are reading—including a
linked child—not the task selected behind it. The action becomes available after
the native source is successfully read. **Copy source reference** beside each item
still copies the existing multiline provenance with conversation, turn and item.

### Return to an original you closed

In **Browse all conversations**, **Native history** offers **Current conversations** or
**Archived conversations** before title search. Reading an archived row keeps its
native archive state. Local **Show archived** and search **Include archived
sessions** still refer to saved Desk entries.

After finding a passage in an original, close the reader. Explicitly reopen that
same native conversation to return to its remembered item/window and reading
position using a fresh native read. The same browser retains this position after
a page reload; reload itself starts no original read. An exact saved quote,
response or search-result target opens that target first.

Saved preparation search also accepts adjacent lines from a saved draft or follow-up. Enter searches; Shift+Enter adds a line.
