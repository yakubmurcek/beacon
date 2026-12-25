# One yes finishes a risky change

Task 2764. Decided by the owner on 2026-12-24: low-risk changes merge without him, high risk (sign-in, stored data,
money, the merge rules) needs his yes once, and the ranking must be one he can trust. No person reads code in any lane.

## The problem

Measured on 2026-12-24 in this repo: 55 of 63 open pull requests could not merge without him, and each merge put the
others behind `main` again, so one click never finished anything. Narrowing the rules barely helps (8 of 63 would become
12), because most held changes really do touch something risky. What removes the clicks is a yes the gate can act on.

## Who decides the risk

| Step | Who | What it may do |
|---|---|---|
| Floor | fixed path and content rules, `.agent/automerge.json` on `main` | hold a change for the owner |
| Raise | the fresh reviewer (`client/agentrun.py` `review`) | call a change the rules let through `high`; not sure = `high`; no answer = `high` |
| Lower | nobody | a reviewer's "low" on a change the rules hold changes nothing |

The money rule is new: paths and lines about prices, payments, and what the agents themselves may spend.

Replay over 60 merged and 42 open changes (2026-12-25, `files_problem` with the old and the new rules): 11 of 60 (before: 11)
and 6 of 42 (before: 8) may land alone. The two more held touch files that draw the page he signs on. The new rules let
nothing through that the old ones held.

## What a yes is

He ticks changes on Decisions and confirms once with a passkey: Face ID, Touch ID or the PC's PIN. The device signs a
SHA-256 over, for each change: the pull request, the fingerprint of its content, the head he saw, and everything he decides by:
the title, the words, the pick and its reason, the area and what the review said. This is plain WebAuthn (W3C Level 3, §7.2) with that hash as the challenge, so there is no crypto of our own.

- **Tied to the content.** The fingerprint covers every file's name, status and added and removed lines. Bringing the
  branch up to date moves line numbers and surrounding lines, which are left out. On top of that the head must be the one
  he saw plus only GitHub's own signed update merges from the base. Both must hold; anything else comes back to him.
- **Tied to him.** The user-verified flag is required. The gate checks the signature itself, against the keys in
  `.agent/owner-keys.json` on Beacon's default branch, read from GitHub. A key gets there only by his own merge click on
  a pull request whose title carries the code his screen shows. The page works that code out itself, on the device that
  made the key, and warns when the offered key is another one.
- **Short-lived.** A yes counts for 7 days, and can be taken back until the merge: the gate reads it again right before.

## Who could fake it

| Who | What stops them |
|---|---|
| An agent with the hub's token | the hub refuses it, and it has no signature to give the gate |
| An agent on his own computer (looks like him to the tailnet) | no face or finger: the flag is not set, or the key is not trusted |
| Anyone who edits the hub's files | the gate checks the signature again and compares the words with its own list |
| A push after the yes | another fingerprint or a head that is not a plain sync: back to the list |
| A typed "merge" answer | refused for a change the fixed rules or the reviewer hold, once he has a passkey; also when GitHub can't say whether he has one |
| An agent that opens its own key pull request with a look-alike title | it only counts if he merges it: the code in the title and in the file must be the one on his screen |

**What this does not stop.** Agents push with his GitHub login. One that ignores its deny rules and has that login could
call GitHub's merge itself, with or without this feature, and one with root on the gate's box could change the gate. The
fix is a separate GitHub identity for agents (repo workflow standard, "Identity"), which needs his yes and is not part of
this change. A page that lies would also get a real signature, so the files that draw and sign the list are denied paths. The hub
serves them, though: someone who can edit the hub's checkout can still change what he sees before he signs. And the first
key rests on him comparing the code before he clicks Merge.

## What the gate does with it

`client/yesgate.py`, inside the pass `client/task-agent` already makes every 10 minutes:

1. A handed-over change the rules or the reviewer hold goes on the list once its checks are green and one review is in.
   The reviewer writes what changes in plain words, and a pick (merge, don't, look first) with its reason.
2. A conflict, a red check or a real finding goes back to the task's agent first, at most twice a change and five a day.
3. His yes puts a change in front: brought up to date, checked again, merged at exactly that head. One at a time. If one
   stops, or is not through its checks in two hours, its agent gets it back and the next one goes.
4. Settings `agent.deploy` put it live, open its pages, and put the version before back when that fails. The repo's gate
   then stops and says so at once, and the task stays open. When the running version does not answer, nothing is deployed:
   the next passes try again before anything else merges, and after six the repo stops.

Without a trusted passkey nothing changes: risky changes stay merge cards, as before.

## Turning it on

1. Merge and deploy this change, once by hand.
2. He opens Decisions on his phone, taps "Set it up on this device", then merges the key's pull request.
3. Optional: `agent.deploy` in the deployment's settings on the gate's box.

## Not in this change

- A cap on waiting changes, above which agents finish before they start new work.
- Screenshots on the list. Each item links to its pull request, which carries them.
- The gate opening a revert by itself. Live goes back at once; `main` keeps the commit until its agent fixes or reverts it.

## Rollback

Revert the commit and restart the hub. The list, his answers and keys on the hub are one file, `data/owner-yes.json`,
which nothing else reads. Removing `.agent/owner-keys.json` alone switches the feature off and brings the merge cards back.
