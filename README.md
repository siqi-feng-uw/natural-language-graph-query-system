# Waterloo Journey Agent

A bilingual trip planner for Waterloo. Ask “Take transit to Conestoga Mall. If
it takes over 45 minutes, check driving too.” Then change the limit in Chinese
with “改成半小时”. The agent keeps the destination, checks transit schedules
and calls driving directions only when the condition is met.

[Model comparison](#independent-model-comparison) · [Architecture](#platform-verification) · [Deployment checks](https://github.com/siqi-feng-uw/natural-language-graph-query-system/actions/runs/49146938744)

On 20 held-out requests repeated three times, GPT-5.4-mini matched 59/60
expected plans with 1.24 s P95 model latency. The server checks route
constraints separately.

[Try the public demo](https://natural-language-graph-query-system.onrender.com)
with: **Walk from Waterloo Public Library Main to University of Waterloo.**
A sleeping Render instance may take extra time to start.

- [Agent workflow](journey_agent.py) and [navigation API](navigation.py)
- [Bilingual evaluation cases](data/journey-evaluation-cases.md) and [CI workflow](.github/workflows/platform.yml)
- [Offline tests](tests/) and [Kubernetes configuration](ops/k8s/local.yaml)

Run the offline Python suite with Python 3.12, Make, and a C++17 compiler:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
make test
```

The suite requires no provider credentials. For the Redis integration test,
provide a disposable Redis database through `TEST_REDIS_URL`. CI also runs
the JavaScript geolocation check and the Docker build.

### Journey constraint extraction

GPT-4.1-mini, temperature 0, 30 bilingual cases × 3 calls each. Exact matches
require all constraints to match the expected state after the update.

| Run | Exact matches | Exceptions | Three-run agreement |
| --- | ---: | ---: | ---: |
| [v1](https://github.com/siqi-feng-uw/natural-language-graph-query-system/actions/runs/49142674669) | 57/90 (63.3%) | 21 | 19/30 |
| [v2](https://github.com/siqi-feng-uw/natural-language-graph-query-system/actions/runs/49143195955) | 85/90 (94.4%) | 0 | 28/30 |

V2 added strict tool schemas, local timestamp normalization and revised
instructions. We used v1 errors to refine v2, so these are development-set
results. Remaining errors concerned transfer preferences (3), mode comparison
(1) and removal of a walking limit (1). These runs measure constraint extraction
and state updates only. The separate release configuration check blocked deployment.

### Independent model comparison

[20 new requests](data/journey-holdout.json) × 3 calls per model, frozen at
`1f32256` before the [paired evaluation](https://github.com/siqi-feng-uw/natural-language-graph-query-system/actions/runs/49149216923).
Both used journey-v2 and provider sampling defaults. Six follow-ups used a
fixed prior state. Each trial checks the full merged plan including clarification.

| Model | Matches | 3/3 correct cases | Median | P95 | Total tokens |
| --- | ---: | ---: | ---: | ---: | ---: |
| gpt-4.1-mini | 60/60 | 20/20 | 1.48 s | 2.12 s | 59,880 |
| gpt-5.4-mini | 59/60 | 19/20 | 0.89 s | 1.24 s | 65,524 |

One gpt-5.4-mini trial asked an unnecessary question when comparing driving
and transit by distance. P95 covers the model call only. The two jobs ran
sequentially, and 20 prompts are too few to establish an accuracy advantage.
This test does not evaluate route quality. To reproduce the summary, pass the
two extracted holdout JSON files to `python scripts/compare_holdout.py`.

### Decision rules

For conditional driving, compare the fastest **feasible** transit duration in seconds
with the user's threshold. At exactly 45 minutes retain transit; at 45 minutes and
one second also query driving. With no feasible transit, query driving if the user
enabled fallback. A driving query adds a candidate; the user's ranking preference
still determines the recommendation. Ask for a threshold when "too long" is
unspecified. Follow-ups change only the named constraints and retain confirmed places.

[Review the bilingual evaluation cases](data/journey-evaluation-cases.md).
Score extraction, deterministic route decisions, and full conversations separately.
CI runs offline regression checks for documentation, tests, reporting and
Terraform-only changes. Application and prompt changes trigger 90 live calls
on same-repository PRs and again on main before deployment. Comparison runs
require manual dispatch with `compare` enabled (120 calls). The standard live
job reads `LLM_MODEL` from the model-evaluation environment and uses the same
sampling defaults as production (`python journey_eval.py --omit-temperature`).
The 90% gate counts every trial, including
exceptions. The report separates exceptions, incorrect predictions and unexpected
changes to unmentioned fields. Field accuracy uses explicitly labeled trials. Never approve secrets on unreviewed branches.

### Platform verification

```text
Browser → hosted.py → NavigationSession → versioned journey prompt → model
                           ↓                    ↓ extracted constraints
                     Redis (optional)      GRT / routing API → ranked routes
                          /metrics → Prometheus → Grafana
```

Source files are tracked directly. Make and Docker extract the bundled GRT
transit snapshots from `source.tar.gz`. Install requirements, compile the C++
workers with `make`, then set PUBLIC_URL,
GEOAPIFY_API_KEY, LLM_API_KEY and LLM_MODEL and run `python hosted.py`.
Alternatively run `docker compose up --build` and open localhost:10000. Local
Grafana is on port 3000. Set token price variables to enable USD estimates.
Redis persists navigation state for 30 minutes; the older graph lab is per process.

Local checks, 2026-11-26: 90 Python tests passed with real disposable Redis,
including cross-instance state restoration and stale revision rejection. The
JavaScript geolocation check and Ruff correctness checks passed. Terraform
init and validate succeeded for ops/cloud. No cloud resources were created.

GitHub Actions also passed Docker build, real Redis regression tests, kind pod
replacement and an isolated CPU-load HPA check (at least three ready app replicas
from two). HPA used a local metrics server and an offline liveness-based readiness
override; provider reachability was not part of that experiment.
[Verification run](https://github.com/siqi-feng-uw/natural-language-graph-query-system/actions/runs/45896160461).


![Grafana during simulated HTTP navigation traffic](reports/grafana-synthetic.png)

This dashboard capture used simulated model latency without provider usage or a
map request. Token and routing panels therefore have no observations.

HTTP benchmark: k6 + Waitress on loopback, 3 navigation turns per virtual user,
30 ms simulated model, no live provider, no confirmed endpoints or map-routing
latency. Admission allowed two active requests. With a 4-position queue,
POST failures were 68.3% at 20 VUs and 76.7% at 50 VUs. With a 12-position
queue, 60/60 and 150/150 passed, with successful POST P95 of 316 ms and 953 ms.
These short bursts measure local admission and HTTP overhead. They cannot
predict real model latency or production capacity. Reproduce with
`scripts/local_load_server.py` and `USERS=50 k6 run scripts/load.js`.

For kind, create a test cluster, build/load journey:ci, and run
`bash scripts/kind-session.sh` against that disposable cluster. This test
replaces one app pod and resumes the same cookie on another. The local Redis
deployment is ephemeral; Redis host failure is outside this experiment.
HPA requires a working cluster metrics server and CPU load to verify scale-out.

Release workflow: after passing checks on main, publish a SHA-tagged GHCR
image and deploy the matching source commit via the Render deploy hook.
Set production environment secret RENDER_DEPLOY_HOOK and variable PUBLIC_URL;
turn off Render's independent auto-deploy before enabling the gate. The smoke
check requires the expected commit, healthy dependencies, and real place matches.
Six local Terraform plan tests passed with a mocked Google provider.
They check bootstrap permissions, scaling bounds, the startup probe, image
pinning, secret access and URL validation. No GCP resources were provisioned.
Run `terraform test` after initialization in `ops/cloud` with Terraform 1.7+.
Cloud Run configuration lives in ops/cloud. Initialize the registry with
image empty, push an image, then supply its digest, canonical URL, model, and
existing Secret Manager IDs. Use an authorized sandbox project, verify the
private service with an identity token, then destroy the stack.


Supported requirements: departure or arrival time (Waterloo local time), total walking
minutes, 0–2 transfers, avoiding ION, comparing walk/drive/transit, fastest/shortest/
least-walking/fewest-transfer preferences, and conditional driving fallback when transit
exceeds an explicit duration threshold or has no feasible result. Each candidate includes
server-checked evidence; failed constraints are never silently relaxed. Unsupported requests
trigger clarification. Only user-confirmed map coordinates go to routing, not the LLM context.

This is a bounded application agent, not a general autonomous navigator. Arrival-deadline
search samples departures every 20 minutes in the preceding four hours and validates actual
connections; it may miss feasible itineraries. Transit has no real-time delay/cancellation
feed. Driving excludes live traffic, parking and the walk from parking. No turn-by-turn
tracking, accessibility guarantee, fares, or intermediate-stop planning is provided.

Implementation: `journey_agent.py` (tool schema, state updates, orchestration, evidence),
`navigation.py` (session lifecycle), `transit.py` (schedule search), `web/navigation.html`
(chat-first UI). Original graph algorithms remain available at `/lab`.

Validation: `python3 -m unittest discover -s tests -p 'test_*.py'` and
`node tests/geolocation.test.js`. New regression cases cover constraint retention/removal,
clarification, coordinate privacy, impossible walking limits, conditional fallback,
mode comparison, transfer/rail restrictions and arrival deadlines.

### Source and data

The graph lab at `/lab` uses the C++ engine under [`engine/`](engine/) and the
street generator under [`generator/`](generator/). The adapted course sources
are listed in [PROVENANCE.json](PROVENANCE.json). Transit uses Grand River Transit
schedule snapshots with [source and licence details](data/grt/README.txt).
