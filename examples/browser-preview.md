# Codex Desk browser sample

[Try the hosted sample](https://blucca.github.io/codex-desk/demo/) · [Install Desk for your own history](../README.md#install-the-preview)

## Find one earlier investigation

The sample uses four synthetic histories. In its checkout scenario, a failure has returned and you are considering a third simulated attempt. You remember the printed result label **case=400_then_200**, not the conversation title. Before changing the cap, find that command result and what its earlier retry-policy probe actually checked.

1. Choose **Find a decision in past work → Index existing Codex history**, then search `case=400_then_200`. Choose the matching command result’s **Read original conversation**.
2. **Read containing task → Read this task response** shows the question about injected 503→200 and 400→200 responses. The answer defines two total simulated attempts: the initial simulated attempt plus at most one retry.
3. **Read this task’s evidence → Read full original item** shows the runnable Python command and captured output. The stub maps 503 to transient and makes two simulated attempts for 503→200; it maps 400 to permanent and stops after one simulated attempt for 400→200.
4. Finish with the next-step note: **identify today’s actual error status/code and its class mapping before changing the budget; keep the fresh-network/root-cause check.** [First-task guide](../docs/find-past-answer.md).

The exact source is `sample-checkout-thread` / `sample-checkout-turn`: question `sample-checkout-question`, response `sample-checkout-answer`, command `sample-checkout-evidence`.

For a known native thread, `codex resume <SESSION_ID>` → **F3** → `case=400_then_200` finds the same detailed command result. Read its task response and compare both cases for the same decision. This browser journey starts with only a printed result label and selects the unknown source across explicitly indexed histories. [Native Find steps](../docs/choose-history-workflow.md#find-evidence-in-a-known-conversation-without-desk).

Use the same checked executable and native home as the original read. The result label is mechanically generated from injected statuses and occurs only in stdout, not the supplied titles/messages/command source. [Codex 0.171 native message-search scopes](../docs/native-history-search-example.md#choose-the-native-search-scope-first-codex-0171) and known-thread transcript Find are separate entrances.

Optional: continue the sample conversation, keep an unsent Plan or paused follow-up, and reload to return. Preparation stays in this browser. The **Reset sample** control clears the sample’s own saved work. [Workflow reference](../docs/workbench.md) · [Quote and return to original evidence](../docs/evidence-preparation.md).

## Build locally

From the source checkout with Python 3.11+:

```sh
python3 examples/build_browser_preview.py --out temp/browser-preview/demo
python3 -m http.server 8000 --directory temp/browser-preview/demo
```

Open `http://127.0.0.1:8000/`. The builder copies the maintained runtime assets and adds labeled sample history, route-relative assets and installation actions.

For an embedded host, build with `--embedded --out temp/browser-preview/embedded`. The embedding page and its iframe use the same labeled sample and browser-local preparation. The production installer remains the route to your actual local Codex history.

## Rerun the two-case policy probe

The builder retains this exact command and its captured stdout as the checkout task’s evidence. Run it with Python 3; it injects the listed statuses into a local policy stub:

```sh
python3 - <<'PY'
BUDGET = 2
POLICY = {503: "transient", 400: "permanent", 200: "ok"}

def observe(responses):
    seen = []
    for status in responses[:BUDGET]:
        seen.append(status)
        if POLICY[status] != "transient":
            break
    return seen

print("SYNTHETIC checkout retry-policy stub — café🙂.")
print(f"budget_total_attempts={BUDGET} (initial call plus at most one retry)")
for responses in ([503, 200], [400, 200]):
    seen = observe(responses)
    case = "_then_".join(map(str, responses))
    observed = ",".join(map(str, seen))
    print(f"case={case} first_error_class={POLICY[responses[0]]} attempts={len(seen)} observed={observed} final_status={seen[-1]}")
print("covered=injected HTTP 503/400/200 mapping only")
PY
```

Captured stdout, exit 0:

```text
SYNTHETIC checkout retry-policy stub — café🙂.
budget_total_attempts=2 (initial call plus at most one retry)
case=503_then_200 first_error_class=transient attempts=2 observed=503,200 final_status=200
case=400_then_200 first_error_class=permanent attempts=1 observed=400 final_status=400
covered=injected HTTP 503/400/200 mapping only
```

Use these observations to distinguish the stub’s retry budget from its error-class mapping. Today’s next step is to check the actual error status/code and mapping, then perform the fresh-network/root-cause check.
