# Dawnline

An end-to-end MLOps platform that forecasts tomorrow's hourly electricity demand for one US grid
region and keeps itself accurate: it collects new data, checks it, retrains, releases the better
model, watches it, and retrains again when accuracy drops.

Everything runs on one laptop, on a local Kubernetes cluster. Each part that would differ in a
cloud sits behind a standard interface (the S3 API, Kubernetes), so moving it later means changing
configuration, not code.

## Status

Work in progress. The project is built in phases, and this README only describes what is in the
repository today.

| Part | State |
|---|---|
| Local Kubernetes cluster with storage that survives a rebuild | Working |
| Kubeflow Pipelines 2.18.3 | Working |
| Networking layer: cert-manager and one shared gateway (Envoy Gateway) | Working |
| KServe 0.21.0, serving a sample model | Working |
| Data, features and the first model | Planned |
| Argo CD, MLflow, shared object storage, CI/CD | Planned |
| Monitoring and automated retraining | Planned |

The full plan, with the reason for every tool choice, is in [docs/PLAN.md](docs/PLAN.md).

## The business case

An electricity retailer buys power one day ahead. Buy too little and the shortfall is bought at the
real-time price; buy too much and the surplus is paid for and not used. The model's output is 24
hourly demand values for the next day, judged by its average percentage error (MAPE) against two
baselines: the same hour one week ago, and the grid operator's own day-ahead forecast.

## Target architecture

This is where the project is heading, not what runs today.

```
GitHub (code + deployment config)
   |-- GitHub Actions: test, build images --> GitHub Container Registry
   |-- Argo CD pulls config and keeps the cluster in sync

kind Kubernetes cluster on the laptop
   Kubeflow Pipelines     daily: ingest -> validate -> features -> forecast -> monitor
                          weekly or on alert: train -> evaluate -> register -> release
   MLflow                 experiments and model registry
   SeaweedFS              S3-compatible store for data, models and pipeline files
   KServe                 serves the current model over HTTP
   Envoy Gateway          the one entry point for requests to served models
   PostgreSQL             forecasts, actuals, errors
   Prometheus + Grafana   system and model dashboards, alerts
```

A diagram with numbered steps is in `docs/architecture.html`; open it in a browser after cloning.

## Set up

### What you need

| Tool | Version | Notes |
|---|---|---|
| Docker | Docker Desktop (WSL 2 on Windows) or Docker Engine | Tested with 15 GB of memory given to Docker |
| [kind](https://kind.sigs.k8s.io/) | 0.33.0 | The cluster config pins the node image this release lists |
| [kubectl](https://kubernetes.io/docs/tasks/tools/) | 1.35 to 1.37 | The cluster runs Kubernetes 1.36.4 |
| Git | any recent | kubectl uses it to download the Kubeflow manifests |
| Bash | 3.2 or newer | The Bash that macOS ships is enough. On Windows, use Git Bash |

The cluster also needs internet access, to download images and the sample model.

Tested on Windows 11 with Docker Desktop and Git Bash. The cluster and Kubeflow scripts are also
checked on Bash 3.2, but the full setup has not been run on macOS or Linux yet; see
[Known limits](#known-limits).

### Steps

Clone the repository and run every command from its root folder.

```bash
git clone https://github.com/azizullahkhan16/dawnline.git
cd dawnline
```

1. Create the cluster: one control-plane node and one worker.

   ```bash
   ./scripts/cluster.sh create
   ```

2. Install Kubeflow Pipelines. The first install takes 10 to 15 minutes while images download.

   ```bash
   ./scripts/kubeflow-pipelines.sh install
   ```

3. Install the networking layer: cert-manager for certificates, and Envoy Gateway with one
   shared gateway as the entry point into the cluster.

   ```bash
   ./scripts/networking.sh install
   ```

4. Install KServe, which serves models. It needs the networking layer, and stops without
   changing anything if that layer is missing or not ready.

   ```bash
   ./scripts/kserve.sh install
   ```

Steps 2 and 3 do not depend on each other. Step 4 depends on step 3.

### Check that it works

**Pipelines.** Open the UI at http://localhost:8080 and create a run from one of the two tutorial
pipelines that come preloaded. The command keeps running until you press Ctrl+C.

```bash
./scripts/kubeflow-pipelines.sh ui
```

**Model serving.** Serve the sample model, a LightGBM classifier from KServe's docs. It is ready
when `READY` shows `True`, a few minutes the first time.

```bash
kubectl apply -k deploy/platform/kserve/sample
kubectl get inferenceservice -n kserve-sample -w
```

In a second terminal, open the gateway at http://localhost:8081 and leave it running:

```bash
./scripts/networking.sh forward
```

Send a request. The gateway picks the model by host name, so the `Host` header is required.

```bash
curl -H "Host: lightgbm-iris-kserve-sample.example.com" -H "Content-Type: application/json" \
  -d @deploy/platform/kserve/sample/iris-input-v2.json \
  http://localhost:8081/v2/models/lightgbm-iris/infer
```

The answer is JSON with `"model_name":"lightgbm-iris"` and six probabilities, three for each of
the two flowers in the request. Remove the sample with:

```bash
kubectl delete -k deploy/platform/kserve/sample
```

## Everyday commands

| Command | What it does |
|---|---|
| `./scripts/cluster.sh info` | Nodes, unhealthy pods, memory use and stored data |
| `./scripts/cluster.sh stop` | Stops the cluster to free memory; nothing is lost |
| `./scripts/cluster.sh start` | Starts it again |
| `./scripts/cluster.sh delete` | Deletes the cluster, keeps the data |
| `./scripts/kubeflow-pipelines.sh status` | Deployments, volume claims and pods that are not ready |
| `./scripts/kubeflow-pipelines.sh uninstall` | Removes Kubeflow Pipelines, keeps its data |
| `./scripts/networking.sh status` | cert-manager, Envoy Gateway, the gateway and the routes attached to it |
| `./scripts/networking.sh uninstall` | Removes the networking layer; refuses while KServe is installed |
| `./scripts/kserve.sh status` | KServe's controller and every served model |
| `./scripts/kserve.sh uninstall` | Removes KServe and every served model, keeps the networking layer |

Every script prints its full help when run with `help`.

## Data that survives a rebuild

kind stores a node's disk inside the node's container and deletes it with the cluster. Here, data
that must last is kept on a Docker volume named `dawnline-data`, which is mounted into the worker
node. Volume claims that ask for the `retained` storage class get one fixed folder on that volume,
so a rebuilt cluster finds the same data again.

In practice: delete the cluster, create it, install Kubeflow Pipelines again, and earlier pipeline
runs are still listed.

To erase everything, including the data:

```bash
./scripts/cluster.sh delete
docker volume rm dawnline-data
```

The volume is also lost if Docker's own data is reset or Docker is uninstalled.

## Repository layout

Folders are added as their first file arrives. The full planned layout is in
[docs/PLAN.md](docs/PLAN.md).

```
dawnline/
├── docs/                 plan and architecture
├── infra/kind/           cluster config and the storage class
├── deploy/platform/      what runs on the cluster, one folder per tool
├── scripts/              Bash helpers for setup
├── src/dawnline/         Python package
└── tests/
```

## Development

Python work uses [uv](https://docs.astral.sh/uv/) and Python 3.12.

```bash
uv sync
uv run pytest
uv run pre-commit install
```

## Known limits

- **Rootless Docker, or a moved Docker data folder:** `infra/kind/cluster.yaml` expects Docker's
  volumes under `/var/lib/docker/volumes`. Change the `hostPath` there to match your setup.
- **Kubeflow Pipelines storage:** it currently uses the MySQL and SeaweedFS that ship with it. A
  shared object store replaces the bundled one in a later phase.
- **The gateway is local only:** kind has no load balancer, so the gateway is reached with a
  port-forward, over HTTP, and models are told apart by the `Host` header. In a cloud it would
  get a real address and DNS names.

## Roadmap

| Phase | Goal |
|---|---|
| 0 | Setup and risk checks: cluster, Kubeflow Pipelines, KServe, memory measurement |
| 1 | Business case, data, first model |
| 2 | Platform as code and CI/CD |
| 3 | Training pipeline |
| 4 | Serving and release |
| 5 | Monitoring and automated retraining |
| 6 | Proof and portfolio |

## Data sources

- **Electricity demand:** [EIA-930 hourly grid data](https://www.eia.gov/electricity/gridmonitor/)
  from the US Energy Information Administration. Public domain.
- **Weather:** [Open-Meteo](https://open-meteo.com/). Licensed CC BY 4.0.

## Licence

The code is released under the [MIT License](LICENSE). The data keeps its own terms, listed above.
