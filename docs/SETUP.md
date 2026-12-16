# Setup and Phase 1 walkthrough

The goal of Phase 1 is gate **G1: a new model version goes out as a canary from the registry.**
Steps 1 to 6 below get you there; step 7 records memory use for the week-1 report.

## 0. Prerequisites

The scripts are Bash and assume **Linux, or Windows with WSL2 (Ubuntu)**. On Windows, run
everything inside the WSL terminal, with the repo cloned inside WSL (not under `/mnt/c`).

| Tool | Notes |
| --- | --- |
| Docker | Docker Engine in WSL, or Docker Desktop with WSL integration on |
| kind | https://kind.sigs.k8s.io/docs/user/quick-start/#installation |
| kubectl | https://kubernetes.io/docs/tasks/tools/ |
| Helm 3 | https://helm.sh/docs/intro/install/ |
| kubectl argo rollouts plugin | https://argo-rollouts.readthedocs.io/en/stable/installation/#kubectl-plugin-installation |
| Python 3.11+ and make | `sudo apt install python3-venv make` on Ubuntu |

**Memory on a 12 GB laptop (WSL2):** cap WSL so Windows keeps enough RAM. Create
`C:\Users\<you>\.wslconfig` with:

```ini
[wsl2]
memory=7GB
swap=4GB
```

Then run `wsl --shutdown` in PowerShell and reopen the terminal.

## 1. Install and test locally

```bash
python3 -m venv .venv && source .venv/bin/activate
make dev
make test      # all unit tests should pass before touching the cluster
```

## 2. Create the cluster (first run: 10 to 20 minutes, mostly image downloads)

```bash
make cluster
```

At the end it prints the Helm chart versions it installed. Write them into an ADR and pin them
(`--version` in `scripts/setup_cluster.sh`), so the stack doesn't change under you.

## 3. Train and register version 1

```bash
make train
```

The Job downloads the UCI dataset inside the cluster, trains, and registers `bike-demand`
version 1. If the download fails, use `make train ARGS="--synthetic"` for now.

Open MLflow to see the run and the registered model:

```bash
kubectl --context kind-faultline -n faultline port-forward svc/mlflow 5000:5000
# http://localhost:5000
```

## 4. Deploy the model server

```bash
make deploy
```

Test it (in a second terminal):

```bash
kubectl --context kind-faultline -n faultline port-forward svc/model-server 8080:80
curl -X POST localhost:8080/predict -H 'content-type: application/json' -d '{"instances":[{
  "season":3,"yr":1,"mnth":7,"hr":8,"holiday":0,"weekday":2,"workingday":1,
  "weathersit":1,"temp":0.7,"atemp":0.65,"hum":0.5,"windspeed":0.2}]}'
```

## 5. Check Prometheus is scraping the pods

```bash
kubectl --context kind-faultline -n monitoring port-forward svc/prometheus-server 9090:80
# http://localhost:9090 -> query: sum by (model_version) (faultline_requests_total)
```

## 6. First canary (gate G1)

```bash
make train ARGS="--max-iter 50"   # registers version 2 (a weaker model, on purpose)
make canary V=2                   # 1 of 4 pods switches to version 2, then pauses
make status                       # watch it
make promote                      # continue to 50%, then 100%
# or: make abort                  # return to version 1
```

Send a few requests while the canary is paused: `model_version` in the responses should be "1"
for about three quarters of them and "2" for the rest.

## 7. Record memory use (week-1 task)

Let the stack sit for about 5 minutes after the canary, then:

```bash
make ram
```

This writes `reports/ram-<date>.md`. Copy the totals into the project doc's memory budget table.

## 8. Phase 2: traffic and faults

Install the update into your virtualenv first (it adds `httpx` as a dependency):

```bash
make dev
```

Keep the model-server port-forward from step 4 running. In a second terminal, start traffic:

```bash
faultline traffic --rate 5 --label-delay 30
```

Every 10 seconds it prints a line like:

```
t=    60s sent=300 [200=300] net_err=0 labels=150 | version 2: n=300 mae=51.3 | faults: none
```

`mae` is the mean absolute error on labels received so far, per model version.

In a third terminal, list the faults, then inject one and clear it a few minutes later:

```bash
faultline faults                              # catalog, parameters, what is active
faultline inject input-drift -p factor=0.5    # temperature halved: silent drift
faultline clear input-drift
faultline inject schema-change                # "hum" renamed: requests rejected (422)
faultline clear --all
faultline events                              # timestamps of every inject and clear
```

Watch the **FaultLine overview** dashboard while you do this. Input drift keeps every
request at status `ok`; only the "Mean absolute error on delayed labels" panel moves, about
`label-delay` seconds later. That gap is exactly what Phase 3 has to close.

All state lives in `runs/` (`active.json`, `events.jsonl`). Delete the folder to start a
fresh run.

## 9. Registry faults: bad model (#1) and corrupt model (#7)

Both work the same way: a bad version is **prepared** in the registry first, then
`inject` rolls it out as a canary. The inject time in the event log is the moment the
rollout starts, not the minutes spent preparing.

Before injecting, the rollout must be **Healthy** (fully promoted). Check with `make status`.

**Fault #1, bad model.** Train on shuffled labels; note the registered version it prints:

```bash
make train ARGS="--shuffle-labels"        # e.g. registers version 3, tagged faultline_fault=bad-model
faultline inject bad-model -p version=3   # 1 of 4 pods switches; rollout pauses at 25%
```

With traffic running, about a quarter of the answers now say `version 3`. They are all HTTP
200 and the pod is Ready. On the dashboard, the "Mean absolute error on delayed labels" line
for version 3 rises far above the stable one, about `label-delay` seconds later.

```bash
faultline clear bad-model                 # MODEL_URI back to the stable version
```

Argo Rollouts treats that as a rollback to stable and skips the canary steps, so the rollout
returns to Healthy within seconds.

**Fault #7, corrupt model (control).** This needs MLflow on localhost:5000:

```bash
kubectl --context kind-faultline -n faultline port-forward svc/mlflow 5000:5000   # separate terminal
faultline prepare corrupt-model --from-version 2   # copies version 2, truncates its model file
faultline inject corrupt-model -p version=4        # use the version prepare printed
make status                                        # canary pod stays 0/1 Ready
faultline clear corrupt-model
```

The canary pod downloads the model, fails to load it, and stays unready, so the Service
never sends it traffic. Users see no errors. That is why #7 is a control case: Kubernetes
readiness already handles it, and the benchmark should show zero bad predictions for it.

The registry keeps fault versions. They are tagged `faultline_fault` and described as
"Do not promote" in MLflow, so they are easy to tell apart from real releases.

## Troubleshooting

| Symptom | Likely cause and fix |
| --- | --- |
| Model-server pods never become ready | No version 1 in MLflow yet. Run `make train`, then `kubectl argo rollouts restart model-server -n faultline` |
| Training Job fails at download | The cluster can't reach archive.ics.uci.edu. Use `ARGS="--synthetic"` |
| MLflow answers 403 | A request used a host name not in `--allowed-hosts` (deploy/mlflow/Dockerfile) |
| Pods `Pending` | Not enough memory for the node. Raise the WSL memory cap or close other apps |
| `kubectl top` fails | metrics-server needs a minute after install |
| `inject bad-model` says the rollout is Paused or Progressing | A canary is in progress. `make promote` or `make abort` first, or clear the active fault |
| Traffic shows `net_err` rising | The port-forward to the model server stopped; restart it |

Start over at any time with `make down && make cluster`.
