# Dawnline: MLOps project plan for day-ahead electricity demand forecasting

Status: draft for your review. Written 28 December 2026.
Project name: **Dawnline**, chosen 29 December 2026. Planned repo name: `dawnline`.
Every version and fact below was checked online that day; sources are at the end. Items marked **to verify** are not confirmed yet and are checked in Phase 0.

## 1. What we are building

A system that forecasts tomorrow's hourly electricity demand for one US grid region, and keeps itself accurate without manual work: it collects new data, checks it, retrains, releases the better model, watches it, and retrains again when accuracy drops.

It runs entirely on your laptop. Every part that would differ in a cloud sits behind a standard interface, so moving it later means changing configuration, not code.

**Finished means:** you can run one command, replay 12 months of real data in a few hours, and show on a dashboard each time the system noticed a problem, retrained, and released a new model, with nobody touching it.

## 2. Business case

| | |
|---|---|
| Who | An electricity retailer that buys power one day ahead for one grid region (a "balancing authority") |
| Decision | How many megawatts to buy for each hour of tomorrow |
| Why accuracy matters | Buy too little and the shortfall is bought at the real-time price. Buy too much and the surplus is paid for and not used. |
| Model output | 24 hourly demand values for the next day, produced each morning |
| Main metric | MAPE (average percentage error) of the next-day forecast |

Two baselines the model must be compared with:

1. **Seasonal naive:** tomorrow equals the same hour one week ago. The model must clearly beat this.
2. **The grid operator's own day-ahead forecast.** EIA publishes it in the same file as the actual demand, so the comparison is free and fair.

Beating the operator is **not** guaranteed. Published projects on the same data report operators at about 3 to 4% error, and LightGBM models anywhere from 2.4% to 6.8% depending on region and weather inputs. So the accuracy target is set at the end of Phase 1, after we have measured our own baselines. The cost model (what one percentage point of error costs) is also written in Phase 1, with its assumptions stated. Set 30 December 2026; see "Phase 1 results" in section 6.

This project is judged on the system, not on a record-breaking model. Many public projects already forecast this dataset; few automate the full loop.

## 3. Data

| Source | What | Access | Checked |
|---|---|---|---|
| EIA-930 bulk files | Hourly demand, operator's demand forecast, generation, per balancing authority. One CSV per half-year, about 47 MB. | Free download, **no key or account**. Public domain. | Files for 2024 and 2026 return OK. The current file was updated on 27 Dec 2026. |
| EIA API v2 | The same data, hour by hour | Free key by email. 5,000 rows per request. | Optional. Only needed if we want hourly instead of daily updates. |
| Open-Meteo | Weather forecasts and history (temperature drives demand) | Free without a key for non-commercial use, up to 10,000 calls a day. Licence CC-BY 4.0, credit required. | Live, archive, historical-forecast and previous-runs endpoints all answered without a key. |

Two data rules that shape the design:

- **Train on forecast weather, not actual weather.** At prediction time we only have a forecast. Use Open-Meteo's Previous Runs API, which gives each hour's value as it was predicted 1 to 7 days before (`temperature_2m_previous_day1` and so on). Most models are kept from January 2024; only GFS temperature goes back to March 2021. Do not use the Historical Forecast API for this: it joins the first hours of each model run into one series, so it is close to actual weather, not a day-ahead forecast. Confirmed 30 December 2026: Open-Meteo's pricing table lists both APIs as included in the free non-commercial tier, and the FAQ line about needing a paid plan is about the paid Standard plan. Tested without a key: one year of 12 hourly series for one place answered, cost 31 of the 10,000 daily calls, and its data began on 19 January 2024.
- **EIA revises past values.** Each download is stored unchanged with its date, so any training run can be reproduced.

The region is ISNE (ISO New England), chosen on 30 December 2026 after checking data quality for five candidates. The reasons are in section 5.

## 4. Architecture

Full diagram with logos and numbered steps: [architecture.html](architecture.html).

```
GitHub (code + deployment config)
   |-- GitHub Actions: test, build images --> GitHub Container Registry
   |-- Argo CD (on the laptop) pulls config and keeps the cluster in sync

kind Kubernetes cluster on the laptop (created by Terraform)
   Kubeflow Pipelines
      daily:   ingest -> validate -> features -> forecast tomorrow -> store
      daily:   monitor (compare yesterday's forecast with actuals, check drift)
      weekly or when monitoring says so:
               train -> evaluate vs current model -> register -> release
   MLflow        experiments and model registry (PostgreSQL + object storage)
   SeaweedFS     one shared S3-compatible store: raw data, features, models,
                 and Kubeflow's pipeline artifacts (a bucket each)
   KServe        serves the current model over HTTP
   PostgreSQL    forecasts, actuals, errors
   Prometheus + Grafana   system and model dashboards, alerts
```

| Job | Tool and version | Why this one | In a cloud |
|---|---|---|---|
| Language, packaging | Python 3.12, uv 0.14.0 | MLflow 3.19 needs Python 3.11+. You have 3.12 installed. | Same |
| Cluster | kind 0.33.0 on Docker Desktop | Real Kubernetes in containers. Kubernetes is in 64% of MLOps postings. | EKS, AKS or GKE |
| Infrastructure as code | Terraform (1.14 or newer; latest 1.17.3), kind provider 0.13.0, Helm provider 3.3.0 | Terraform is in 44% of postings. Same workflow as a cloud. | Same tool, cloud modules |
| CI | GitHub Actions | Free on standard runners for public repos | Same |
| Image registry | GitHub Container Registry | Container storage is currently free | ECR, ACR, Artifact Registry |
| CD | Argo CD 3.6.7 | Pulls from GitHub, so the laptop needs no inbound access | Same |
| Pipelines | Kubeflow Pipelines 2.18.3 | Built for ML on Kubernetes. 29% of postings. | Same, or a managed service |
| Secrets | External Secrets Operator 3.0.0 | Passwords and keys are created in the cluster, so none is stored in Git. Argo CD's docs recommend this style. | Same, reading a cloud secret manager |
| Object storage | SeaweedFS 4.60 | S3-compatible and Apache-2.0. One shared install that we own; Kubeflow Pipelines and MLflow both point at it. | S3, Blob, GCS |
| Database | PostgreSQL 18.7, one pod from the official image | MLflow's records, and later the forecasts, actuals and errors. No operator: see section 5. | Managed PostgreSQL, or CloudNativePG with backups |
| Data checks | Pandera 0.37.1 | Light, active, schema checks in Python | Same |
| Model | LightGBM 4.7.0 | Standard for this kind of table data. No GPU needed. | Same |
| Tracking, registry | MLflow 3.19.0 | 49% of postings, the top ML-specific tool | Same, or managed MLflow |
| Serving | KServe 0.21.0, Standard mode | Kubernetes-native. Standard mode needs no Knative or Istio. | Same |
| Entry point for models | Gateway API with Envoy Gateway 1.10.1; cert-manager 1.22.0 for KServe's webhook certificates | KServe's Standard mode needs both. Gateway API is the option its docs recommend. | Same, with a cloud load balancer in front |
| Dashboards, alerts | Prometheus, Grafana | 21% and 28% of postings | Same, or managed |
| Drift | Evidently 0.7.23 | Most current of the open-source options | Same |

### Namespaces

Decided 29 December 2026. Two rules: each platform tool keeps the namespace its own install uses, and what we own gets a name we choose, split by owner.

| Namespace | What lives there | Basis |
|---|---|---|
| `argocd` | Argo CD | Tool default; its permissions reference this name |
| `kubeflow` | Kubeflow Pipelines and the pods of pipeline runs | Fixed in the 2.18.3 install files |
| `kserve` | KServe's controller only, not our models | What KServe's install docs use |
| `cert-manager` | cert-manager, which KServe needs for webhook certificates | Tool default |
| `envoy-gateway-system` | Envoy Gateway's controller, the shared gateway `platform-gateway` and its Envoy proxy | Fixed in Envoy Gateway's install file; the gateway is here because this namespace exists before any tool does |
| `mlflow` | MLflow server | What MLflow's Helm guide uses |
| `monitoring` | Prometheus, Grafana, alert rules | Common convention, not a tool default |
| `external-secrets` | External Secrets Operator | What its install guide uses |
| `storage` | The shared SeaweedFS and PostgreSQL | Our choice: shared data services with one owner |
| `dawnline` | Our own workloads: the served model, the drift job, anything else we write | Our choice: the "team" namespace |

`kube-system` and `local-path-storage` come with kind and are left alone. `default` stays empty, as the Kubernetes docs advise for production clusters.

What follows from this:
- Services are reached across namespaces as `name.namespace`. The shared store's S3 address is `seaweedfs-all-in-one.storage:8333`; the name is the one its chart gives the service.
- Secrets do not cross namespaces, so the object-store credentials are needed in `kubeflow`, `mlflow` and `dawnline`. External Secrets creates each tool's keys once in `storage` and copies them into the tool's namespace when the tool is pointed at the store. Built for `kubeflow` on 1 January 2027. Built for `mlflow` on 2 January 2027, together with the copy of its database address.
- One Argo CD application per tool, each deploying into that tool's namespace and matching a folder under `deploy/`. Not one per namespace: `storage` holds two tools, Kubeflow Pipelines installs in two steps, and cluster-wide objects such as the gateway class belong to no namespace. Argo CD's docs prescribe no pattern, so this is our choice.
- Quotas, network rules and permissions attach to namespaces, so this split is what can be isolated later.

To confirm when each tool is installed: that the KServe controller lands in `kserve`, and that standalone Kubeflow runs pipelines in `kubeflow` (seen on the cluster, not stated in its docs). KServe's Standard mode asks for a network controller; on 30 December 2026 we chose Gateway API with Envoy Gateway (see section 5), which is why `envoy-gateway-system` is in the table. For one person on a laptop this is more separation than strictly needed; it is kept because the tools bring their own namespaces anyway and the project is meant to look like a real platform.

### Repository layout

Decided 29 December 2026. No single standard covers a whole MLOps repo, so each part follows the convention for its own kind.

```
dawnline/
├── .github/workflows/        CI pipelines
├── docs/                     plan, architecture, decision records
├── notebooks/                exploration only, numbered
├── src/dawnline/             all Python logic
│   ├── config.py             settings read from environment variables
│   ├── data/                 fetch and validate
│   ├── features/
│   ├── training/
│   ├── forecasting/
│   └── monitoring/
├── tests/                    mirrors src/dawnline/
├── pipelines/                Kubeflow pipeline definitions (thin)
├── docker/                   one Dockerfile per image
├── infra/
│   └── terraform/            storage/ the data volume, cluster/ the kind cluster, bootstrap/ the storage class and Argo CD
├── deploy/                   everything Argo CD reads
│   ├── apps/                 one Argo CD application per tool
│   ├── platform/             tools: one folder each, named after the tool
│   └── serving/              our model's serving config
├── loadtest/                 k6 scripts
├── scripts/                  Bash helpers
└── data/                     local data, ignored by Git
```

| Part | Convention it follows |
|---|---|
| `src/dawnline/` | Python src layout (Python Packaging guide) |
| `tests/` beside `src/` | pytest good practices: tests outside application code |
| `notebooks/`, `data/` | Cookiecutter Data Science: numbered notebooks, data kept out of Git, raw data never edited |
| `.github/workflows/` | Required by GitHub Actions |
| `infra/terraform/` | One folder per state file, each with the file names of HashiCorp's style guide: `terraform.tf`, `providers.tf`, `main.tf`, `variables.tf`, `outputs.tf` |
| Inside `deploy/` | Kustomize: a `kustomization.yaml` per folder, base and overlays once there is more than one environment |
| `deploy/apps/` | Argo CD app of apps: one Application file per tool, read by a root application |

The top-level names `infra/`, `deploy/`, `pipelines/`, `docker/`, `loadtest/` and `scripts/` are common in practice but our choice.

Rules:
- Logic lives in `src/`; `pipelines/` only wires steps together, so the code can be unit tested without a cluster.
- `infra/` creates the cluster; `deploy/` is what runs on it, and is the only folder Argo CD reads.
- Folders under `deploy/platform/` are named after the tool, for example `kserve/`, `seaweedfs/`, `postgresql/`. Each deploys into the namespace the table above gives for that tool, and has one Argo CD application in `deploy/apps/`.
- A folder is created when its first file arrives. No empty placeholders.
- Notebooks are committed without their outputs; the `nbstripout` commit hook removes them. The charts in the first notebook came to 511 KB, over the 500 KB limit on committed files, and they change on every run. What a notebook found is written in its text cells and in this plan.

One departure from convention: Argo CD's best practices recommend a separate Git repository for Kubernetes config. Everything stays in one repo here because it is easier to follow and to show for a one-person project; a team would move `deploy/` to its own repo.

## 5. Decisions and their reasons

Each becomes a short decision record in the repo. These are good interview material.

- **No MinIO.** Its community edition was archived in April 2026. SeaweedFS is used instead.
- **One shared object store, not one per tool.** Decided 29 December 2026. Kubeflow Pipelines ships its own SeaweedFS (4.54 in 2.18.3), but we install one SeaweedFS ourselves and point Kubeflow and MLflow at it, with separate buckets (`kfp-artifacts`, `mlflow`, `data`). Reasons: it is how a cloud setup looks, where every tool uses the same S3 service; our data does not disappear when Kubeflow is reinstalled; and moving to a cloud is an endpoint and credentials change. Until Phase 2, the copy bundled with Kubeflow is used as it is; the steps and what has to change are listed under Phase 2.
- **No LocalStack.** Since March 2026 it needs an account and token. We don't emulate AWS; we use open standards (S3 API, Kubernetes) that every cloud offers.
- **No Spark.** A half-year of data for all regions is 47 MB. pandas is enough, and saying why is a better answer than using Spark for show.
- **CI runs the same two commands as the laptop, in two jobs.** Decided 31 December 2026. `.github/workflows/ci.yml` runs `uv run pre-commit run --all-files` (job `lint`) and `uv run pytest` (job `test`) on Ubuntu 24.04, for every pull request and every push to `master`. Three ways to run the hooks were compared: the `pre-commit/action` (its own README says it is in maintenance only and points to pre-commit.ci); the pre-commit.ci service (free for public repos and able to push fixes to a pull request, but a second service to connect the repo to); and running the command ourselves, which was chosen because it adds nothing to depend on and CI cannot disagree with the laptop. Two jobs, not one, so a pull request shows which of the two failed and both always run. Both jobs install the same packages, so they share one uv cache; a job that installed less could save a smaller cache under the same key first. Each action is pinned to a commit id (checkout 7.0.1, setup-uv 10.4.2), as GitHub's secure-use guide and uv's own guide do, because a tag can be moved to other code. The cost: pins do not update by themselves. Production would add Dependabot for that. uv is pinned to 0.14.0, the release the README names. The token is read-only and is not left in the checkout. The push to `master` is checked as well because a cache saved by a pull request can only be read by that pull request, while one saved on `master` can be read by all of them. Linux only: the laptop covers Windows, and another system is a `matrix` line when wanted. The hook environments are cached in the `lint` job, keyed on `.pre-commit-config.yaml`, because building gitleaks took 4 minutes on the laptop (see the next decision). Not done: `require-checksums` for the uv download, because setup-uv 10.4.2 has checksums built in only up to uv 0.13.12; shellcheck for `scripts/`; the image and pipeline jobs, which wait for Phase 3. First runs, 31 December 2026, on pull request 7 and then on `master`: all 100 tests pass on Linux; `lint` took 42 and 54 seconds, `test` 59 and 49 seconds, both with no cache. Building the hook environments took about 30 seconds there, against 4 minutes on the laptop, so the hook cache saves less than expected. Four caches were saved, two readable only by pull request 7 and two on `master`. Pull request 8 restored the `master` caches: its lint job took 13 seconds against 42, so the hook cache saves about 30 seconds and stays. The run after a merge repeats the pull request's run and is kept: GitHub's starter workflows use the same two triggers, it tests `master` as it really is after the merge, it saves the caches, and image builds will hang on it in Phase 3. A merge queue is how larger teams test once, on the exact merged result; GitHub's docs offer it for public repos owned by an organization, and this repo is on a personal account.
- **Secrets are scanned with gitleaks, at commit time and across the history in CI.** Decided 31 December 2026. Four scanners were compared. TruffleHog's hook reports only secrets it has verified against the provider, so it is slower, needs the network at every commit, and cannot know a key from a provider it has no detector for. detect-secrets needs a baseline file kept up to date, and its last release is from May 2024. Betterleaks is the newer tool by the author of gitleaks and reads the same configuration, but its version 2 came out in December 2026 and its hook runs through `bash`. gitleaks 8.30.1 (March 2026) is the common default and its hook calls the program directly, so it was chosen; moving to Betterleaks later is a change of two lines. All of these hooks read only what is staged, so `pre-commit run --all-files` in CI checks nothing with them. A second copy of the hook, `gitleaks-history`, reads every commit and runs only in CI, where the checkout fetches the whole history: a secret that was committed and then removed is still in the history. Proved in a scratch clone with two made-up keys: the hook stopped the staged file; after the file was committed and removed, the ordinary run passed and the history scan failed, naming the commit. The real history (27 commits) is clean. What it costs: the first install downloads Go and builds gitleaks, 4 minutes on the laptop, once. What it cannot do: in a public repo a secret that reaches GitHub is already exposed, so the CI scan says when to replace a key, it does not prevent the leak. Prevention is the hook and push protection. Later stages, each added when there is something to scan: manifest and Terraform checks (Phase 2), image scanning (Phase 3), image signing and a list of contents (Phase 4, optional).
- **Terraform creates the data volume, the cluster, the storage class and Argo CD, from three folders with separate state.** Decided 31 December 2026. `infra/terraform/storage` creates the `dawnline-data` volume with the `kreuzwerker/docker` provider 4.7.0. It has a state of its own so that destroying the cluster cannot touch the data, the way a cloud setup keeps buckets and disks apart from the cluster, and `prevent_destroy` makes Terraform refuse to delete it. The cluster folder reads the volume's folder from that state (`terraform_remote_state`), so no Docker path is written down. A volume that exists but is not in the state is imported by the script. `infra/terraform/cluster` creates the kind cluster with the `tehcyx/kind` provider 0.13.0, which has kind v0.33.0 built in, so the kind command-line tool is no longer needed. `infra/terraform/bootstrap` creates the `retained` storage class with the Kubernetes provider 3.6.0 and installs Argo CD 3.6.7 from its Helm chart 10.21.2 with the Helm provider 3.3.0, so Helm is not installed either. The storage class is in Terraform and not an Argo CD application because it only works together with the mount the cluster folder gives every worker, and its driver ships inside the kind node image. Practice is mixed and follows who installs the storage driver: AWS's EKS Blueprints for Terraform and Cloud Posse create storage classes with Terraform; the GitOps Bridge pattern has Terraform stop at Argo CD and installs add-ons from Git, where a driver's chart can create its classes; managed clusters and kind ship a default class with the cluster. Options compared: one folder for both (the second provider needs the cluster's address before the cluster exists, and HashiCorp's guidance is separate applies with separate state); Terraform calling the kind command line (nothing useful is kept in state); and Argo CD from its plain install file through Kustomize (Argo CD's own method; its docs call the chart community maintained, and the chart is used here for this phase's learning goal about what a chart renders to). `scripts/cluster.sh` stays the entry point: `create` and `delete` call Terraform, while `stop`, `start` and `info` are unchanged because Terraform has no stop. `delete` removes the storage class and Argo CD from the state without uninstalling them, since they go with the cluster, and never touches the storage folder. State is one local file per folder, ignored by Git; the cluster's one holds the cluster's admin key. In a cloud: a remote backend with locking, and the cluster folder replaced by that cloud's module. Dex and notifications are switched off in the chart. The cluster has two workers since 31 December 2026 (`worker_count`), to practise draining a node and spreading replicas; both are containers on one machine, so it is not protection against that machine failing. Every worker mounts the data volume, so a claim finds its data whichever worker its pod is placed on. Three things found by testing: the chart is pulled from its OCI registry, because with the https repository Helm also reads the machine's own repository list and stopped on a stale entry; the provider is given the kubeconfig path, because otherwise it writes a second admin kubeconfig into the folder; and when `KUBECONFIG` is set the script passes that file to both folders, because the Helm provider does not read the variable. Measured on the test laptop with a separately named cluster, before the volume and the storage class moved into Terraform: cluster 45 seconds, Argo CD 88 seconds, the whole `create` 147 seconds, `delete` 7 seconds; a second `terraform plan` reports no changes; Argo CD idle uses about 150 MB across its five containers. The volume folder was tried on a throwaway volume: an existing volume imports with no changes, destroy is refused, and a volume removed by hand is created again. The project's own cluster was then rebuilt with all three folders: the old cluster was deleted, the existing volume was imported with its 220 MB of data intact, and `create` gave three nodes, the `retained` class and Argo CD running; a `terraform plan` afterwards reports no changes in any folder. Not tested: macOS and Linux, a Terraform newer than 1.14.4, and rootless Docker.
- **Argo CD manages the tools as an app of apps, one tool at a time.** Decided 31 December 2026. Terraform creates one application, `root`, with the `argocd-apps` chart 2.0.10; it reads `deploy/apps/`, where each tool is one Application file pointing at its folder under `deploy/platform/`. cert-manager is the first. Options compared: plain Applications applied by hand or script (nothing creates them on a rebuild); an ApplicationSet that generates one application per folder; and app of apps. Argo CD's bootstrapping guide recommends ApplicationSets and calls app of apps an alternative for admins only, so this departs from it, for three reasons. Our tools differ (namespaces, server-side apply for large CRDs, two-step installs), and an ApplicationSet gives every application one template. Order between tools matters, and app of apps orders with sync waves, which are stable, once the Application health check that Argo CD removed in 1.8 is turned back on (its health docs); the ApplicationSet equivalent, progressive syncs, is beta since 3.3 and off by default. And there is one cluster, while ApplicationSets pay off with many clusters or many like applications. An ApplicationSet may fit later for served models. Admin-only is fine here: one maintainer, and `master` only changes through a pull request. A chart of its own creates the root application, not the `extraObjects` value of the Argo CD chart, because Helm checks every object against the cluster before installing and the Application type does not exist until Argo CD is installed. The repository and revision are Terraform variables (`repo_url`, `repo_revision`, default `master`). The root application patches them into every child, so a feature branch or a fork is deployed as a whole. The applications belong to a project of their own, `platform`, created by the same chart: Argo CD's `default` project allows any repository and any cluster, and its docs recommend dedicated projects. `platform` allows only this repository and this cluster, but every kind of object in any namespace, because the tools bring their own namespaces, CRDs and cluster roles. A tighter project is planned for the model's serving config, which a pipeline will commit to: it should be able to change served models and nothing else. The `default` project is left as it is, unused. Sync is automatic with prune and self-heal, and each application carries the deletion finalizer, so removing a file from `deploy/apps/` uninstalls the tool. Argo CD reads GitHub every 2 to 3 minutes (`timeout.reconciliation` 120 seconds plus up to 60 of jitter); there is no webhook because the laptop accepts no inbound connections. `scripts/networking.sh install` no longer installs cert-manager: it waits until the application is Healthy. Its `uninstall` leaves cert-manager. Checked without a cluster: the folder builds with Kustomize and the patch replaces both fields. Run on the project's cluster from the feature branch: `root` and `cert-manager` are Synced and Healthy in the project `platform`, all 47 of cert-manager's objects are in sync, so Argo CD's Kustomize 5.8.3 builds the folder and the certificate data cert-manager writes into its own webhooks does not show as a difference; `terraform plan` reports no changes. Still to do: the self-heal experiment. **Envoy Gateway followed on 1 January 2027**, as one application for both of its steps. A parent `kustomization.yaml` joins `controller/` and `gateway/`, and the three gateway objects carry `argocd.argoproj.io/sync-wave: "1"`, so Argo CD applies the controller, waits until it is healthy, and then applies the gateway. Waves inside one application need no extra setting; the Application health check is only needed for order between applications, which comes with KServe. The application sets the two sync options from Envoy Gateway's own Argo CD guide. `ServerSideApply=true`, because three CRDs exceed the 262144-byte annotation limit of a normal apply. And `CreateNamespace=true`, because the install file marks seven objects as Helm pre-install hooks (the certificate job, its permissions and a webhook); Argo CD treats those as PreSync hooks and runs them before the file's own Namespace object, which `kubectl apply` never did. Options compared: the install file through Kustomize as before (kept: one way of installing for every tool); Envoy Gateway's Helm chart as the Argo CD source, which is what its guide shows; and removing the hook annotations with a patch, rejected because the job deletes itself after 30 seconds and Argo CD would recreate it forever. `scripts/networking.sh` no longer installs or uninstalls anything: `install` became `wait`, which returns when both applications are Synced and Healthy and the gateway is Programmed. Removing a tool is removing its file from `deploy/apps/`. Checked without a cluster: both folders build, 44 objects, three of them in wave 1. Run on the project's cluster from the feature branch: all seven hooks succeeded in the PreSync phase, the application is Synced and Healthy with no object out of sync, the gateway is Programmed, and `scripts/networking.sh wait` returned. **KServe followed on 1 January 2027**, the first tool that depends on other applications. Its application carries `argocd.argoproj.io/sync-wave: "1"`, so the root application creates it only when cert-manager and Envoy Gateway, both in wave 0, are healthy. For that, Terraform restores the Application health check in `argocd-cm` through the Argo CD chart's values, with the script from Argo CD's health documentation. Options compared for order between applications: sync waves with the health check (chosen: stable, and it keeps the rule that a tool does not start before the layer it needs); no order and a retry until the tool settles (fewer parts, but KServe's controller then starts without its certificate and the order is invisible); and ApplicationSet progressive syncs (beta, off by default). Inside the application the 15 model servers are in wave 1, after the controller, as with Envoy Gateway. It sets `ServerSideApply=true` (the InferenceService CRD is 639 KB) and `retry` with a limit of 5, because the controller's webhook can refuse connections for a few seconds after the controller reports ready and Argo CD does not repeat a failed automated sync of the same commit. KServe's release files have no Helm hooks, and the namespace is an object in the folder, so `CreateNamespace` is not needed. `scripts/kserve.sh` keeps `wait` and `status`; `install` and `uninstall` are gone, and so is its own check of the networking layer, which the wave order replaces. One thing the removed `uninstall` did is now a manual step: served models must be deleted before KServe is removed, while its controller still runs to release them. Checked without a cluster: the folder builds to 81 objects, 15 in wave 1, and Terraform validates. Run on the project's cluster from the feature branch: `kserve` synced on the first attempt with no retry, all 81 objects are in sync, the controller and the 15 model servers are in place, and `scripts/kserve.sh wait` returned. Not shown yet: the hold-back itself, because cert-manager and Envoy Gateway were already healthy when `kserve` was added. The rebuild at the end of Phase 2 shows it. **Kubeflow Pipelines is next, and its files cannot be used as they are.** Its two folders point at Kubeflow's Git repository, which Kustomize downloads once per folder. Measured inside Argo CD's repo server on 1 January 2027: one download takes 36 seconds, over Kustomize's default limit of 27 seconds, and the whole build takes 88 seconds against Argo CD's limits of 90 seconds for a build and 60 seconds for the request that waits for it. The same download takes 7 seconds from the laptop itself, which is why the old script never met the limit. **Decided 1 January 2027: a copy of Kubeflow's built files is stored in this repository**, in `deploy/platform/kubeflow-pipelines/upstream/` (two files, about 1 MB), with the storage-class patch beside it. Argo CD reads only this repository, as for every other tool. This was the second attempt. The first had Argo CD read Kubeflow's repository directly, as an application with two sources and a shallow clone, because that is Kubeflow's official method and an upgrade is one tag. It failed on the cluster: Kubeflow's own Kustomize files point three times at the Argo Workflows repository, and Kustomize downloads each with a limit of 27 seconds that can only be raised in Kubeflow's file (Kubeflow raised one of the three to 60). From inside the cluster that download took 6 seconds on one try, 26 on another and over 27 inside Argo CD, so the build failed or passed by chance, and it also ran past Argo CD's 60-second request limit. The same flaw rules out the third option, raising our own limits, because they do not reach Kubeflow's file. A Helm chart was ruled out earlier: Kubeflow Pipelines has none that is finished (its own Helm folder says "TODO Experimental", and the chart in kubeflow/manifests calls itself a draft). Storing built upstream files is an established practice; Kubeflow's own manifests repository keeps a synchronised copy of the Pipelines files under `applications/pipeline/upstream`. The cost: an upgrade is two commands, written at the top of the folder's `kustomization.yaml`, and a large generated diff. The rule that keeps it free of conflicts: the stored files are never edited, and every change of ours is a patch next to them. The large-file hook skips that folder, since the Argo Workflows CRDs alone are 905 KB. Server-side apply is not set: the largest CRD is 209,825 bytes as JSON, under the 262,144-byte limit. `scripts/kubeflow-pipelines.sh` keeps `wait`, `status` and `ui`. Its removed `uninstall` also deleted two things Argo CD does not: the webhook `cache-webhook-kubeflow`, which Kubeflow registers itself, and the `Released` volume records that the `retained` class leaves behind. Checked without a cluster: the folder builds to 94 objects with both volume claims on the `retained` class, and Terraform is back to what it was for KServe. Run on the project's cluster from the feature branch: the application is Synced and Healthy with all 94 objects in sync, 14 deployments are ready, both volume claims are bound on the `retained` class to the folders that held the earlier data, and `scripts/kubeflow-pipelines.sh wait` returned. All five applications are now Synced and Healthy, with about 5.8 GB in use across the three nodes. One side effect: Kubeflow's files add a resource type `applications.app.k8s.io`, so `kubectl get applications` no longer lists Argo CD's. The scripts already used the full name `applications.argoproj.io`; the README now does too.
- **A tool that has a Helm chart is installed from the chart's own repository.** Decided 1 January 2027, with External Secrets as the first. The application names the chart and its version. When a tool needs settings, they go in `deploy/platform/<tool>/values.yaml` and the application reads that file as a second source (Argo CD's multiple sources). A tool that runs on the chart's defaults has no folder. The other way, Helm inside Kustomize, was not taken: Argo CD needs the flag `--enable-helm` set for every Kustomize application, and the chart is downloaded again on each build. Two things follow in `infra/terraform/bootstrap`:
  - The project `platform` now allows a list of chart repositories besides this repository. A chart from a new repository is added to that list first.
  - The root application patched the repository and revision of every application. It now reads the label `this-repo-source` to know where this repository appears: no label means the only source, `first-of-several` means the first of several sources (a chart with our values), `none` means it is not used. Checked by building `deploy/apps` with both rules and one made-up application of each shape.
  - Not yet shown on the cluster: that Argo CD downloads a chart from inside the cluster in time. Kubeflow's files did not (above). A chart is one small file, not a Git repository, so it is expected to work. If it does not, the fallback is the one used for Kubeflow: the chart's output stored in the repo.
- **Passwords and keys are created in the cluster by External Secrets Operator, not stored in Git.** Decided 1 January 2027. The first use is the shared SeaweedFS: its keys are generated once and copied into the namespaces that need them. Options compared:
  - Sealed Secrets 0.41.2 encrypts a secret for one cluster's key. A rebuilt cluster, or a stranger's, has another key and cannot read it.
  - SOPS 3.13.3 needs a shared key and an Argo CD plugin; Argo CD's docs caution against secrets injected while it builds manifests.
  - Terraform could generate the keys, but they would sit in its state, and Terraform would write into namespaces Argo CD owns.
  - The keys Kubeflow ships are in a public repo.
  - External Secrets is one more tool on the cluster (three deployments), and that is the cost. In a cloud only its store changes, to the cloud's secret manager.
  - Version: External Secrets supports only its newest version, and tests 3.0 on Kubernetes 1.37 only; this cluster runs 1.36. Its chart asks for 1.30 or newer. Server-side apply is required, because its CRDs are over the annotation limit.
  - Result on the cluster, 1 January 2027: `external-secrets` Synced and Healthy on the first sync, three pods running. Argo CD downloaded the chart from inside the cluster without trouble.
- **The shared SeaweedFS is installed from its official Helm chart, as one pod.** Decided 1 January 2027. Chart 4.60.0 in its all-in-one mode: master, volume server, filer and S3 gateway in one pod, which is what Kubeflow's bundled copy runs too. The chart's default is a cluster of separate pods, and the SeaweedFS operator manages several such clusters; both are more than one laptop needs. Plain manifests of our own would be about 100 lines, but we would maintain what the chart already does. What was set, and why:
  - Data is on a volume claim of the `retained` class (10 GiB asked for; the class does not enforce a size), so the files survive a rebuild.
  - S3 requests need keys, and External Secrets generates them once, not every hour, because SeaweedFS reads its keys only when it starts. On a rebuilt cluster the keys are new; the files are the old ones. Who gets which keys changed the same day: see "Each tool has its own keys" below.
  - The chart's own two users are not used. For a user that is given no Secret the chart makes up random keys each time it is rendered, and Argo CD renders it on every sync.
  - The three buckets are created by the chart's own job, which Argo CD runs after each sync; it skips buckets that exist.
  - The chart's cluster-wide role is switched off. It lets a service account create and delete pods in every namespace, for a migration of the clustered mode, and the all-in-one pod does not use that account.
  - The application reads two sources: the chart, and `deploy/platform/seaweedfs/`, which holds the chart's settings and the External Secrets objects. Those are in sync waves -2 and -1, before the chart's objects, and the application is in wave 1, after `external-secrets`.
  - Known and accepted: the chart also creates a Secret for its SFTP server, which is off, with random passwords on every sync. No setting removes it, and nothing reads it.
  - Checked before the cluster test: the chart rendered with our settings by the Helm program inside Argo CD's repo-server pod (Helm is not a tool this project asks for), giving 8 objects; the two External Secrets objects accepted by the cluster in a dry run.
  - Not built in that step: the copy of the keys into other namespaces, and moving Kubeflow Pipelines to this store. Both followed the same day, below.
  - Result on the cluster, 1 January 2027: `seaweedfs` Synced and Healthy on the first sync with no retry. The two pre-sync Secrets and the bucket job succeeded, the three buckets are listed, the claim is Bound on `retained` with its folder on the data volume, and the Secret holds four keys of 40 characters. An S3 request without keys is refused with 403. All seven applications are Synced and Healthy, with about 6.5 GB in use across the three nodes. Not shown yet: an S3 request made with the keys, and a rebuild from an empty cluster.
- **Each tool has its own keys for the store, limited to its own bucket.** Decided 1 January 2027, replacing the chart's two users that could each reach every bucket. It is how a cloud does it, one role per service, and it is what separate buckets are for. How it is built, in `deploy/platform/seaweedfs/`:
  - For each tool, External Secrets generates one key pair once, into a Secret `s3-keys-<tool>` in `storage`.
  - A second ExternalSecret builds the file SeaweedFS reads its users from, out of those Secrets. Each user's actions carry the bucket's name, for example `Write:kfp-artifacts`, which is SeaweedFS's way to limit an action to one bucket.
  - SeaweedFS reads that file only when it starts, and the all-in-one pod has no reloader. So a pod annotation in the chart's settings lists the users, and changing it with a new user restarts the pod.
  - A cluster-wide store, `storage-secrets`, lets External Secrets read from `storage` on behalf of other namespaces. It reads through a service account that may `get` only the Secrets named in its Role, and only the namespaces named in the store may use it. A new tool is added in both lists.
  - The tool's own folder holds one ExternalSecret that copies its keys.
  - The option not taken, one shared read-write pair, needs none of this, but any tool could read or delete another's files.
  - A detail that will come back: the cluster adds three default fields to every entry of an ExternalSecret's lists, and Argo CD reports fields added inside a list as a difference. They are written out in Git.
- **Kubeflow Pipelines uses the shared store.** Done 1 January 2027, with patches in `deploy/platform/kubeflow-pipelines/`; the stored upstream files are untouched. The SeaweedFS that Kubeflow ships and its Secret with public demo keys are removed. Four parts are pointed at `seaweedfs-all-in-one.storage:8333` and the bucket `kfp-artifacts`:
  - the API server, through `OBJECTSTORECONFIG_HOST` and `_PORT`, and the bucket name in `pipeline-install-config`;
  - pipeline steps, through `kfp-launcher`: the root `s3://kfp-artifacts/v2/artifacts` and an `s3` provider entry, as Kubeflow's object-store guide shows;
  - Argo Workflows, through `artifactRepository`, which is one block of text and is replaced whole; an upgrade of the upstream files has to be compared with it again;
  - the UI, which has two sets of settings: `MINIO_*` for the step logs Argo saved, and `AWS_*` for files at an `s3://` address. It only fetches from an `s3://` address whose host, port and scheme equal its `AWS_*` settings (read in its source, `frontend/server/handlers/artifacts.ts`). This answers the open question below.
  - `kubeflow-pipelines` is now in sync wave 2, after `seaweedfs`. Argo CD creates the applications in three rounds, and Kubeflow also waits for KServe, which it does not need; that costs a few minutes on a new cluster and keeps the order simple.
  - Run history is not migrated and not reset. Runs made before the switch stay listed, and their files stay in the old store's folder on the data volume, which nothing reads any more. To start clean, that folder and Kubeflow's database folder are removed by hand while the cluster is stopped.
  - Result on the cluster, 2 January 2027: a tutorial pipeline ran, and its step outputs (`v2`) and step logs (`private-artifacts`) are in `kfp-artifacts`. Kubeflow's old store is gone from `kubeflow`.
- **PostgreSQL runs as one pod from the official image, not under an operator.** Decided 2 January 2027, replacing the choice of CloudNativePG made the day before. Three options were compared.
  - CloudNativePG 1.31.0 is the usual way to run PostgreSQL on Kubernetes. But when it sets up a database and finds a data folder already there, it renames the folder and starts an empty database (`EnsureTargetDirectoriesDoNotExist` in its `pkg/management/postgres/initdb.go`). That is on purpose: its way back from a lost cluster is a backup in object storage and a restore. Here a cluster rebuild is routine, and MLflow would lose its experiments and registered models at each one while their files stayed in SeaweedFS.
  - CloudNativePG with its backup plugin (Barman Cloud 0.16.0) writing to SeaweedFS is what production does. It adds the plugin, a backup schedule and a restore done by hand after every rebuild, for one small database on one laptop.
  - Chosen: a StatefulSet with the official image, `postgres:18.7`, in `deploy/platform/postgresql/`. The image skips its setup when the folder already holds a database, so the data comes back after a rebuild. What an operator adds, failover and backups, needs more than one laptop, and in a cloud this database is replaced by a managed one anyway.
  - The cost is one script we own, `ensure-roles.sh`. After a rebuild the data folder holds the old passwords while External Secrets has generated new ones. So each time the pod starts, the script creates a role for every tool that does not have one yet, with a database of its own, and sets every password from its Secret. It can do that without knowing the old password because the image lets connections from inside the container in without one.
  - Each tool's Secret in `storage` holds its password and the whole connection address, so the tool is handed one value.
  - A limit: the image keeps its data in a folder named after the major version. PostgreSQL 19 will not read the folder of 18; the data has to be moved with `pg_upgrade` first.
  - Result on the cluster, 2 January 2027: healthy on the first sync with no restart, and MLflow's role logged in over the network with its generated password. Not tested yet: a rebuild with an existing data folder.
- **MLflow runs in the cluster from its own Helm chart.** Decided 2 January 2027. The chart is published by the MLflow project in a container registry, `ghcr.io/mlflow/charts`, and its version is MLflow's version, 3.19.0. Argo CD names such a chart without `oci://`.
  - Records (runs, metrics, the model registry) go to the database `mlflow` in the shared PostgreSQL. The chart reads the connection address from a Secret, which External Secrets copies from `storage`.
  - Files go to the bucket `mlflow` in the shared SeaweedFS, through the server (`artifactsDestination`). A client uploads to MLflow and needs no storage keys, so the laptop and later the pipeline steps are set up with one address only. The other way, clients writing to the bucket themselves, is faster for very large files and would put the keys on every client.
  - MLflow has its own S3 user, limited to its bucket, like Kubeflow.
  - Two workers, not the chart's four: each is a whole copy of the server in memory, and one person uses it.
  - The image is the chart's default, `ghcr.io/mlflow/mlflow:v3.19.0-full`, which includes the PostgreSQL and S3 clients (read in MLflow's `docker/Dockerfile.full`).
  - No login in front of MLflow. It is reached only through a port-forward until the dashboards step puts it behind the shared gateway.
  - The runs recorded on the laptop in Phase 1 (`mlflow.db`) are not migrated. Running the final training against the cluster's MLflow and registering the model again re-creates `demand-ISNE`.
  - `mlflow` is in sync wave 2 with `kubeflow-pipelines`, after `postgresql` and `seaweedfs`.
  - A known gap: adding an S3 user changes SeaweedFS's user list and restarts its pod in the same sync. If the pod restarts before External Secrets has rewritten the list, the new user is refused until the pod is restarted once more.
  - Result on the cluster, 2 January 2027: `mlflow` Synced and Healthy on the first sync, with the chart taken from the container registry. A training run sent from the laptop is recorded, its model files are in the bucket `mlflow`, and `demand-ISNE` version 1 is registered again with the alias `champion`. The gap above did not occur. The three node containers use about 8.1 GB of memory together, up from 6.5 GB before PostgreSQL and MLflow.
- **Kubeflow Pipelines keeps its records in the shared PostgreSQL, not in its own MySQL.** Decided and built 2 January 2027. Three options were compared.
  - Leaving MySQL where it was keeps two database engines, and Kubeflow's ran as `root` with an empty password.
  - Moving the MySQL pod into `storage` would make a second engine ours to maintain and gain only a tidier namespace.
  - Chosen: Kubeflow 2.18.3 ships an install variant for PostgreSQL, `platform-agnostic-postgresql`. It points the API server, the cache server and ML Metadata at three databases (`mlpipeline`, `cachedb`, `mlmdpostgres`) with one user. One engine then holds every tool's records, which in a cloud is one managed database.
  - The stored upstream file is now a build of that variant, `upstream/platform-agnostic-postgresql.yaml`. Patches remove the PostgreSQL pod it bundles, its Secret with a public password and a leftover MySQL Secret, and set the address to `postgresql.storage`.
  - Kubeflow's role may create databases, and none is made for it. All three parts run `CREATE DATABASE` when they start. The API server and the cache server accept only "already exists" as an answer and stop on "permission denied" (`client_manager.go` of each, version 2.18.3); Kubeflow's own code notes a restricted user as work still to do. The right lets the role create databases of its own, not read another tool's tables. `ensure-roles.sh` reads the role's name from `CREATEDB_ROLES`.
  - The connection is not encrypted, and that is written out: `postgresExtraParams` is `{"sslmode":"disable"}`. The variant leaves the setting empty on purpose and Kubeflow then refuses to connect. The shared PostgreSQL offers no encryption and the connection stays inside the cluster; a managed database in a cloud would use `verify-full`.
  - Kubeflow's Secret keeps the name `postgres-secret`, copied from `storage` like the storage keys.
  - Run history is reset: MySQL's data is not migrated. The folders of Kubeflow's old MySQL and old SeaweedFS on the data volume are both unused and can be removed by hand.
  - On a cluster that is already running, the three applications change at the same time, so Kubeflow's pods may restart a few times until PostgreSQL has the new role. On a new cluster the sync waves order them.
  - Result on the cluster, 2 January 2027: all nine applications Synced and Healthy. Kubeflow created its three databases, owned by `kubeflow`; a tutorial pipeline ran and is recorded in `mlpipeline`. MySQL, its volume claim and its Secret are gone from `kubeflow`. Kubeflow's pods restarted one to three times during the switch, as expected on a running cluster. The three node containers use about 8.4 GB of memory together.
  - Not verified: how well-used the PostgreSQL variant is compared with MySQL, Kubeflow's default.
- **Dashboards are opened through the shared gateway by name.** Built 2 January 2027 for `argocd.localhost`, `kubeflow.localhost` and `mlflow.localhost`. Each is one `HTTPRoute` in the tool's own folder, attached to `platform-gateway`. What each needed:
  - Every route switches the request timeout off (`timeouts.request: 0s`). Envoy ends a request after 15 seconds by default (Envoy Gateway's "HTTP Timeouts" task). That would cut Argo CD's screen, which keeps one request open to receive changes, the log of a running pipeline step, and the upload of a large model.
  - MLflow answers only requests addressed to a name on its list, and the default list has `localhost`, private addresses and names ending in `.svc.cluster.local`. `allowed_hosts` now adds `mlflow.localhost` and keeps `localhost` and the cluster names; `cors_allowed_origins` lets the screen at that name make changes. Checked by running MLflow's own functions with these values.
  - A consequence for Phase 3: inside the cluster MLflow refuses the short name `mlflow-mlflow.mlflow:5000`, with or without our setting. Pipeline steps have to use `mlflow-mlflow.mlflow.svc.cluster.local:5000`.
  - Argo CD serves plain HTTP (`server.insecure`, set in `infra/terraform/bootstrap`), which Argo CD's guide to the Gateway API gives for a gateway that ends TLS itself. By default it serves HTTPS with a certificate it signs itself, which the gateway would refuse. The other way, a `BackendTLSPolicy` that makes the gateway trust that certificate, keeps the hop encrypted and is what to revisit when the gateway gets HTTPS.
  - Argo CD's route is its own small application, `argocd-route`. Argo CD is installed by Terraform before the gateway's resource types exist, so the route cannot be part of that install.
  - Kubeflow Pipelines needed nothing besides the route.
  - The routes write out the fields the cluster adds by default (`group`, `kind`, `weight`, `matches`), so Argo CD sees no difference from Git.
  - The `ui` commands of the tools' scripts stay. They need no gateway, and `localhost` resolves on every system, which a name ending in `.localhost` is only known to do in browsers and on Windows 11.
  - Result on the cluster, 2 January 2027: all ten applications Synced and Healthy; the three routes accepted by the gateway with their backends resolved; each name answers 200 through the gateway and a name with no route answers 404; all three dashboards opened in the browser. Argo CD's server and MLflow each restarted once to take their new setting. Memory about 9.0 GB of 15.36 GB.
  - Not tested: the upload of a large model through the gateway, and a request held open longer than Envoy's idle limit of 5 minutes.
  - Not built: HTTPS on the gateway, and a route for the `argocd` command-line tool, which speaks gRPC.
- **No feature store at first.** Features here are time lags and weather, computed in one place. Feast 0.69 is a stretch goal, added only if a real need appears.
- **Kubeflow over Airflow.** They were close in postings (29% and 24%). Kubeflow is ML-specific and Kubernetes-native. Airflow 3.4.1 is the fallback if Kubeflow is unstable on this laptop.
- **One region, ISNE, with the region as a setting.** Decided 30 December 2026. `notebooks/01_explore_eia.ipynb` compared ERCO, PJM, NYIS, ISNE and CISO on EIA data for 2024 to 2026. ISNE (ISO New England) has 32 hours without demand out of 26,256, of which 24 are the last day, not yet filled by EIA; 8 hours repaired by EIA; no hour of zero demand (NYIS has 11); and an operator forecast for every hour, with an error of 2.81% that stays between 2.5% and 3.1% in each year, so it is a fair benchmark (CISO's is 8.11% and rising). ERCO was the alternative: the lowest operator error (2.10%), but a 48-hour outage in its data and 48 hours with no forecast. The region is read from the `DAWNLINE_REGION` environment variable in `src/dawnline/config.py` and defaults to ISNE, so no other code names a region. A second region is added there after its data has been checked the same way and its weather points chosen. That per-region work is the cost, not the volume: all 64 regions together are 1.6 million rows.
- **Weather from the eight stations ISO New England used itself.** Decided 30 December 2026. Boston, Bridgeport, Burlington, Concord, Portland, Providence, Windsor Locks and Worcester: the airport stations behind ISO New England's own load forecast until it grew to 23 in July 2023. Each station goes to the model as its own inputs, so no weights are needed; ISO New England's published weights (in summer: Windsor Locks 0.277, Worcester 0.214, Boston 0.201, the other five under 0.09 each) are there if one regional value is wanted later. Five variables per station, the ones ISO New England reads: temperature, dew point, wind speed, cloud cover and solar radiation. Forecasts are downloaded as issued one day and two days before each hour. The two-day one always exists when tomorrow is forecast; the one-day one does not for tomorrow's later hours, and comparing the two is a Phase 1 experiment. Measured for one station and one year: 26 API calls for forecasts, 13 for actual weather, so all eight stations for three years are about 940 of the 10,000 daily calls. For 2024 the forecasts start on 19 January (one day ahead) and 20 January (two days ahead). `src/dawnline/data/weather.py` does the download.
- **Raw data is downloaded as whole files into dated folders.** Decided 30 December 2026. Three ways to get EIA's demand were compared. EIA's six-month files need no account and take one request per half year, but each is about 47 MB because it holds every region. EIA's API returns one region, but needs a key that EIA sends to a registered email address, which is a manual step and a secret to keep. Downloading by hand in a browser cannot be repeated by a script. Chosen: the six-month files, so that anyone can run `python -m dawnline.data.eia` from a fresh clone. Every download is saved unchanged under `data/raw/<source>/<download date>/`, because a file's name does not fix its contents: on 30 December 2026 even the 2024 files had been modified the day before. A production system would more likely fetch only the new hours through the API on a schedule and keep versions in the object store; the daily ingest step in Phase 3 looks at this again. One trap, handled in the code: for a half year it has not published, EIA answers with a web page and status 200, not an error.
- **Forecast at 10:00 Eastern, using demand up to yesterday.** Decided 30 December 2026. Each day at 10:00 a.m. Eastern the system forecasts all 24 hours of tomorrow. EIA's page says demand is "typically available one hour after the end of the operating hour", that each day is collected again at 7:00 a.m. the next day, and that yesterday's demand is typically available by 10:00 a.m. Eastern. So model inputs use demand no newer than yesterday, which for any hour of tomorrow means 48 hours earlier or older. Weather inputs are the forecast issued two days before each hour, which always exists at 10:00 a.m. Using this morning's hours too would probably be more accurate, but it depends on EIA's one-hour delay holding every day; not done. A test in `tests/features/test_build.py` replaces all demand that would not be known yet and checks that the inputs do not change.
- **Split by date: train, four validation quarters in 2025, and 2026 held out.** Decided 30 December 2026. Three options were compared.
  - One cut into three blocks by date (train, validation, test). The simplest. But with under three years of data, the validation and test blocks would each cover only some seasons, and demand differs a lot by season: the "same hour last week" baseline is 8% off in autumn 2025 and 16% off in summer 2025.
  - Chosen: the newest full year, 2026, is held out for the final score, so every season is in it once. Models are compared on the four quarters of 2025, each forecast by a model trained only on the days before it (walk-forward validation). scikit-learn's guide says a test set "should still be held out for final evaluation" when cross-validation is used to choose a model, and that shuffled folds are wrong for time series because observations near in time are correlated.
  - scikit-learn's `TimeSeriesSplit` does the same walk-forward idea, but it cuts by number of rows and not by calendar, and it would add a package to replace a few lines of pandas.
  - One day is left out between training and each scored period: a day is forecast the morning before, when the newest known demand is from the day before that. The same rule sets the 48-hour limit on demand inputs.
  - The cost: the first fold trains on under a year (20 January to 30 December 2024).
  - What production does differently: the model is retrained on a schedule, so a truer test retrains as it moves through the test year. Phase 5's weekly retraining and daily error tracking do that for real.
- **First model: LightGBM 4.7.0 through its own API, runs recorded in MLflow 3.19.0 in a local file.** Decided 30 December 2026.
  - LightGBM's own API (`lightgbm.train`, which returns a `Booster`) and not its scikit-learn wrapper: KServe's LightGBM page serves a file saved with `Booster.save_model`, so the model we train is already the kind that Phase 4 serves.
  - The model uses LightGBM's default settings, written out in the code so each run's record shows them. Nothing is tuned yet. Three extra settings (`deterministic`, `force_row_wise`, `seed`) make two runs on the same data give the same model; a test checks it.
  - Full `mlflow`, not `mlflow-skinny`. The skinny package has no screen and no database storage, so it needs a server to send runs to; that fits Phase 3, when MLflow runs in the cluster. For now runs go to MLflow's own default, a SQLite file `mlflow.db` in the folder the command is run from, and `MLFLOW_TRACKING_URI` changes that without a code change.
  - pyarrow goes from 27.0.0 down to 26.0.1, because MLflow 3.19.0 requires pyarrow below 27. Nothing in the project needs 27.
  - A trap when installing: `uv add lightgbm mlflow` with pyarrow 27 in place does not fail. It quietly picks MLflow 1.26.1, a release from years ago that has no pyarrow limit. The command that works is `uv add lightgbm "mlflow>=3.19.0" "pyarrow>=26.0.1,<27"`.
  - The held-out year is scored only with `--held-out`. Every run scores the four validation quarters; the 2026 score stays unseen until the choices are made.
  - The model's requirements are named in the code (`lightgbm==<installed version>`). MLflow otherwise works them out by loading the model in a second process, which took 16 to 30 seconds a run here.
  - LightGBM 4.7.0 has an open advisory with no fixed version, CVE-2026-92786: a crafted model file can corrupt memory when feature contributions are computed. We only load models we trained. It matters again in Phase 4, where KServe must load models only from our own storage.
- **Accuracy is monitored with real outcomes, drift is the early warning.** Actual demand arrives the next day, so we can measure true error daily. Many use cases can't; this one can.
- **Gateway API, not Ingress, in front of the models.** Decided 30 December 2026. KServe's Standard mode needs one or the other, and its docs recommend Gateway API; their Ingress example uses Istio, which is heavy for a laptop. Envoy Gateway is the implementation their example uses. KServe 0.21.0 lists Envoy Gateway 1.8.1, but 1.8 supports Kubernetes only up to 1.35 and reached end of life in November 2026, so we run 1.10.1, which supports our 1.36. Verified on the cluster on 30 December 2026: all three tools install, the gateway reports ready, and a sample LightGBM model answered a request sent through it. On the laptop the proxy's Service is ClusterIP and is reached by port-forward, because kind has no load balancer.
- **Networking is its own layer, installed before the tools.** Decided 30 December 2026. cert-manager, Envoy Gateway and one shared gateway (`platform-gateway`) are installed by `scripts/networking.sh`, not by any tool's script. A tool that depends on them, KServe first, has its own script, which checks that the layer is ready and stops before changing anything if it is not; `networking.sh uninstall` in turn refuses while such a tool is installed. Reasons: the gateway and certificates are shared infrastructure that the Kubeflow, MLflow and Grafana pages can use later, and a tool started without them fails in confusing ways (KServe's controller hangs waiting for its certificate). Since 1 January 2027 Argo CD installs the layer and `scripts/networking.sh` only waits for it, shows it and forwards the gateway; a tool that needs the layer is held back by Argo CD's sync-wave order instead of by a check in its script. The refusal to uninstall while a tool depends on the layer is gone with `uninstall` itself: removing a file from `deploy/apps/` has no such guard, so a pull request is the check.
- **KServe without its LLM and model-cache controllers.** Decided 30 December 2026. KServe's all-in-one release file also installs controllers and node agents for LLM serving, the local model cache and the kernel cache. The two caches are switched off in KServe's own settings and LLM serving needs tools we do not install, so `deploy/platform/kserve/controller` removes those workloads. What remains matches KServe's own KServe-only variant.
- **One serving path.** The daily forecast job calls the KServe endpoint, so the endpoint carries real traffic and its metrics mean something.
- **Releases go through Git.** The pipeline commits the new model version to the repo and Argo CD applies it. Every release is visible and can be reverted with one commit.
- **Evidently is a watched risk.** Its last release and commit were in September 2026. NannyML and whylogs are older still. If it breaks, the drift maths (PSI, K-S test) is small enough to write directly.
- **Model server is a watched risk.** KServe serves MLflow-format models through MLServer, whose last release was a release candidate in December 2025. We plan to use KServe's built-in LightGBM runtime, with a small custom container as fallback.

## 6. Phases

About 139 hours: a little over 9 weeks at 15 hours. Each phase ends with something that works and a check that proves it.

The goal is to learn and experiment with the tools, not only to finish. So each phase also has:
- **Learn:** what you should be able to explain afterwards, without notes.
- **Experiments:** things to try beyond the minimum, to see how the tool behaves when something changes or breaks.

The hours include this. Building alone was estimated at 90 hours; the extra 49 for learning is an estimate and will vary by tool. The experiments are suggestions: the exact commands are checked online when we reach each one, and you can skip, swap or add any. Write a short note in the notes repo after each experiment (what you did, what happened, why). Those notes become the interview stories.

### Phase 0: setup and risk checks (14 h, was 8)
Prove the risky parts work on this laptop before building on them.
- Create the public GitHub repo and project skeleton (uv, linting, tests, pre-commit).
- Start Docker Desktop and keep WSL 2's default memory limit (50% of the laptop's memory, about 16 GB). Raise it only if measurement shows a shortage: pods stuck in Pending, pods killed for memory, or the laptop slowing down badly.
- Create a kind cluster with Kubernetes 1.32 or newer (KServe requires it).
- Install Kubeflow Pipelines and run a sample pipeline.
- Install KServe in Standard mode and serve a sample LightGBM model.
- Measure memory with everything running. Measured 30 December 2026, idle, with Kubeflow Pipelines, cert-manager, Envoy Gateway, KServe and one sample model: control-plane node 2.1 GB, worker node 2.6 GB, of the 15.4 GB Docker has. No pipeline was running at the time.
- Confirm the Open-Meteo historical forecast access question. Confirmed 30 December 2026: free for non-commercial use without a key; details under "Train on forecast weather" above.

**Learn:**
- How kind runs Kubernetes nodes as Docker containers, and how WSL 2 limits the memory Docker can use.
- What a Kubeflow pipeline run is made of: one pod per step, run by Argo Workflows underneath.
- What KServe creates in the cluster when you ask it to serve a model.

**Experiments:**
- Create the cluster with one node, then with three. Compare memory use.
- Delete a running pod and watch Kubernetes replace it.
- Run the sample pipeline twice. See which steps are skipped the second time and why (caching).
- Send the sample model a malformed request and read the error it returns.
- Delete the model's pod while sending requests and see what the caller gets.

**Done when:** both sample workloads run, memory use is written down, and each "to verify" item is answered. **If Kubeflow isn't stable after about two days, write down what failed and why, then switch to Airflow.** Understanding the failure is part of the learning, so this limit is looser than a pure build would need.

### Phase 1: business case, data, first model (25 h, was 16)
- Write the one-page problem statement and cost model.
- Download EIA history and weather. Pick the region. Picked 30 December 2026: ISNE. EIA history and weather for 2024 to 2026 are downloaded: 48 weather files, every station complete from 1 January 2024 to 29 December 2026 apart from the forecasts' late start in January 2024.
- Write data checks (ranges, gaps, duplicates, time zones). Written 30 December 2026 in `src/dawnline/data/checks.py`, with Pandera 0.37.1; the demand and both weather downloads pass.
- Build features: hour, weekday, holidays, demand lags, forecast temperature. Written 30 December 2026 in `src/dawnline/features/build.py`: 51 inputs in three groups (5 calendar, 6 past demand, 40 weather). Trimmed to 31 inputs the same day (5 calendar, 2 past demand, 24 weather); see the feature analysis step below. One worked-out input was added later that day, making 32; see the candidate-feature experiment below.
- Measure the two baselines, then train LightGBM with time-ordered validation (never random splits). Baselines measured 30 December 2026 with `python -m dawnline.training.evaluate`, on the held-out year 2026 (8,677 hours): the operator's forecast is 3.15% off on average (MAPE) and 2.58% too low on average; "same hour last week" is 10.88% off. Across the four quarters of 2025 the operator ranges from 2.15% to 2.70% and "same hour last week" from 8.21% to 16.34%. First model trained 30 December 2026 with `python -m dawnline.training.train`, LightGBM's default settings and all 51 inputs: 5.11% off on average across the four quarters of 2025 (4.62%, 6.07%, 5.74%, 4.01%). That is about half the error of "same hour last week" and about twice the operator's. The held-out year has not been scored with the model, on purpose. Scored once, at the end of the day's work; see "Phase 1 results" below.
- Analyse the features once the first model exists, then choose the set to keep. Added 30 December 2026. The first set was picked from knowledge of the problem; this step checks it against the error.
  - Three views, cheapest first: LightGBM's own importance, permutation importance (shuffle a feature and see how much the error grows), and removing features and training again.
  - LightGBM's own importance is a first look only. scikit-learn's guide calls this kind of importance "strongly biased" and says it can rate features highly that do not help on new data.
  - Weather is analysed in groups: one station's five columns together, or one variable across all eight stations. The same guide says that when two features are correlated and one is shuffled, the model still reads the other, so both look unimportant. Our eight stations are near each other.
  - Every choice is judged on a validation period that is separate from the final held-out period. The held-out period is used once, for the results table; choosing features on it would make its score too good. The split is designed together with the first model.
  - The smallest set whose error is close to the full set's is kept, because every kept feature is also watched for drift in Phase 5. How close is decided when the numbers are in.
  - Written 30 December 2026 as `python -m dawnline.training.feature_analysis`. It trains one model per validation quarter, prints LightGBM's importance by split and by gain, then shuffles sets of inputs in each quarter and prints how much the error grows.
  - The shuffling is a short loop of our own. scikit-learn's `permutation_importance` shuffles one column at a time and has no option for a group; its guide's answer to correlated features is to keep one feature per cluster. Shuffling a group together is described in the grouped-importance paper listed under Sources. Each set is shuffled 5 times per quarter, scikit-learn's default, with a fixed seed.
  - First results, 30 December 2026, with all 51 inputs and default settings:
    - The model leans on past demand most but does not need it. Past demand has 61% of the gain, and shuffling it adds 5.21 points of error. Yet a model trained without it scores 4.98% against 5.11%. Calendar and weather carry the same information. Importance shows what a model uses; only removing an input and training again shows what it needs.
    - Weather is the group the model cannot replace: shuffled, it adds 7.44 points; removed, the error goes from 5.11% to 8.60%.
    - Wind speed and cloud cover add almost nothing when shuffled: 0.03 and 0.06 points for all eight stations together. They are 16 of the 51 inputs and the first candidates to remove. Not yet confirmed by training without them. Confirmed the same day; see the kept set below.
    - Dew point matters in the warm half of the year only: 3.40 and 4.50 points in Q2 and Q3, 0.30 and 0.35 in Q1 and Q4.
    - The model fits the days it trained on far better than new days: about 2% error on training days against 4% to 6% on the validation quarters (measured with a one-off script, not the command). That points at tuning and more history, not only at features.
  - **Kept set, chosen 30 December 2026: 31 inputs.** 5 calendar (hour, weekday, month, day of year, holiday), 2 past demand (the same hour yesterday and a week ago), 24 weather (temperature, dew point and solar radiation at eight stations). Removed: wind speed and cloud cover at every station (16 inputs), the 72-hour lag, and yesterday's mean, maximum and minimum demand.
    - The rule, fixed before the numbers were seen: a smaller set is kept if its average validation error is at most 0.05 points worse than the full set's and no quarter is more than 0.2 points worse.
    - The numbers, average error on the four quarters of 2025: all 51 inputs 5.11%; without wind and cloud cover (35) 5.07%; the kept set (31) 5.01%; also without all past demand (29) 5.03%; also without solar radiation (27) 5.36%. The kept set's worst quarter is 0.04 points above the full set's. Solar radiation fails the rule (worst quarter 0.46 points worse), so it stays.
    - The differences between the passing sets are too small to rank them: 14 sets were compared on the same four quarters. The claim is that the kept set is no worse than the full set, not that it is better.
    - A judgement beyond the rule: the sets with no past demand (29 inputs) and with only yesterday's lag (30) pass too, and the plan says to keep the smallest. They were not kept because their forecasts lean further to one side: the average size of the quarterly bias is 1.95% with no past demand and 1.35% with one lag, against 1.00% for the kept set. Past demand is the only input that tells the model the current level of demand. The week-ago lag is also the first baseline, so its column is built either way.
    - Left in, because removing them was not the question: `month`, `day_of_year` and the holiday flag each pass the rule when removed alone.
    - Wind speed and cloud cover are still downloaded and checked, so they can be tried again. Every comparison is a run in MLflow named `trim: ...`, made with `--drop-input`, which leaves out inputs by name pattern.
- Track every run in MLflow (local for now).
- Tune the model's settings. Added and done 30 December 2026.
  - What was measured first, because it decides how much tuning can give: the gap between training error (about 2%) and validation error (about 5%) is not over-fitting. With default settings the validation error keeps falling as trees are added (5.01% at 100 trees, 4.85% at 200, 4.81% at 1,000) while training error falls to 0.5%. Days held out at random from inside the training period score 4.3% to 4.8%, close to the later quarters (4.2% to 6.1%). So most of the gap is days the model has not seen, whatever their date, and the rest is the later quarters of Q2 and Q3. The best single change (each tree sees half the inputs, with more trees) reached 4.56%.
  - Options compared: (1) change one setting at a time by hand: no new package, but it misses settings that only help together; (2) Optuna, which picks each new trial from the results of the earlier ones: one small package, the usual tool for this, and MLflow's own tuning guide uses it; (3) scikit-learn's grid or random search: needs the scikit-learn wrapper of LightGBM and a custom splitter for our folds. Chosen: Optuna 5.1.0. Most of what it needs was already installed with MLflow.
  - How it works: `python -m dawnline.training.tune` searches seven settings (learning rate, number of trees, leaves per tree, minimum rows per leaf, share of inputs per tree, share of rows per tree, L2 penalty). Each trial is scored as the train command scores a run: the average error of the four validation quarters. The first trial is the settings in use. Every trial is a child run in MLflow under one parent run, as MLflow's guide does it. The search is seeded.
  - The number of trees is searched like any other setting, not stopped early on the scored quarter: stopping on the hours a model is scored on would make its score too good.
  - Result of 50 trials (11 minutes): 5.01% with LightGBM's defaults, 4.49% with the best trial; many trials land between 4.49% and 4.55%, so the result does not rest on one lucky draw. The best settings, rounded, are now in `train.py` and score 4.51%: 4.09%, 5.32%, 4.87% and 3.78% by quarter, every quarter better than before. The operator's forecast is at 2.15% to 2.70% on the same hours.
  - After tuning the model leans less on past demand (38% of the gain, was 59%) and more on weather (48%).
  - Not done: the kept input set was chosen with default settings and has not been re-checked with the tuned ones. The settings were chosen on the same four quarters as the inputs, so the validation score is now somewhat too good; the held-out year gives the honest number.
  - What tuning cannot give: the model is still about 2 points behind the operator. The measurements point at information the model lacks, not at its settings. Candidate features are the next lever.

**Learn:**
- Why time series needs time-ordered validation, and what data leakage looks like.
- What MAPE measures and where it misleads.
- Three ways to ask which features matter, why they can disagree, and why correlated features hide each other.
- Why features are chosen on a validation period and not on the held-out one.
- What MLflow records for a run: parameters, metrics, files, and the model itself.

**Experiments:**
- Train once with a random split and once with a time-ordered split. Compare the scores to see leakage with your own eyes. First result, 30 December 2026, from a one-off script with default settings: on a random fifth of the training days the error is 4.3% to 4.8%; on the following quarter it is 4.2% to 6.1%. The random split looks 0.6 to 1.8 points better than the later quarter in three of the four folds, and 0.3 points worse in the fourth.
- Remove the lag features, then the weather features. See which loss hurts accuracy more. Run the train command with `--drop-group demand`, then `--drop-group weather`. First result, 30 December 2026, average error on the validation quarters: all inputs 5.11%, without past demand 4.98%, without weather 8.60%, without calendar 6.46%. Weather matters most, and the six past-demand inputs add nothing yet.
- Train on actual weather, then on forecast weather. Compare the error on the validation quarters. Run with `--weather-source actual`. First result: 4.43% against 5.11%, so the weather forecast's own error costs about 0.7 points.
- Train on the forecast issued two days ahead, then on the one issued one day ahead. See what the safer choice costs in accuracy. Run with `--weather-source forecast_1_day_ahead`. First result: 4.82% against 5.11%, so the safer choice costs about 0.3 points.
- Print LightGBM's importance two ways: by how often a feature is used ("split") and by how much it reduced the error ("gain"). See where the two lists disagree. Run `python -m dawnline.training.feature_analysis`. First result, 30 December 2026: `demand_lag_48h` has 4% of the splits and 43% of the gain; `hour` has 10% of the splits and 5% of the gain; weather has 54% of the splits and 30% of the gain.
- Shuffle Boston's temperature alone, then the temperature of all eight stations together. Compare how much the validation error grows, to see correlated features hide each other. The same command prints both. First result: Boston's temperature alone adds 0.35 points; the eight temperatures shuffled one at a time add up to 1.83; shuffled together they add 3.16. For all 40 weather inputs it is 4.51 one at a time against 7.44 together. The stations' temperatures are correlated at 0.95 or more.
- Train with Boston's station only, then with all eight. See what the other seven add.
- Add one candidate feature at a time, for example the temperature 24 hours earlier or the average temperature across the stations. Keep it only if the validation error improves. Done 30 December 2026 with the tuned settings and a one-off script; 25 candidates in two rounds. The rule, fixed before the numbers: a candidate is kept if, added to the set kept so far, it lowers the average validation error by at least 0.10 points and makes no quarter more than 0.10 points worse. Kept: the region's average temperature over the 24 hours ending at the hour (`region_temperature_mean_24h`). Alone it takes the error from 4.51% to 4.10%, and every quarter improves (4.09 to 3.91, 5.32 to 4.82, 4.87 to 4.20, 3.78 to 3.45). Buildings warm and cool slowly, so demand follows the last day's temperature and not only the hour's. It is now the second most important single input when shuffled, after the hour. Not kept, first round, each added alone to the 31 inputs: each station's temperature 24 hours earlier (-0.22 alone, nothing once the mean is in), the average temperature 24 hours earlier (-0.19, then -0.02), a three-day weighted temperature-humidity index (-0.13, then -0.06), the 72-hour mean (-0.13 with one quarter 0.22 worse), the average dew point 24 hours earlier (-0.11, then -0.01), the day's maximum and minimum (-0.08), the day's mean (-0.06), the day's total radiation (-0.03), region averages of the three variables (-0.02), radiation 24 hours earlier (-0.01), temperature at the hours of the lagged demand (+0.01), heating and cooling degrees (+0.01), the temperature-humidity index (+0.03), the change in temperature since the lagged demand (+0.03), hour of the week (+0.03), the change between the two demand lags (+0.07). Not kept, second round, relatives of the winner added on top of it: 12-hour mean (-0.09), a mean weighted toward recent hours (-0.08), 48-hour mean (-0.04), 24-hour mean of radiation (-0.03, one quarter 0.23 worse), of the temperature-humidity index (-0.03), of dew point (0.00), the last day's maximum and minimum (+0.01), each station's own 24-hour mean (+0.05). The weighted index used weights 10, 5 and 2 for today, yesterday and the day before; ISO New England uses a three-day weighted index, but those weights are from memory and were not confirmed from a source. Caveats: 25 candidates were judged on the same four quarters, so some of the 0.41 points is luck of the draw; the 12-hour mean missed the rule by 0.01. The settings were tuned before this input existed and have not been tuned again.
- Optional: for the worst-forecast day, ask LightGBM how much each feature pushed each prediction (`pred_contrib`, which needs no extra package), to see which input misled the model.
- Compare several runs in the MLflow screen, and register one model by hand to see what the registry stores. Done by hand 30 December 2026 in the MLflow screen: the model of the run `final: 2026 held out` is registered as `demand-ISNE`, version 1, with the alias `champion`, a description and the tag `held_out_mape_pct`. Loading `models:/demand-ISNE@champion` returns that model (32 inputs, 550 trees), so a later step can ask for the champion without knowing its version. What the registry stores, read from `mlflow.db`: a name and description (`registered_models`); for each version its number, the run it came from and a pointer to the model's folder (`model_versions`); which version each alias points to (`registered_model_aliases`); and tags. The model file is not copied: it stays in `mlruns/1/models/<model id>/artifacts`, seven files and 1.3 MB, with `model.lgb` as the LightGBM file. The registry is a naming layer over the logged models. MLflow also recorded the script, branch and Git commit the model was logged from. The version page still shows "Stage (deprecated)"; aliases are what replaced stages. One name per region with numbered versions and the `champion` alias is the convention Phase 3's gate can start from. An earlier try, `model-v1` (the first 51-input model), is still in the registry; a version number does not belong in the name, because the registry numbers versions itself. Not yet done: moving `champion` to another version and back.

**Done when:** there is a results table of baselines and model on a held-out period, the kept feature set is written down with the reason for it, and the accuracy target is written down.

**Phase 1 results.** Written 30 December 2026.

The held-out year was scored once, with `python -m dawnline.training.train --held-out`, after the inputs, the settings and the added input were fixed and committed. The model was trained on 20 January 2024 to 30 December 2025 and scored on 1 January to 29 December 2026 without being retrained. The run is `final: 2026 held out` in MLflow.

| Forecast | MAPE | Mean absolute error | Bias |
|---|---|---|---|
| Model | 3.89% | 513 MW | -0.57% |
| Operator | 3.15% | 380 MW | -2.58% |
| Same hour last week | 10.88% | 1,439 MW | +1.36% |

| 2026 | Q1 | Q2 | Q3 | Q4 |
|---|---|---|---|---|
| Model | 3.94% | 4.30% | 3.96% | 3.35% |
| Operator | 2.66% | 3.76% | 3.02% | 3.14% |
| Same hour last week | 9.76% | 12.65% | 13.58% | 7.41% |

- All on the same 8,677 hours; 35 hours lack one of the forecasts and are left out. The quarterly figures come from the saved model of the same run, not from a second training.
- The held-out error (3.89%) is lower than the validation error (4.10%), so choosing inputs and settings on the validation quarters did not flatter the model in a way the new year exposes. The likely reason it is lower: this model trained on two years, the validation models on between one year and a year and three quarters.
- The model leans far less to one side than the operator's forecast (0.57% low against 2.58% low) but misses by more.
- The path on the validation quarters: 5.11% with 51 inputs and default settings, 5.01% with 31 inputs, 4.51% tuned, 4.10% with the 24-hour mean temperature.

**Kept feature set: 32 inputs.** 5 calendar (hour, weekday, month, day of year, holiday); 2 past demand (same hour yesterday and a week ago); 25 weather (temperature, dew point and solar radiation at eight stations, and the region's mean temperature over the last 24 hours). The reasons are under the feature analysis step and the candidate-feature experiment above: wind speed, cloud cover and four demand inputs were removed because the error held without them, and one of 25 candidates was added because it alone passed the rule.

**Accuracy target.** Proposed 30 December 2026 from the numbers above; the three figures are a judgement and can be changed.
- Required: on days not used to build the model, MAPE of at most 4.0% over a year and at most 4.5% in any calendar quarter. Measured on 2026: 3.89% over the year, 4.30% in the worst quarter.
- Required: at most half the MAPE of "same hour last week" on the same hours. Measured: 36%.
- Stretch, not required: the operator's level, 3.15% in 2026. The gap is 0.74 points.
- The target was written after the held-out year was scored, so 2026 meeting it proves nothing. It is a floor for what comes next: the Phase 3 gate must not let a model through that misses it on recent days, and Phase 5 raises an alert when the served model does.
- What it does not say: what one point of error costs. That is the cost model, which is still to be written with the problem statement.
- From here on 2026 is no longer unseen. Any further change to the model is judged on the validation quarters, and its 2026 score is reported as seen, not as held out.

### Phase 2: platform as code and CI/CD (24 h, was 16)
- Terraform creates the cluster and installs Argo CD. Done 31 December 2026; the decision and the measurements are in section 5.
- Argo CD installs everything else from the repo: SeaweedFS, PostgreSQL, MLflow, Kubeflow Pipelines, KServe, Prometheus, Grafana. Started 31 December 2026 with cert-manager; the pattern is in section 5.
- Kubeflow Pipelines is installed without the SeaweedFS and the database it ships, and pointed at the shared ones. Done 1 and 2 January 2027; section 5 has the places that had to change.
- The buckets (`kfp-artifacts`, `mlflow`, `data`) are created as part of the SeaweedFS install. The bundled copy creates its own bucket at start-up, and the Kubeflow docs do not say Kubeflow creates one.
- The credentials Secret in `kubeflow` keeps the name `mlpipeline-minio-artifact`, with our own keys in place of the demo ones. The API server, the UI and Argo all refer to that name.
- Kubeflow's run history was reset when its records moved to PostgreSQL on 2 January 2027: MySQL's data was not migrated.
- GitHub Actions: lint, unit tests, data-check tests, build and push images, compile pipelines. Lint and tests (which include the data-check tests) are in `.github/workflows/ci.yml` since 31 December 2026; see section 5. The image and pipeline jobs have nothing to build until Phase 3.
- Secrets stay out of Git. Checked in three places since 31 December 2026: the gitleaks hook at commit time, GitHub's push protection at push time, and a scan of every commit in CI (section 5). GitHub settings, which are not files in the repo and so have to be set again by hand on a fork, as of 31 December 2026: Secret Protection and push protection on (they were on already); the dependency graph and Dependabot alerts on, reading `uv.lock` and the workflow file (186 dependencies found, no alert in the first minutes); Dependabot security updates off; a ruleset `master: required checks`, active on the default branch with an empty bypass list, that requires the checks `lint` and `test` from GitHub Actions, requires the branch to be up to date with `master` before merging, restricts deletion and blocks force pushes. With it a red check blocks the merge, and a direct push to `master` is refused. Up to date means the checks ran on the pull request merged with today's `master`; when `master` has moved, the branch is updated and the checks run again before the merge. Dependency vulnerabilities are alerts, not a blocking check: a new advisory would turn every pull request red for something it did not change, and the LightGBM advisory has no fixed release.
- Scan the Kubernetes manifests and Terraform files for misconfiguration once Argo CD and Terraform files exist. The tool is chosen then.
- Every dashboard is opened through the shared gateway, under its own name. Added to the plan 1 January 2027. Built 2 January 2027 for Argo CD, Kubeflow Pipelines and MLflow, over HTTP; section 5 has what each tool needed. Grafana gets its route on the day it is installed.
  - Each tool gets one `HTTPRoute` in its own folder under `deploy/platform/`, attached to `platform-gateway` and matched by host name: `argocd.localhost`, `kubeflow.localhost`, `mlflow.localhost`, `grafana.localhost`. The gateway already accepts routes from every namespace.
  - One port-forward to the gateway then reaches all of them, in place of one port-forward per tool. Browsers resolve names ending in `.localhost` to the laptop, so there is no DNS or hosts file to set up.
  - This is the laptop version of the usual company setup: one wildcard domain, one shared entry point, one name per tool, routes kept in Git next to the tool. In a cloud the names become real DNS names and the port-forward becomes a load balancer.
  - Order: Kubeflow Pipelines first, since it needs no tool settings; then Argo CD; MLflow and Grafana on the day each is installed.
  - Verified before writing the routes: Argo CD needs its plain-HTTP setting, `server.insecure`, and MLflow refuses host names it was not told about. Still to verify: Grafana's public address (`root_url`).
- The gateway serves HTTPS. Added to the plan 1 January 2027; not built yet.
  - cert-manager, which is already installed, issues the certificate from a self-signed issuer: one wildcard certificate for `*.localhost`.
  - The gateway gets an HTTPS listener that uses that certificate, next to or in place of the HTTP one.
  - The browser warns about the certificate until the issuer's certificate is trusted on the laptop. Trusting it changes the laptop's certificate store, so that step is optional and documented, not scripted.
  - **To verify** when we build it: the listener and certificate settings in the current Envoy Gateway and cert-manager docs, and whether served models (KServe) keep working when the gateway also has an HTTPS listener.
  - Not in scope: single sign-on. Each tool keeps its own login. It is the largest piece of the company setup left out, and it is listed here so the gap is stated.

**Learn:**
- Terraform: what the state file is, and the difference between plan and apply.
- GitOps: how Argo CD compares the repo with the cluster, and what sync and self-heal do.
- What a Helm chart turns into before it is installed.
- GitHub Actions: workflows, jobs, caching, and how secrets are passed in.
- Gateway API: who owns the gateway and who owns a route, and how a request is matched to a route by host name.
- Certificates: what an issuer, a certificate and a trust store are, and why a self-signed certificate makes the browser warn.

**Experiments:**
- Change something in the cluster by hand. Watch Argo CD notice and undo it. Repeat with self-heal turned off.
- Run `terraform plan` after a manual change to see how Terraform reports the difference.
- Render one Helm chart to plain files and read what it will create, before installing it.
- Break a test on purpose in a pull request and watch the checks block it.
- Destroy everything and rebuild it. Time how long it takes.
- Open a dashboard with the wrong host name and read what the gateway answers. Then delete one route and watch only that dashboard disappear.
- Read the certificate the gateway presents in the browser: who issued it, which names it covers, when it expires. Delete its Secret and watch cert-manager issue it again.

**Done when:** deleting the cluster and running one command rebuilds the whole platform, a pull request shows green checks, and every installed dashboard opens under its own name through the gateway over HTTPS.

### Phase 3: training pipeline (22 h, was 14)
- Turn Phase 1 code into pipeline steps, one container image each: ingest, validate, build features, train, evaluate, register.
- Scan each image for known vulnerabilities when CI builds it. Trivy and Grype are compared then; the March 2026 attack on Trivy's GitHub Action is part of that comparison.
- Evaluation gate: the new model is registered as "challenger" and becomes "champion" only if it beats the current champion on recent data by a set margin.
- Every step takes a date, so the pipeline can run for any past day.
- Weekly schedule.

**Learn:**
- Kubeflow Pipelines: components, parameters, and how files pass from one step to the next through object storage.
- When a step is cached and when it runs again.
- How MLflow versions and aliases ("champion", "challenger") work.
- How a Pandera schema describes what valid data looks like.

**Experiments:**
- Feed the pipeline bad data (missing hours, negative demand) and watch the validation step stop the run.
- Run twice with the same inputs to see caching, then turn caching off for one step.
- Make one step fail on purpose, then add a retry and watch it recover.
- Open SeaweedFS and find every file one run produced.
- Run the pipeline for a date in the past.

**Done when:** one run goes from raw data to a registered model with no manual step, and a deliberately bad model is rejected by the gate.

### Phase 4: serving and release (22 h, was 14)
- KServe serves the champion from object storage.
- Daily forecast pipeline calls the endpoint and stores 24 hourly values.
- Release by Git commit; Argo CD applies it. Canary release: 10% of traffic first (KServe supports this in Standard mode since 0.20).
- Optional: sign the images and attach a list of their contents (SBOM), so the cluster can refuse an image CI did not build.
- Rollback procedure, tested once.
- Short load test with k6 to record response time.

**Learn:**
- How KServe loads a model from storage and exposes it, and the request format it expects.
- How a canary release splits traffic between two versions.
- How Kubernetes decides a pod is ready for traffic.
- What response-time percentiles (p50, p95, p99) tell you that an average hides.

**Experiments:**
- Call the model by hand with `curl` and read the request and the response.
- Run a canary at 10%, 50% and 100%. Count which version answered each request.
- Release a deliberately broken model, then roll back with one commit. Time the rollback.
- With k6, raise the load until response time gets worse. Add a second copy of the model and compare.

**Done when:** a new champion reaches the endpoint without manual steps, and a rollback takes one commit.

### Phase 5: monitoring and automated retraining (22 h, was 14)
- Daily monitoring pipeline: compare yesterday's forecast with actuals, compute error against both baselines, run drift checks on inputs.
- Grafana dashboards: model error over time, drift, data freshness, endpoint speed and errors, pipeline health.
- Alerts for stale data, failed runs, rising error.
- Retraining rule: start training when 7-day error passes a threshold or drift is detected, with a cool-down so it can't loop.

**Learn:**
- How Prometheus collects metrics, the main metric types, and enough of its query language to write your own queries.
- How Grafana dashboards and alert rules are defined.
- The difference between input drift, a changed relationship between inputs and demand, and falling accuracy.
- How the drift measures work (PSI, K-S test), and why retraining needs a cool-down.

**Experiments:**
- Shift the temperature inputs by a few degrees. Find the smallest shift that the drift check catches.
- Compute PSI by hand for one feature and compare it with Evidently's number.
- Stop the daily download for a day and confirm the stale-data alert fires.
- Set the retraining threshold too low and watch what the cool-down prevents.
- Write three Prometheus queries from scratch, not copied.

**Done when:** feeding the system an unusual period makes it alert, retrain and release, with no manual step.

### Phase 6: proof and portfolio (10 h, was 8)
- Replay 12 months of real data. Record how many retrains happened and how error compares with a model that was never retrained. This is the headline result.
- README with architecture diagram, results and a 3-minute demo recording.
- Decision records, runbook, and a cloud migration note with a Terraform skeleton for one cloud (checked with `terraform validate` only).
- One page of interview talking points.

**Learn:**
- How to tell the project as a story: the problem, the design, the result, and the trade-offs you made.

**Experiments:**
- Replay the same 12 months with daily, weekly and monthly retraining. Compare the error and the number of retrains.
- Turn the experiment notes from every phase into the interview talking points.

**Done when:** someone can understand the project from the README in five minutes and reproduce it from a clean laptop.

## 7. Risks

| Risk | What we do |
|---|---|
| Docker Desktop licence. A paid plan is required for companies with 250+ employees or $10M+ revenue, and this is a company laptop. | Confirm with your employer. If not covered, run Docker Engine inside WSL 2 Ubuntu instead. |
| Memory. 32 GB total, but only 9 GB was free when checked. No official sizing exists for Kubeflow or KServe. | Start with WSL 2's default limit (about 16 GB) and measure after each tool is installed in Phase 0. Raise the limit only if needed. Close other apps when the stack runs. Scale down what isn't in use. |
| Disk. 91 GB free on C:. | Keep data small, prune images. Move Docker's disk to D: (141 GB free) if needed. |
| Kubeflow on Windows and kind | Phase 0 check, Airflow fallback. |
| Open-Meteo historical access or limits change | Store everything we download. Fallback: train on actual weather and state the limitation. |
| MLflow webhooks are experimental | Not used. The pipeline triggers releases itself. |
| The model doesn't beat the operator's forecast | Acceptable. Report it honestly; the system is the point. |

## 8. Moving to a cloud later

Nothing in the code names a cloud. What changes:

| Local | Cloud |
|---|---|
| kind cluster | Managed Kubernetes, created by a different Terraform module |
| SeaweedFS endpoint (one, shared by Kubeflow, MLflow and our code) | S3, Azure Blob or GCS endpoint and credentials |
| PostgreSQL in the cluster | Managed PostgreSQL |
| Kubernetes Secrets | The cloud's secret manager |
| Port-forwarding | Load balancer and DNS |
| Fixed laptop resources | Node autoscaling |

This part stays untested until you have cloud access. The README will say so.

## 9. Stretch goals

Only after Phase 6: Feast feature store, `dawnline-staging` and `dawnline-prod` namespaces with promotion between them, several regions, a challenger running in shadow before promotion, forecast ranges instead of single values, deployment to a real cloud.

## Sources

Tools and versions (GitHub release pages, checked 28 Dec 2026): [Kubeflow Pipelines 2.18.3](https://github.com/kubeflow/pipelines/releases/tag/2.18.3), [KServe 0.21.0](https://github.com/kserve/kserve/releases/tag/v0.21.0), [MLflow releases](https://mlflow.org/releases/), [Feast 0.69.0](https://github.com/feast-dev/feast/releases/tag/v0.69.0), [Evidently](https://github.com/evidentlyai/evidently/releases), [MinIO (archived)](https://github.com/minio/minio), [SeaweedFS](https://github.com/seaweedfs/seaweedfs), [Argo CD](https://github.com/argoproj/argo-cd), [kind](https://github.com/kubernetes-sigs/kind), [Terraform kind provider](https://github.com/tehcyx/terraform-provider-kind), [MLServer](https://github.com/SeldonIO/MLServer), [NannyML](https://github.com/NannyML/nannyml), [uv](https://github.com/astral-sh/uv), [Pandera](https://github.com/unionai-oss/pandera)

Official docs: [Kubeflow Pipelines installation](https://www.kubeflow.org/docs/components/pipelines/operator-guides/installation/), [Kubeflow object store](https://www.kubeflow.org/docs/components/pipelines/operator-guides/configure-object-store/), [KServe quickstart](https://kserve.github.io/website/docs/getting-started/quickstart-guide), [KServe Kubernetes deployment](https://kserve.github.io/website/docs/admin-guide/kubernetes-deployment), [KServe canary](https://kserve.github.io/website/docs/model-serving/predictive-inference/rollout-strategies/canary), [KServe S3 storage](https://kserve.github.io/website/docs/model-serving/storage/providers/s3), [MLflow self-hosting](https://mlflow.org/docs/latest/self-hosting/), [MLflow model registry](https://mlflow.org/docs/latest/ml/model-registry/), [MLflow webhooks](https://mlflow.org/docs/latest/self-hosting/webhooks/), [Evidently drift methods](https://docs.evidentlyai.com/metrics/explainer_drift.md), [Feast quickstart](https://docs.feast.dev/getting-started/quickstart), [Docker Desktop Kubernetes](https://docs.docker.com/desktop/kubernetes/), [Docker Desktop licence](https://docs.docker.com/subscription/desktop-license/), [GitHub Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions), [GitHub Packages billing](https://docs.github.com/en/billing/concepts/product-billing/github-packages), [Argo CD locally](https://argo-cd.readthedocs.io/en/stable/try_argo_cd_locally/)

Shared object store: [Kubeflow Pipelines: configure object store](https://www.kubeflow.org/docs/components/pipelines/operator-guides/configure-object-store/), [MLflow artifact stores](https://mlflow.org/docs/latest/self-hosting/architecture/artifact-store/), [Argo artifact settings in the Kubeflow 2.18.3 install files](https://raw.githubusercontent.com/kubeflow/pipelines/2.18.3/manifests/kustomize/third-party/argo/base/workflow-controller-configmap-patch.yaml), [Argo CD cluster bootstrapping](https://argo-cd.readthedocs.io/en/stable/operator-manual/cluster-bootstrapping/)

KServe install (checked 30 Dec 2026): [KServe Kubernetes deployment guide](https://kserve.github.io/website/docs/admin-guide/kubernetes-deployment), [KServe dependencies](https://kserve.github.io/website/docs/install/dependencies), [KServe Gateway API guide](https://kserve.github.io/website/docs/admin-guide/gatewayapi-migration), [Envoy Gateway compatibility matrix](https://gateway.envoyproxy.io/news/releases/matrix/), [Envoy Gateway YAML install](https://gateway.envoyproxy.io/docs/install/install-yaml/), [cert-manager supported releases](https://cert-manager.io/docs/releases/), [cert-manager kubectl install](https://cert-manager.io/docs/installation/kubectl/).

Namespaces: [Kubernetes namespaces](https://kubernetes.io/docs/concepts/overview/working-with-objects/namespaces/), [Kubernetes multi-tenancy](https://kubernetes.io/docs/concepts/security/multi-tenancy/), [Argo CD getting started](https://argo-cd.readthedocs.io/en/stable/getting_started/), [KServe Kubernetes deployment](https://kserve.github.io/website/docs/admin-guide/kubernetes-deployment), [cert-manager install](https://cert-manager.io/docs/installation/kubectl/), [MLflow on Kubernetes](https://mlflow.org/docs/latest/self-hosting/kubernetes-helm/), [kube-prometheus-stack](https://github.com/prometheus-community/helm-charts/tree/main/charts/kube-prometheus-stack)

Repository layout: [Python src layout](https://packaging.python.org/en/latest/discussions/src-layout-vs-flat-layout/), [pytest good practices](https://docs.pytest.org/en/stable/explanation/goodpractices.html), [Cookiecutter Data Science](https://cookiecutter-data-science.drivendata.org/), [GitHub workflows](https://docs.github.com/en/actions/writing-workflows/about-workflows), [Terraform module structure](https://developer.hashicorp.com/terraform/language/modules/develop/structure), [Kustomize](https://kubernetes.io/docs/tasks/manage-kubernetes-objects/kustomization/), [Argo CD best practices](https://argo-cd.readthedocs.io/en/stable/user-guide/best_practices/), [Argo CD cluster bootstrapping](https://argo-cd.readthedocs.io/en/stable/operator-manual/cluster-bootstrapping/)

Data: [About the EIA-930 data](https://www.eia.gov/electricity/930-content/about.html) (publishing times, hour-ending time stamps), [Open-Meteo terms](https://open-meteo.com/en/terms) (free API for non-commercial use, call limits), [Open-Meteo licence](https://open-meteo.com/en/licence) (credit wording), [US federal holidays, OPM](https://www.opm.gov/policy-data-oversight/pay-leave/federal-holidays/), [EIA open data documentation](https://www.eia.gov/opendata/documentation.php), [EIA FAQ](https://www.eia.gov/opendata/faqs.php), [EIA reuse terms](https://www.eia.gov/about/copyrights_reuse.php), [Open-Meteo terms](https://open-meteo.com/en/terms), [Open-Meteo historical forecast API](https://open-meteo.com/en/docs/historical-forecast-api), [Open-Meteo previous runs API](https://open-meteo.com/en/docs/previous-runs-api), [Open-Meteo pricing](https://open-meteo.com/en/pricing)

Data split (read 30 Dec 2026): [scikit-learn, cross-validation guide](https://scikit-learn.org/stable/modules/cross_validation.html) (held-out test set, time series), [scikit-learn TimeSeriesSplit](https://scikit-learn.org/stable/modules/generated/sklearn.model_selection.TimeSeriesSplit.html) (splits by rows, `gap`), [Forecasting: Principles and Practice, time series cross-validation](https://otexts.com/fpp3/tscv.html), [the same book on forecast accuracy and MAPE](https://otexts.com/fpp3/accuracy.html).

First model (read 30 Dec 2026): [LightGBM on PyPI](https://pypi.org/project/lightgbm/) (4.7.0), [MLflow on PyPI](https://pypi.org/project/mlflow/) (3.19.0, pyarrow below 27), [mlflow-skinny on PyPI](https://pypi.org/project/mlflow-skinny/), [MLflow tracking](https://mlflow.org/docs/latest/ml/tracking/), [mlflow.lightgbm API](https://mlflow.org/docs/latest/api_reference/python_api/mlflow.lightgbm.html), [LightGBM parameters](https://lightgbm.readthedocs.io/en/latest/Parameters.html) (`deterministic`), [KServe LightGBM](https://kserve.github.io/website/docs/model-serving/predictive-inference/frameworks/lightgbm) (`model.bst`), [advisory GHSA-fhjh-xqqj-cjf5](https://github.com/advisories/GHSA-fhjh-xqqj-cjf5).

Tuning (read 30 Dec 2026): [LightGBM, Parameters Tuning](https://lightgbm.readthedocs.io/en/latest/Parameters-Tuning.html), [LightGBM parameters](https://lightgbm.readthedocs.io/en/latest/Parameters.html) (`bagging_freq`), [Optuna on PyPI](https://pypi.org/project/optuna/) (5.1.0), [MLflow, tracking hyperparameter tuning](https://mlflow.org/docs/latest/ml/getting-started/hyperparameter-tuning/) (Optuna, one child run per trial).

Candidate features (read 30 Dec 2026): [Electricity load forecasting: feature engineering with LightGBM](https://ar5iv.labs.arxiv.org/html/2305.05575) (demand follows temperature with a delay; aggregated temperature), [Review of low voltage load forecasting](https://arxiv.org/pdf/2106.00006) (degree days as derived features), [ISO New England operating procedure, demand forecast](https://www.nationalgridus.com/media/oasis/atc/sop_outsch_0040_0010.pdf) (effective temperature in heating months, temperature-humidity index in summer), [ISO New England, load forecast presentation, July 2018](https://www.iso-ne.com/static-assets/documents/2018/07/iso_presentation_lfc_27_july2018.pdf) (three-day weighted temperature-humidity index).

CI (read 31 Dec 2026): [uv, Using uv in GitHub Actions](https://docs.astral.sh/uv/guides/integration/github/) (setup-uv, pinned actions, `uv sync --locked`), [setup-uv 10.4.2 inputs](https://github.com/astral-sh/setup-uv/blob/v10.4.2/action.yml) (caching is on by default on GitHub's runners), [GitHub, secure use of Actions](https://docs.github.com/en/actions/reference/security/secure-use) (pin to a full commit id, least-privilege token), [GitHub, dependency caching](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching) (which branches can read a cache), [pre-commit/action](https://github.com/pre-commit/action) (maintenance only), [pre-commit.ci](https://pre-commit.ci/), [GitHub runner images](https://github.com/actions/runner-images) (Ubuntu 24.04 and 26.04 are both offered). Release tags and commit ids were read from each action's repository with `git ls-remote`.

Security checks (read 31 Dec 2026): [gitleaks](https://github.com/gitleaks/gitleaks) (hook definitions, `gitleaks:allow`, `--log-opts`), [Betterleaks](https://github.com/betterleaks/betterleaks), [TruffleHog](https://github.com/trufflesecurity/trufflehog), [detect-secrets](https://github.com/Yelp/detect-secrets), [Gitleaks vs TruffleHog vs Betterleaks, tested](https://www.deployhq.com/blog/gitleaks-vs-trufflehog) (one author's benchmark, not checked by us), [GitHub, push protection](https://docs.github.com/en/code-security/concepts/secret-security/push-protection), [GitHub changelog, Dependabot security updates support uv](https://github.blog/changelog/2025-12-16-dependabot-security-updates-now-support-uv/), [Astral, uv audit](https://astral.sh/blog/uv-audit) (a preview command in June 2026; its state in uv 0.14.0 was not checked), [Aqua, Trivy supply chain attack](https://www.aquasec.com/blog/trivy-supply-chain-attack-what-you-need-to-know/).

Shared SeaweedFS (read 1 Jan 2027): [SeaweedFS 4.60](https://github.com/seaweedfs/seaweedfs/releases/tag/4.60), [SeaweedFS Helm chart guide](https://github.com/seaweedfs/seaweedfs/blob/4.60/k8s/charts/seaweedfs/README.md), [SeaweedFS operator](https://github.com/seaweedfs/seaweedfs-operator), [External Secrets password generator](https://external-secrets.io/latest/api/generator/password/), [External Secrets refresh policy](https://external-secrets.io/latest/api/externalsecret/), [Argo CD Helm hooks](https://argo-cd.readthedocs.io/en/stable/user-guide/helm/#helm-hooks)

Helm charts and secrets under Argo CD (read 1 Jan 2027): [Argo CD secret management](https://argo-cd.readthedocs.io/en/stable/operator-manual/secret-management/), [Argo CD multiple sources](https://argo-cd.readthedocs.io/en/stable/user-guide/multiple_sources/), [Argo CD Kustomize guide](https://argo-cd.readthedocs.io/en/stable/user-guide/kustomize/), [External Secrets getting started](https://external-secrets.io/latest/introduction/getting-started/), [External Secrets stability and support](https://external-secrets.io/latest/introduction/stability-support/), [Sealed Secrets](https://github.com/bitnami-labs/sealed-secrets), [SOPS](https://github.com/getsops/sops)

Terraform and Argo CD (read 31 Dec 2026): [HashiCorp support, cluster and Kubernetes resources in separate runs](https://support.hashicorp.com/hc/en-us/articles/4408936406803-Kubernetes-Provider-block-fails-with-connect-connection-refused), [Terraform style guide](https://developer.hashicorp.com/terraform/language/style), [kind provider 0.13.0](https://github.com/tehcyx/terraform-provider-kind/blob/v0.13.0/docs/resources/cluster.md), [Helm provider 3.3.0](https://github.com/hashicorp/terraform-provider-helm/blob/v3.3.0/docs/index.md), [Argo CD installation](https://argo-cd.readthedocs.io/en/release-3.5/operator-manual/installation/), [Argo CD tested Kubernetes versions](https://github.com/argoproj/argo-cd/blob/v3.6.7/docs/operator-manual/tested-kubernetes-versions.md), [argo-helm chart](https://github.com/argoproj/argo-helm), [Docker provider 4.7.0](https://github.com/kreuzwerker/terraform-provider-docker/blob/v4.7.0/docs/resources/volume.md), [Kubernetes provider, storage class](https://github.com/hashicorp/terraform-provider-kubernetes/blob/v3.6.0/docs/resources/storage_class_v1.md), [EKS Blueprints for Terraform, stateful pattern](https://github.com/aws-ia/terraform-aws-eks-blueprints/blob/main/patterns/stateful/main.tf), [Cloud Posse storage class component](https://github.com/cloudposse/terraform-aws-components/blob/master/modules/eks/storage-class/README.md), [GitOps Bridge](https://github.com/gitops-bridge-dev/gitops-bridge), [EBS CSI driver chart values](https://github.com/kubernetes-sigs/aws-ebs-csi-driver/blob/master/charts/aws-ebs-csi-driver/values.yaml), [Argo CD cluster bootstrapping](https://github.com/argoproj/argo-cd/blob/v3.6.7/docs/operator-manual/cluster-bootstrapping.md), [Argo CD progressive syncs](https://github.com/argoproj/argo-cd/blob/v3.6.7/docs/operator-manual/applicationset/Progressive-Syncs.md), [Argo CD resource health](https://github.com/argoproj/argo-cd/blob/v3.6.7/docs/operator-manual/health.md), [Argo CD Kustomize patches](https://github.com/argoproj/argo-cd/blob/v3.6.7/docs/user-guide/kustomize.md), [Argo CD app deletion](https://github.com/argoproj/argo-cd/blob/v3.6.7/docs/user-guide/app_deletion.md), [argocd-apps chart](https://github.com/argoproj/argo-helm/tree/argocd-apps-2.0.10/charts/argocd-apps), [Envoy Gateway, install with Argo CD](https://github.com/envoyproxy/gateway/blob/v1.10.1/site/content/en/v1.10/install/install-argocd.md), [Argo CD sync waves](https://github.com/argoproj/argo-cd/blob/v3.6.7/docs/user-guide/sync-waves.md), [Argo CD sync options](https://github.com/argoproj/argo-cd/blob/v3.6.7/docs/user-guide/sync-options.md), [Argo CD and Helm hooks](https://github.com/argoproj/argo-cd/blob/v3.6.7/docs/user-guide/helm.md), [Argo CD resource health, Application](https://github.com/argoproj/argo-cd/blob/v3.6.7/docs/operator-manual/health.md), [Argo CD automated sync and retry](https://github.com/argoproj/argo-cd/blob/v3.6.7/docs/user-guide/auto_sync.md), [Argo CD build limits and shallow clone](https://github.com/argoproj/argo-cd/blob/v3.6.7/docs/operator-manual/high_availability.md), [Argo CD multiple sources](https://github.com/argoproj/argo-cd/blob/v3.6.7/docs/user-guide/multiple_sources.md), [Argo CD inline Kustomize patches](https://github.com/argoproj/argo-cd/blob/v3.6.7/docs/user-guide/kustomize.md), [Argo CD best practices](https://github.com/argoproj/argo-cd/blob/v3.6.7/docs/user-guide/best_practices.md), [Kustomize remote targets](https://github.com/kubernetes-sigs/kustomize/blob/kustomize/v5.8.3/examples/remoteBuild.md), [Kubeflow Pipelines Helm folder](https://github.com/kubeflow/pipelines/blob/2.18.3/manifests/helm/Readme.md), [Kubeflow manifests](https://github.com/kubeflow/manifests).

Feature analysis (read 30 Dec 2026): [scikit-learn, permutation feature importance](https://scikit-learn.org/stable/modules/permutation_importance.html) (bias of tree importance, correlated features, use of a held-out set), [LightGBM Booster API](https://lightgbm.readthedocs.io/en/latest/pythonapi/lightgbm.Booster.html) (`split` and `gain` importance, `pred_contrib`). Grouped shuffling: [scikit-learn permutation_importance API](https://scikit-learn.org/stable/modules/generated/sklearn.inspection.permutation_importance.html) (one column at a time, `n_repeats=5`), [scikit-learn, correlated features example](https://scikit-learn.org/stable/auto_examples/inspection/plot_permutation_importance_multicollinear.html) (keep one feature per cluster), [Au et al., Grouped feature importance](https://arxiv.org/pdf/2104.11688) (shuffling a group together), [Electricity load forecasting with LightGBM, clustered permutation importance](https://arxiv.org/pdf/2305.05575).

Weather stations (read 30 Dec 2026): [ISO New England, Long-Term Load Forecast Methodology Overview, 2019](https://www.iso-ne.com/static-assets/documents/2019/09/p1_load_forecast_methodology.pdf) (slide 32: the eight stations and their weights), [ISO New England, Expanded Weather Analytics, 2023](https://www.iso-ne.com/static-assets/documents/2023/08/a06_expanded_weather_analytics.pdf) (variables, and the move to 23 stations), [National Weather Service station list](https://api.weather.gov/stations/KBOS) (coordinates)

Accuracy benchmarks (individual projects, not peer-reviewed): [electricity-demand-forecasting](https://github.com/brianravelo28/electricity-demand-forecasting), [beat-the-grid](https://github.com/MaxListon/beat-the-grid), [balancing-authority](https://github.com/Jeneidi/balancing-authority), [gridpulse](https://github.com/adwitiyashukla/gridpulse)

Context: [LocalStack account requirement](https://github.com/testcontainers/testcontainers-java/issues/11568), [MinIO timeline](https://ttlab.hopto.org/blog/2026-07-17-minio-archived-garage-seaweedfs-ceph-rgw?lang=en), [CNCF 2025 survey](https://www.cncf.io/announcements/2026/01/20/kubernetes-established-as-the-de-facto-operating-system-for-ai-as-production-use-hits-82-in-2025-cncf-annual-cloud-native-survey/), [OpenAI to acquire Astral](https://openai.com/index/openai-to-acquire-astral), [Prefect and Dagster](https://www.zenml.io/blog/dagster-vs-prefect.md), [MLOps Zoomcamp](https://datatalks.club/docs/courses/mlops-zoomcamp/)

Job-posting percentages are from our own count of 72 MLOps-titled postings on 28 Dec 2026: [mlops-tools-2026.html](../diagrams/mlops-tools-2026.html).
