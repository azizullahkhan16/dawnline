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
| KServe 0.21.0, ready to serve models | Working |
| Data download, data checks and model inputs for ISO New England | Working |
| Baselines scored on a held-out year | Working |
| First LightGBM model, with runs recorded in MLflow on the laptop | Working |
| Feature analysis: which inputs the model relies on | Working |
| Inputs chosen (32) and model settings tuned with Optuna | Working |
| The model scored on a held-out year, and an accuracy target | Working |
| Checks on every pull request: hooks, tests and a scan for secrets | Working |
| Cluster created by Terraform, with Argo CD 3.6.7 installed | Working |
| Every tool above installed from Git and kept in sync by Argo CD | Working |
| Shared object storage (SeaweedFS): one key pair per tool, created in the cluster, none in Git | Working |
| Kubeflow Pipelines keeps its files in the shared SeaweedFS and its records in the shared PostgreSQL | Working |
| Shared PostgreSQL, one database per tool, with passwords created in the cluster | Working |
| MLflow in the cluster, with its records in PostgreSQL and its files in SeaweedFS | Working |
| Argo CD, Kubeflow Pipelines and MLflow open through the shared gateway, each under its own name | Working |
| Image builds, managed by Argo CD | Planned |
| Monitoring and automated retraining | Planned |

The full plan, with the reason for every tool choice, is in [docs/PLAN.md](docs/PLAN.md).

## Results

The model was scored once on 2026, a year that no choice about the model was made on. It was
trained on 20 January 2024 to 30 December 2025 and then left unchanged for the whole year.

| Forecast for the next day | Average error (MAPE) | Average miss | Leans |
|---|---|---|---|
| Dawnline model | 3.89% | 513 MW | 0.57% low |
| The grid operator's own forecast | 3.15% | 380 MW | 2.58% low |
| Same hour last week | 10.88% | 1,439 MW | 1.36% high |

| 2026 | Q1 | Q2 | Q3 | Q4 |
|---|---|---|---|---|
| Dawnline model | 3.94% | 4.30% | 3.96% | 3.35% |
| The grid operator's own forecast | 2.66% | 3.76% | 3.02% | 3.14% |
| Same hour last week | 9.76% | 12.65% | 13.58% | 7.41% |

- All three are scored on the same 8,677 hours of ISO New England demand; 35 hours that lack
  one of the forecasts are left out.
- The model does not beat the operator, and was not expected to. It is about a third of the
  error of the forecast that costs nothing.
- The model uses a free weather forecast issued two days ahead, at eight places. The
  operator has its own weather forecasts, for more places.
- In use the model would be retrained every week. Here it was not, so the last weeks of 2026
  are forecast by a model that has seen nothing after 2025.
- The numbers are from data downloaded on 30 December 2026. EIA revises its figures, so a
  later download can give slightly different ones.

The accuracy target, set from these numbers: an average error of at most 4.0% over a year and
4.5% in any quarter, on days not used to build the model, and at most half the error of "same
hour last week". Matching the operator is a stretch goal, not a requirement.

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
| [Terraform](https://developer.hashicorp.com/terraform/install) | 1.14 or newer; tested with 1.14.4 | Creates the data volume, the cluster, the storage class and Argo CD. It downloads kind and Helm as providers, so neither needs installing |
| [kubectl](https://kubernetes.io/docs/tasks/tools/) | 1.35 to 1.37 | The cluster runs Kubernetes 1.36.4 |
| Git | any recent | To clone this repository |
| Bash | 3.2 or newer | The Bash that macOS ships is enough. On Windows, use Git Bash |
| [uv](https://docs.astral.sh/uv/) | Tested with 0.14.0 | Only for the data steps and development. It installs Python 3.12 itself |

The cluster also needs internet access, to download images.

Tested on Windows 11 with Docker Desktop and Git Bash. The scripts are written for Bash 3.2,
but their current versions have not been run on it. The full setup has not been run on macOS
or Linux yet; see [Known limits](#known-limits).

### Steps

Clone the repository and run every command from its root folder.

```bash
git clone https://github.com/azizullahkhan16/dawnline.git
cd dawnline
```

1. Create the cluster, one control-plane node and two workers, and install Argo CD on it.
   Terraform does both. It took two and a half minutes on the test laptop, most of it
   downloading Argo CD's images.

   ```bash
   ./scripts/cluster.sh create
   ```

   The cluster is added to `~/.kube/config` as the context `kind-dawnline`, which becomes the
   current context. If you have set `KUBECONFIG`, it must name one existing file, not a list.

2. Wait for the networking layer: cert-manager for certificates, and Envoy Gateway with one
   shared gateway as the entry point into the cluster. Argo CD has been installing both since
   step 1; this command installs nothing and returns when they are ready.

   ```bash
   ./scripts/networking.sh wait
   ```

3. Wait for KServe, which serves models. Argo CD installs it once the networking layer is
   healthy; this command installs nothing and returns when KServe is ready.

   ```bash
   ./scripts/kserve.sh wait
   ```

4. Wait for the shared data services: SeaweedFS (object storage), PostgreSQL, and External
   Secrets, which creates their keys and passwords. Argo CD installs SeaweedFS and PostgreSQL
   once the tools of step 2 and External Secrets are healthy; this command installs nothing
   and returns when all three are ready.

   ```bash
   ./scripts/storage.sh wait
   ```

5. Wait for Kubeflow Pipelines. Argo CD installs it last, because it keeps its files in the
   shared storage; this command installs nothing and returns when it is ready. On a new
   cluster its own images take 10 to 15 minutes to download.

   ```bash
   ./scripts/kubeflow-pipelines.sh wait
   ```

6. Wait for MLflow, which records training runs and holds the model registry. Argo CD
   installs it last too, because it keeps its records in PostgreSQL and its files in
   SeaweedFS; this command installs nothing and returns when it is ready.

   ```bash
   ./scripts/mlflow.sh wait
   ```

Steps 2 to 6 only wait, so they can be run in any order or in separate terminals.

### Check that it works

**Argo CD.** It installs every tool on its own after the cluster is created. All ten
applications should show `Synced` and `Healthy`:

```bash
kubectl --context kind-dawnline -n argocd get applications.argoproj.io
```

The full name is needed: Kubeflow Pipelines brings a resource type that is also called
`applications`, and the short name then lists that one, which is empty.

**Dashboards.** One command opens the shared gateway, and each dashboard has its own name on
it. The command keeps running until you press Ctrl+C.

```bash
./scripts/networking.sh forward
```

| Dashboard | Address |
|---|---|
| Argo CD | http://argocd.localhost:8081 |
| Kubeflow Pipelines | http://kubeflow.localhost:8081 |
| MLflow | http://mlflow.localhost:8081 |

A browser resolves every name ending in `.localhost` to the laptop, so nothing has to be
set up. Argo CD asks for a login: the user is `admin`, and this prints the password that
Argo CD generated for this cluster:

```bash
kubectl --context kind-dawnline -n argocd get secret argocd-initial-admin-secret -o jsonpath="{.data.password}" | base64 -d
```

The commands below open one tool each without the gateway.

**Pipelines.** Open the UI at http://localhost:8080 and create a run from one of the two tutorial
pipelines that come preloaded. The command keeps running until you press Ctrl+C.

```bash
./scripts/kubeflow-pipelines.sh ui
```

**Model serving.** No model is served yet; the project's own model arrives in a later phase.
Until then, check that the gateway and KServe are ready:

```bash
./scripts/networking.sh status
./scripts/kserve.sh status
```

The gateway `platform-gateway` should show `True` under `PROGRAMMED`, and the deployment
`kserve-controller-manager` should show `1/1`.

**Shared storage.** Kubeflow Pipelines and MLflow keep their files in SeaweedFS and their
records in PostgreSQL. Check that both are ready:

```bash
./scripts/storage.sh status
```

Every line under the keys heading should show `SecretSynced`, and three buckets should be
listed: `data`, `kfp-artifacts` and `mlflow`. To look inside them, open the file browser
at http://localhost:8888 with `./scripts/storage.sh ui`. After a pipeline run, its files are
under `/buckets/kfp-artifacts`. Five databases should be listed: `mlflow`, owned by `mlflow`;
`cachedb`, `mlmdpostgres` and `mlpipeline`, which Kubeflow Pipelines creates when it first
starts, owned by `kubeflow`; and PostgreSQL's own `postgres`.

**MLflow.** Open it at http://localhost:5000. The command keeps running until you press
Ctrl+C.

```bash
./scripts/mlflow.sh ui
```

While it runs, a training run started in another terminal is recorded there when
`MLFLOW_TRACKING_URI` names it. Without that setting the run goes to the file `mlflow.db` in
the root folder, as in "Get the data and build the model inputs" below.

```bash
MLFLOW_TRACKING_URI=http://localhost:5000 uv run python -m dawnline.training.train --run-name "first model in the cluster"
```

The run should appear in the experiment, and its model's files should open in the screen.
With the gateway open, `http://mlflow.localhost:8081` works as the address too, where Python
resolves the name; it does on Windows 11, and macOS and Linux are not checked.
The laptop needs no storage keys: it sends the files to MLflow, which writes them to the
bucket `mlflow`. Runs recorded earlier in `mlflow.db` are not copied over.

## Everyday commands

| Command | What it does |
|---|---|
| `./scripts/cluster.sh info` | Nodes, unhealthy pods, memory use and stored data |
| `./scripts/cluster.sh stop` | Stops the cluster to free memory; nothing is lost |
| `./scripts/cluster.sh start` | Starts it again |
| `./scripts/cluster.sh delete` | Deletes the cluster, keeps the data |
| `./scripts/kubeflow-pipelines.sh status` | Argo CD's application, deployments, the copied database password and storage keys, and pods that are not ready |
| `./scripts/mlflow.sh status` | Argo CD's application, MLflow's deployment and its copied database address and storage keys |
| `./scripts/mlflow.sh ui` | Opens MLflow at http://localhost:5000, which is also where training sends its runs |
| `./scripts/networking.sh status` | Argo CD's applications, cert-manager, Envoy Gateway, the gateway and the routes attached to it |
| `./scripts/networking.sh forward` | Opens the gateway at http://localhost:8081 and lists the addresses on it: the dashboards under their own names, and served models |
| `./scripts/kserve.sh status` | Argo CD's application, KServe's controller and every served model |
| `./scripts/storage.sh status` | Argo CD's applications, the pods and volume claims of SeaweedFS and PostgreSQL, the keys and passwords, the buckets and the databases |
| `./scripts/storage.sh ui` | Opens SeaweedFS's file browser at http://localhost:8888 |

Every script prints its full help when run with `help`.

## How the cluster is built

`./scripts/cluster.sh create` runs Terraform in three folders, one after the other:

| Folder | What it creates |
|---|---|
| `infra/terraform/storage` | The Docker volume `dawnline-data`, which outlives the cluster |
| `infra/terraform/cluster` | The kind cluster: node image, two workers, and the data volume mounted into each |
| `infra/terraform/bootstrap` | The `retained` storage class, Argo CD 3.6.7 from its Helm chart, and Argo CD's root application |

They are separate for two reasons. The volume must survive when the cluster is destroyed, so
it has a record of its own. And the third folder needs a cluster that already exists. Running
`create` again is safe: Terraform compares what exists with the files and adds only what is
missing. A `dawnline-data` volume from before Terraform managed it is imported, not replaced.

Each folder keeps a `terraform.tfstate` file, Terraform's record of what it created. The files
are ignored by Git, and the cluster's one holds the cluster's admin key, so do not commit or
share it. If a state file is lost, `./scripts/cluster.sh delete` still removes the cluster, and
`create` builds it again and imports the volume.

## What Argo CD manages

Argo CD installs tools from this repository on GitHub and keeps them as the repository says.
Terraform creates one application, `root`, which reads `deploy/apps/`. Every file there is one
more application. Each points at a tool's folder under `deploy/platform/`, or at the tool's
Helm chart.

| Application | Installs | From |
|---|---|---|
| `root` | The applications below | `deploy/apps/` |
| `cert-manager` | cert-manager 1.22.0 | `deploy/platform/cert-manager/` |
| `envoy-gateway` | Envoy Gateway 1.10.1, then the shared gateway once the controller is ready | `deploy/platform/envoy-gateway/` |
| `external-secrets` | External Secrets Operator 3.0.0, which creates the passwords and keys the tools need, so that none is stored in Git | Its Helm chart, from `charts.external-secrets.io` |
| `argocd-route` | The route that opens Argo CD's own screen through the gateway. Argo CD itself is installed by Terraform | `deploy/platform/argocd/` |
| `kserve` | KServe 0.21.0, then its model servers once the controller is ready | `deploy/platform/kserve/` |
| `kubeflow-pipelines` | Kubeflow Pipelines 2.18.3 in its variant for PostgreSQL, without the database and object store it ships: its records go to the shared PostgreSQL and its files to the shared SeaweedFS | `deploy/platform/kubeflow-pipelines/` |
| `mlflow` | MLflow 3.19.0: its database address and storage keys first, copied from `storage`, then the server | Its Helm chart, from `ghcr.io/mlflow/charts`, with the settings and copies in `deploy/platform/mlflow/` |
| `postgresql` | PostgreSQL 18.7, one pod from the official image: the passwords first, then the pod, which creates a role for each tool when it starts, with a database of its own or the right to create some | `deploy/platform/postgresql/` |
| `seaweedfs` | SeaweedFS 4.60, the shared object storage: one key pair per tool first, then one pod, then the buckets `data`, `kfp-artifacts` and `mlflow` | Its Helm chart, from `seaweedfs.github.io`, with the settings and keys in `deploy/platform/seaweedfs/` |

All belong to the Argo CD project `platform`, which allows only this cluster as the target.
As sources it allows this repository and the Helm chart repositories listed at the top of
`infra/terraform/bootstrap/main.tf`; a chart from a new repository is added there first.

Kubeflow Pipelines' folder holds a stored copy of Kubeflow's install files, about 1 MB, in
place of a link to them. The reason and the upgrade commands are at the top of
`deploy/platform/kubeflow-pipelines/kustomization.yaml`.

- A tool that needs another waits for it. Argo CD creates the applications in three rounds,
  each once the round before is healthy: first `cert-manager`, `envoy-gateway` and
  `external-secrets`; then `argocd-route`, `kserve`, `postgresql` and `seaweedfs`; then `kubeflow-pipelines`
  and `mlflow`, which keep their data in the two before them.
- Argo CD reads GitHub, not your local folder. A change takes effect after it is pushed, and
  within two to three minutes, which is how often Argo CD looks.
- A change made by hand in the cluster is undone, and removing a file from `deploy/apps/`
  uninstalls that tool.
- It reads the `master` branch. To try a branch before merging it, name it when creating the
  cluster, or again later on a running cluster:

  ```bash
  TF_VAR_repo_revision=my-branch ./scripts/cluster.sh create
  ```

  Run `./scripts/cluster.sh create` without it to go back to `master`. A fork is used the
  same way, with `TF_VAR_repo_url`.

## Data that survives a rebuild

kind stores a node's disk inside the node's container and deletes it with the cluster. Here, data
that must last is kept on a Docker volume named `dawnline-data`, which is mounted into every
worker node. Volume claims that ask for the `retained` storage class get one fixed folder on that
volume, so a rebuilt cluster finds the same data again, whichever worker a pod is placed on.

In practice: delete the cluster and create it again. Argo CD installs Kubeflow Pipelines again,
and earlier pipeline runs are still listed. The files in SeaweedFS and the databases in
PostgreSQL are kept the same way. Keys and passwords are not: a rebuilt cluster creates new
ones, every tool reads them from the cluster, and PostgreSQL sets its users' passwords to the
new ones each time it starts. MLflow keeps nothing itself, so its runs and registered models
come back with those two.

To erase everything, including the data:

```bash
./scripts/cluster.sh delete
docker volume rm dawnline-data
```

The next `create` then makes a new, empty volume. Terraform itself refuses to delete the volume:
`terraform destroy` in `infra/terraform/storage` stops with an error, on purpose.

The volume is also lost if Docker's own data is reset or Docker is uninstalled.

## Get the data and build the model inputs

This part needs no cluster: only uv, internet access and about 320 MB of free disk. Run every
command from the repository's root folder. The files go to `data/`, which Git ignores.

Tested on Windows 11 only, for the default region (ISO New England, code `ISNE`) and the dates
shown, with the downloads made on 30 December 2026. The code is plain Python, but these steps
have not been run on macOS or Linux. Their tests do pass on Ubuntu 24.04, in CI.

1. Install Python and the packages.

   ```bash
   uv sync
   ```

2. Download hourly demand from the US Energy Information Administration. No account is needed.
   EIA publishes one file per half year, each about 47 MB because it holds every US region, so
   these dates fetch six files, about 280 MB.

   ```bash
   uv run python -m dawnline.data.eia --start 2024-01-01 --end 2026-12-29
   ```

3. Download weather for the region's eight weather stations from Open-Meteo: 48 requests,
   22 MB. It pauses four seconds after each request to stay inside the free limit, so it takes
   about eight minutes (worked out from single requests; the whole run was not timed).

   ```bash
   uv run python -m dawnline.data.weather --start 2024-01-01 --end 2026-12-29
   ```

   - Open-Meteo's free API is for non-commercial use only and allows 10,000 calls a day. It
     counts a long request as several calls, and this download counts as about 940.
   - Open-Meteo keeps earlier forecasts from January 2024 only, so an earlier `--start` gives
     demand with no forecast weather beside it.
   - An `--end` of yesterday worked. Whether today's date works was not tested.

   If either download stops halfway, run the same command again: files already saved are kept.
   Each download goes into a folder named after today's date, such as
   `data/raw/eia930/2026-12-30/`, and the next steps read the newest folder of each source.

4. Check the downloads. It prints `PASS` or `FAIL` for demand, forecast weather and actual
   weather, with the rule that was broken, and takes about ten seconds.

   ```bash
   uv run python -m dawnline.data.checks
   ```

5. Join demand and weather into one table with a row per hour. It runs the same checks first
   and stops if one fails. Output: `data/interim/ISNE/hourly.parquet`.

   ```bash
   uv run python -m dawnline.data.hourly
   ```

6. Build the model inputs: calendar, past demand and forecast weather for each hour, 32
   columns. Output: `data/processed/ISNE/features.parquet`.

   - Wind speed and cloud cover are downloaded but are not inputs: models trained without
     them were as accurate.
   - One input is worked out from the others: the region's average temperature over the
     24 hours ending at each hour. Of 25 such candidates tried, it alone lowered the
     error enough to keep.

   ```bash
   uv run python -m dawnline.features.build
   ```

7. Score the two baselines a model has to beat: the same hour one week ago, and the grid
   operator's own forecast. It prints the average error for each quarter of 2025, which is
   where models will be compared, and for 2026, which is held out for the final score.

   ```bash
   uv run python -m dawnline.training.evaluate
   ```

   With the downloads above, on 2026 the operator's forecast is 3.15% off on average and
   "same hour last week" is 10.88% off.

8. Train the model and record the run in MLflow. It trains once for each quarter of 2025, on
   the days before that quarter, and prints the model's error beside the two baselines. It
   also saves a model trained on every day before 2026.

   ```bash
   uv run python -m dawnline.training.train --run-name "first model"
   ```

   - With the downloads above, the model is 4.10% off on average across the four quarters.
   - It takes about 40 seconds.
   - MLflow draws a "Downloading artifacts" progress bar while it saves the model. It is
     reading the files it has just written; nothing comes from the internet.
   - It creates `mlflow.db` and `mlruns/` in the root folder. Git ignores both.
   - Three switches are for experiments, and each run's switches are recorded in MLflow.
     - `--drop-group weather` leaves a group of inputs out: `calendar`, `demand` or
       `weather`. Repeat it to leave out more.
     - `--drop-input "BOS_*"` leaves out the inputs whose name matches, with `*` standing
       for any text. `"BOS_*"` is one station; `"*_dew_point_2m"` is one weather variable
       at every station. Keep the quotes, and repeat it to leave out more. A pattern that
       matches no input is refused.
     - `--weather-source actual` or `--weather-source forecast_1_day_ahead` fills the
       weather inputs from another source. Neither could be known in time for a real
       forecast, so their features are built in memory from the hourly table and never
       saved.
   - 2026 is scored only when `--held-out` is added, which also prints the table under
     Results. It was used once, after every choice about the model had been made. A choice
     made on those days would make their score too good, so if you change the model, judge
     the change on the 2025 quarters.
   - MLflow prints a hint about integer columns and missing values. It concerns the calendar
     inputs, which are never missing, so it can be ignored.

9. Compare runs in the MLflow screen at http://127.0.0.1:5000. Start it from the root folder,
   because it reads the `mlflow.db` in the folder it is started from. It runs until you press
   Ctrl+C. If port 5000 is taken, add `--port` with another number.

   ```bash
   uv run mlflow ui
   ```

10. See which inputs the model relies on. It trains one model for each quarter of 2025,
    prints LightGBM's own importance, then shuffles inputs in that quarter and prints how
    much the error grows. Inputs are shuffled in sets as well as alone (a whole group, one
    station, one weather variable across the stations), because inputs that carry the same
    information hide each other when shuffled one at a time.

    ```bash
    uv run python -m dawnline.training.feature_analysis
    ```

    - It takes about 35 seconds. It only prints; nothing is saved and nothing goes to
      MLflow.
    - `--top 20` lists more single inputs than the default 10.
    - A high number means the model uses an input, not that it needs it. With LightGBM's
      default settings, past demand had 59% of the importance by gain, yet a model
      trained without it (`--drop-group demand` in step 8) was about as accurate: 5.03%
      against 5.01%.

11. Search for better model settings. It tries sets of LightGBM settings with Optuna,
    scores each on the four quarters of 2025 exactly as step 8 does, and records each as a
    run in MLflow under one parent run.

    ```bash
    uv run python -m dawnline.training.tune --trials 50
    ```

    - 50 trials took about 11 minutes on the laptop this was written on.
    - The first trial is always the settings in use, so the best of the search is never
      worse than where it started. The settings in the code already come from a search of
      50 trials, which took the error from 5.01% to 4.51%, so a new search should find
      little. That has not been checked.
    - It changes nothing by itself. It prints the best settings; to use them, set them in
      `PARAMS` and `NUM_BOOST_ROUND` in `src/dawnline/training/train.py`.
    - 2026 is never used here, so the search cannot fit the held-out year.

The region is read from the environment variable `DAWNLINE_REGION`. Only `ISNE` is defined so
far, in `src/dawnline/config.py`; no other region has been tried.

## Repository layout

Folders are added as their first file arrives. The full planned layout is in
[docs/PLAN.md](docs/PLAN.md).

```
dawnline/
├── docs/                 plan and architecture
├── notebooks/            data exploration, committed without outputs
├── infra/terraform/      data volume, cluster, storage class and Argo CD
├── deploy/apps/          one Argo CD application per tool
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

The hooks run on every commit. One of them, [gitleaks](https://github.com/gitleaks/gitleaks),
stops a commit that adds a password, API key or token.

- The first commit takes a few minutes, once: pre-commit downloads Go and builds gitleaks.
  It took 4 minutes on the test laptop.
- If it stops a commit for a value that is not a secret, add `# gitleaks:allow` at the end
  of that line.

GitHub Actions runs the hooks and the tests on Ubuntu 24.04 for every pull request and for
every push to `master`, and scans every commit for secrets; see
[.github/workflows/ci.yml](.github/workflows/ci.yml). To run the same two checks before you
push:

```bash
uv run pre-commit run --all-files
uv run pytest
```

## Known limits

- **Rootless Docker, or a moved Docker data folder:** not tested. The cluster takes the data
  volume's folder from Docker itself, so no path should need changing.
- **Terraform is tested on Windows only:** creating, stopping, starting and deleting the cluster
  were run with Terraform 1.14.4 on Windows 11. The provider versions are locked for Linux and
  macOS too, but nothing has been run there.
- **Connections inside the cluster are not encrypted:** the tools reach PostgreSQL and
  SeaweedFS, and the gateway reaches Argo CD, over plain connections that do not leave the
  cluster. A managed database and
  object store in a cloud are reached over TLS.
- **Kubeflow's database user may create databases:** Kubeflow Pipelines creates its three
  databases itself and stops if it may not. Its user cannot read another tool's tables.
- **LightGBM security advisory:** LightGBM 4.7.0, the newest release, has an open advisory
  ([CVE-2026-92786](https://github.com/advisories/GHSA-fhjh-xqqj-cjf5)) with no fixed version:
  a model file crafted by an attacker can corrupt memory. This project only loads models it
  trained itself. Do not load a LightGBM model file from a source you do not trust.
- **The gateway is local only:** kind has no load balancer, so the gateway is reached with a
  port-forward, over HTTP. Dashboards are told apart by names ending in `.localhost`, and
  models by the `Host` header. In a cloud it would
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
- **Weather:** [Weather data by Open-Meteo.com](https://open-meteo.com/), licensed
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The files are saved as downloaded;
  the project joins them to the demand data without changing the values.

## Licence

The code is released under the [MIT License](LICENSE). The data keeps its own terms, listed above.
