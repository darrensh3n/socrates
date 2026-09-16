# Roadmap: LangGraph migration, Slack MCP, free-tier EC2 deploy

Living scope doc. Update as decisions get made or work lands.

## 0. Product vision — what problem this actually solves

**Grounding**: account takeover (ATO) fraud is a real, high-priority SOC
category — covered in my cybersecurity coursework and reinforced by exposure
to it at Experian. Not a random pick: it also happens to be the scenario
BOTS v3 (the dataset this app queries) is built around, so the data actually
supports the story instead of the story being bolted onto whatever data was
available.

**Two layers, not one narrow tool:**

- **Broad layer — investigative Q&A.** All existing intents stay live
  (`brute_force`, `rdp_enabled`, `service_account`, `high_risk_users`,
  `recent_admin_actions`, etc.). An analyst can ask about any of them by
  voice. This is the "chat with your SIEM" capability — useful, but not
  differentiated; plenty of SOC copilots do natural-language query today.
- **Deep layer — the ATO flagship path.** One fully choreographed workflow
  gets the safety/action treatment: `new_country_logins` → `mfa_push`
  (push-bombing) → `wire_transfers` → `correlated_events` → confirm →
  `freeze_transaction`/`lock_account` → Slack notify + Jira ticket. This is
  the part worth demoing end-to-end and worth explaining in an interview —
  not the query breadth, but the fact that a genuinely destructive action
  (freezing money, locking an account) requires an explicit human
  confirmation step before it executes, with a full audit trail after.

**What makes it differentiated, not generic:** reactive Q&A alone is a
crowded pitch. The stronger version — and the direction to build toward —
is **proactive**, not just reactive: the app already streams alerts live
over Kafka (`alerts.py` / `useLiveLogs`), so instead of waiting for an
analyst to ask a question, the ATO flagship path should trigger itself the
moment the correlated pattern (new-country login + push bombing + wire
transfer) shows up in the stream, and present the analyst with a drafted
case — "here's what I found, here's what I'd do, confirm?" — before they've
asked anything. Turns the demo from "ask it questions" into "it already did
the investigation and is waiting on your yes/no."

**Second proactive candidate, lower priority:** brute-force → auto-`block_ip`.
Same Kafka-trigger pattern as ATO, but lower blast-radius if wrong (blocking
an IP is far more reversible than freezing a wire transfer), so it's a good
second proactive path to build once the ATO one is solid — reuses intents
that already exist (`brute_force`, `block_ip`) rather than new ones.

**Explicitly not the pitch:** this doesn't claim to replace a real SOC
product or solve fraud at Experian-scale. The honest claim is narrower —
"a nontrivial agentic system with deliberate human-in-the-loop safety
guardrails around an irreversible action, grounded in a real threat category
I've studied and seen in industry" — not "solves a critical unmet problem."

## 1. LangGraph graph shape

Replaces the hand-rolled `classify_node` → branch → `awaiting_block`/`aborted_block`
confirmation tracking currently split across `backend/agent.py` and `backend/main.py`.
Same behavior, but state machine + pause/resume become LangGraph's job instead of
manually threaded globals.

### State

```python
class AgentState(TypedDict):
    transcript: str
    intent: str
    kind: str            # "query" | "action" | "unknown"
    params: dict
    result: str           # text injected back into the Realtime voice model
    thread_id: str         # session id, keys the checkpointer
```

### Nodes & edges

```
                     ┌──────────────┐
        transcript → │  classify    │  (existing classify_node, Groq JSON-mode)
                     └──────┬───────┘
                            │ conditional edge on intent kind
              ┌─────────────┼───────────────┐
              ▼             ▼               ▼
        ┌──────────┐  ┌───────────┐   ┌───────────┐
        │  query   │  │  confirm  │   │  unknown  │
        │  (ES/QL) │  │ (SOAR)    │   │  → END    │
        └────┬─────┘  └─────┬─────┘
             │              │ interrupt() — pause graph, wait for
             │              │ analyst yes/no over the voice channel
             ▼              ▼
            END       ┌───────────┐
                       │  execute  │  (existing soar.execute_action:
                       │  (SOAR)   │   ES write + Kafka publish + Jira ticket)
                       └─────┬─────┘
                             ▼
                            END
```

- **classify**: unchanged logic from `agent.py::classify_node`. Only change —
  return shape matches `AgentState` instead of the current ad hoc dict.
- **query**: unchanged `query_node` (ES|QL builder → `_summarize`).
- **confirm**: replaces `awaiting_block`/`parse_yes_no`. Calls LangGraph's
  `interrupt(confirmation_text(...))`, which suspends the graph and persists
  state via the checkpointer. Resumes when the next transcript turn comes in
  as a `Command(resume=...)` — no more manually tracked "are we mid-confirmation"
  session state in `main.py`.
- **execute**: unchanged `soar.execute_action`, runs only after `interrupt()`
  resumes with a "yes".
- Missing required params (`missing_required` in `agent.py`) short-circuits
  before `confirm` — ask the analyst for the missing field instead of
  interrupting for a yes/no that can't be fulfilled yet.

### Checkpointer

One thread per voice session (`thread_id` = existing session id from
`main.py`'s WebSocket handler). In-memory checkpointer to start; swap for
`AsyncSqliteSaver` or a Postgres/Redis-backed one before this touches
multiple backend workers, since in-memory state won't survive a restart or
be shared across processes.

### What stays outside the graph

- The Realtime voice bridge (audio in/out, transcription) in `main.py` —
  LangGraph only owns `route_intent`'s replacement, not the WebSocket/audio
  plumbing.
- `queries.py` builders, `es_client.py` — reused as-is inside `query`/`execute`
  nodes.

## 2. Slack MCP — `notify_user` action

- `notify_user` is already a defined SOAR action (`agent.py` `ACTIONS` dict:
  params `user`, `channel`, `message`) but has no execution path — currently
  falls into the generic `soar.execute_action` ES-write-only stub.
- Add a `notify` node (or branch inside `execute`) that calls Slack's MCP
  server instead of/alongside the ES write, so `notify_user` actually posts
  to Slack rather than just being logged.
- **Self-hosted, not hosted** — run the official open-source
  `@modelcontextprotocol/server-slack` as its own container in
  `docker-compose.yml`, right on the same EC2 box as everything else. Free
  (Slack bot/app tier costs nothing), no third party sees the bot token or
  message traffic. Only tradeoff: you own uptime/updates for that container,
  same as every other service already in the compose file.
- Wire via `langchain-mcp-adapters`: load the Slack MCP server's tools as
  LangChain `Tool` objects, bind into the `execute`/`notify` node.
- Needs a Slack bot token + target channel/user mapping — figure out
  channel-per-alert-severity vs. DM-to-analyst before implementing.
- Keep the existing ES audit write (`soar_actions` index) regardless —
  Slack post is additive, not a replacement for the audit trail.

### Open questions (resolve before implementing)
- Confirmation flow: does `notify_user` need the same `interrupt()` confirm
  step as destructive actions (`freeze_transaction`, `lock_account`), or is a
  notification low-risk enough to fire immediately post-classification?

## 3. Free-tier EC2 deploy

Goal: run the existing `docker-compose.yml` stack (FastAPI backend, ES,
Kafka, nginx, frontend), plus the new self-hosted Slack MCP container, on a
single free-tier EC2 instance. No OpenStack/IaaS layer — just EC2 + Docker.

First full EC2 setup — walking through it step by step, console-first (skip
Terraform/CLI automation until the manual version is familiar).

### Step 1 — AWS account + billing guardrail
- Sign up / use existing AWS account. Free tier = 750 hrs/month of
  `t2.micro` or `t3.micro` (region-dependent which one is free — check the
  free tier page for your account), for the first 12 months.
- Before anything else: set a **Billing budget alert** (Billing Console →
  Budgets → create a $1 threshold alert). Free tier is easy to accidentally
  exceed (extra EBS volume, EIP left unattached, wrong instance size) —
  this is the tripwire that tells you before a surprise bill.

### Step 2 — Key pair
- EC2 Console → Key Pairs → create new (`.pem` file, RSA, `.pem` format for
  `ssh`). Download it once — AWS doesn't let you re-download the private
  half later. `chmod 400` it locally.

### Step 3 — Security group
- Create one SG for this box. Inbound rules:
  - `22/tcp` (SSH) — source: **your IP only**, not `0.0.0.0/0`. AWS's
    "My IP" auto-fill button does this for you.
  - `80/tcp` / `443/tcp` (HTTP/HTTPS) — source `0.0.0.0/0`, this is the
    only thing meant to be public (nginx).
  - Nothing else open — ES (9200), Kafka, the FastAPI backend port, and the
    new Slack MCP container all stay reachable only inside the
    docker-compose network, never exposed to the SG at all.

### Step 4 — Launch the instance
- AMI: Ubuntu 22.04/24.04 LTS (or Amazon Linux 2023 — either free-tier
  eligible; Ubuntu if you want apt-based Docker install steps to match most
  online guides).
- Instance type: `t2.micro` or `t3.micro` (whichever your region's free
  tier covers — check before launching, it varies).
- Storage: free tier includes up to 30GB EBS (gp2/gp3) — take the default
  8GB only if you're sure ES + Kafka + Docker images fit; realistically
  bump to ~20GB so you're not fighting disk space mid-setup.
- Attach the key pair + security group from steps 2–3.
- **Elastic IP**: allocate one and associate it with the instance once
  running. Without it, a stopped/restarted instance gets a new public IP
  every time, breaking DNS/bookmarks. EIP is free *while attached to a
  running instance* — only costs money if you allocate one and leave it
  unattached, so associate it right away.

### Step 5 — Connect + install Docker
```
ssh -i your-key.pem ubuntu@<elastic-ip>
sudo apt update && sudo apt install -y docker.io docker-compose-plugin
sudo usermod -aG docker $USER   # log out/in after this to pick up the group
```

### Step 6 — Ship the repo + secrets
- `git clone` this repo onto the box (or `scp` a built tarball — clone is
  simpler for now).
- `.env` is gitignored, so it won't come with the clone — `scp` it up
  separately (`scp -i your-key.pem .env ubuntu@<elastic-ip>:~/socrates/.env`)
  rather than typing secrets into a shell history on the box.
- **RAM watch**: `t2/t3.micro` = 1GB RAM. Elasticsearch's default heap will
  try to grab more than that alone. Before first `docker-compose up`, cap
  it — add/confirm `ES_JAVA_OPTS=-Xms256m -Xmx256m` (or similar low value)
  in the ES service's environment in `docker-compose.yml`, or the box will
  OOM. Watch `docker stats` after bringing the stack up to see real usage
  and adjust from there.

### Step 7 — Bring the stack up
```
cd socrates
docker compose up -d
docker compose ps      # confirm everything is healthy, not restart-looping
docker stats           # check memory headroom
```

### Step 8 — Persistence across reboots
- `docker compose up -d` alone won't survive an instance reboot unless the
  compose services have `restart: unless-stopped` (or `always`) set — check
  `docker-compose.yml` has this per-service, add if missing.
- Optional but recommended once this is stable: a systemd unit that runs
  `docker compose up -d` on boot, so a full instance stop/start (not just a
  container crash) also self-heals.

### Step 9 — Verify + lock down
- Hit `http://<elastic-ip>` (or your domain once DNS is pointed at the EIP)
  — confirm nginx/frontend load.
- Re-check the security group: only 22 (your IP), 80/443 (public) should be
  open. Nothing else.
- Confirm `.env` secrets aren't in git history and aren't world-readable on
  the box (`chmod 600 .env`).

### Not covered yet (revisit later, not needed for first deploy)
- HTTPS/TLS (Let's Encrypt via certbot, or an ALB in front) — fine to run
  HTTP-only while this is a personal/demo box; do before sharing the URL
  with anyone else.
- Terraform/IaC — worth doing once the manual steps above are done once by
  hand, so you understand what the automation is actually doing.
- Monitoring/log shipping off-box (currently ES is both the app's data
  store and would be the natural log target — fine for a single-box demo).

## Sequencing

1. LangGraph migration first — it's the foundation `notify_user` execution
   and the confirm/execute flow both depend on.
2. Slack MCP `notify_user` — needs LangGraph's `execute`/`notify` node to
   hang off of.
3. EC2 deploy — independent of the above two; can happen in parallel or
   first, since it's just hosting the current stack as-is. Revisit instance
   sizing once LangGraph + MCP client deps are added to `requirements.txt`
   (more RAM pressure on the same free-tier box).
