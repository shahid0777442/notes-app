# Notes Board on Kubernetes (KIND on AWS EC2) — Implementation Report

**Date of run:** 4 Dec 2026 · **Source code:** [github.com/shahid0777442/notes-app](https://github.com/shahid0777442/notes-app)

## Summary

The Notes Board Flask app was deployed on a 3-node KIND cluster on one AWS EC2 instance. 9 of 11 planned items were verified working. The Traefik ingress controller failed to install, so port 80 never served traffic. Because the HPA load test was sent to port 80, autoscaling was not shown scaling up.

What was verified working: cluster creation, image build and load, Namespace, ConfigMap, PVC, DB-init Job, Deployment, NodePort Service, metrics-server with HPA, DaemonSet, self-healing, rolling update and rollback. The app UI was also checked by running Flask directly on the instance (port 5000).

| Item | Value |
| --- | --- |
| Host | AWS EC2, us-east-1, Ubuntu 26.04.1 LTS, ~3.8 GiB RAM + 4 GiB swap |
| Tools | Docker, kubectl v1.37.3, kind v0.31.0, Helm v3.22.1 |
| Cluster | `notes-cluster`: 1 control-plane + 2 workers, Kubernetes v1.35.0 |
| App | Flask 3.1.3 on gunicorn 23.0.0, Python 3.12-slim image, SQLite on a PVC |

## Architecture

A browser reaches the app through the EC2 host's ports, which KIND maps into the control-plane node. Port 30007 goes straight to the NodePort Service and works; port 80 is meant to go through Traefik, which did not install.

![Deployed architecture](images/architecture.png)

The app pods share one SQLite database on the PVC, which the db-init Job prepared. The node-agent DaemonSet runs on every node, separately from the app.

| Folder or file | Contents |
| --- | --- |
| `app/` | `app.py` (Flask API), `static/index.html` (UI), `requirements.txt`, `Dockerfile` |
| `k8s/` | Manifests 00–08: Namespace, ConfigMap, PVC, Job, Deployment, Service, Ingress, HPA, DaemonSet |
| `kind-config.yaml` | 1 control-plane + 2 workers; host ports 80, 443 and 30007 mapped in |
| `traefik-values.yaml` | Helm values for the Traefik ingress controller |

## Environment setup

The instance was prepared with Docker, kubectl, kind and Helm, and the project was cloned from GitHub. The first instance had only 951 MiB of RAM and could not run the cluster (see Issues), so the work was repeated on a larger instance with 4 GiB of swap added.

1. **EC2 instance:** Ubuntu 26.04.1 LTS in us-east-1. Security group open for SSH (22), HTTP (80), 30007 and 5000.
2. **Clone the project:** `git clone https://github.com/shahid0777442/notes-app.git`
3. **Docker:** `sudo apt install -y docker.io`, enable the service, add `ubuntu` to the `docker` group.
4. **kubectl, kind, Helm:** installed from their official download links.
5. **Swap:** a 4 GiB `/swapfile`, made permanent in `/etc/fstab`.

**Figure 1.** Tool versions after installation

![Tool versions](images/fig01-tools.png)

**Figure 2.** Swap file created on the second instance

![Swap file](images/fig02-swap.png)

## Implementation and output

### 1. Create the KIND cluster

`kind create cluster --config kind-config.yaml` created `notes-cluster` with one control-plane and two worker nodes on Kubernetes v1.35.0. The nodes show `NotReady` for the first few seconds while the network plugin starts.

**Figure 3.** Cluster created with three nodes

![Cluster created](images/fig03-cluster.png)

### 2. Build the image and load it into the cluster

`docker build -t notes-app:v1 ./app` built the image in 13 steps. `kind load docker-image` then copied it to all three nodes, so no registry was needed.

**Figure 4.** Image built and loaded on every node

![Image build and load](images/fig04-image.png)

### 3. Namespace, ConfigMap, PVC and DB-init Job

The `notes-app` namespace, `notes-config` ConfigMap and `notes-data` PVC were created. The PVC stayed `Pending` until the Job used it, which is expected with KIND's `standard` storage class. The `notes-db-init` Job completed and printed `DB ready: /data/notes.db`.

**Figure 5.** Namespace created and the Job completed

![Namespace and Job](images/fig05-namespace-job.png)

### 4. Deployment and NodePort Service

The Deployment rolled out 2 of 2 replicas. Both pods landed on `notes-cluster-worker2`, the node that holds the PVC. The Service exposes port 80 as NodePort 30007. `curl http://localhost:30007/api/info` returned the serving pod's name and `"version":"v1"`.

**Figure 6.** Pods running and the API answering on NodePort 30007

![Deployment and Service](images/fig06-deploy-service.png)

### 5. metrics-server and HPA

metrics-server was installed and patched with `--kubelet-insecure-tls`. The first `kubectl top nodes` returned `Metrics API not available`; on the second run it showed CPU and memory for all three nodes. The HPA then read `cpu: 1%/50%` with 2 replicas.

**Figure 7.** Node metrics and the HPA reading CPU

![Metrics and HPA](images/fig07-metrics-hpa.png)

### 6. DaemonSet

The `node-agent` DaemonSet started one pod on each of the three nodes, including the control-plane. Each pod logs its node name and load average every 30 seconds.

**Figure 8.** One node-agent pod per node, with logs

![DaemonSet](images/fig08-daemonset.png)

### 7. Self-healing

Both app pods were deleted with `kubectl delete pod -l app=notes-app`. The Deployment created two replacements, which were `Running` and ready within 8 seconds. The Service endpoints moved to the new pod IPs (10.244.2.7 and 10.244.2.8).

**Figure 9.** Deleted pods replaced automatically

![Self-healing](images/fig09-selfheal.png)

### 8. Rolling update and rollback

Image `notes-app:v2` was built with `APP_VERSION=v2`, loaded, and set on the Deployment. The rollout replaced pods one at a time and finished successfully. `kubectl rollout history` listed revision 2 as `v2 release`. `kubectl rollout undo` then returned the Deployment to v1.

**Figure 10.** Update to v2, history, and rollback to v1

![Rolling update and rollback](images/fig10-rollout.png)

**Figure 11.** Final state of the namespace after the rollback

![kubectl get all](images/fig11-get-all.png)

### 9. App UI

The UI was checked by running Flask directly on the instance in a Python virtual environment (`DATA_DIR=./data python app.py`) and opening `http://98.92.49.114:5000`. The page loaded, reported `healthy`, and refreshed `/api/info` every 5 seconds. Because this run was outside Kubernetes, the Serving Pod card shows the EC2 hostname instead of a pod name.

**Figure 12.** Flask serving requests from the browser

![Flask log](images/fig12-local-flask.png)

**Figure 13.** Notes Board UI in the browser

![Notes Board UI](images/fig13-ui.png)

Figures 1–12 are rendered from the terminal log of this run, cropped to the relevant commands and output. Figure 13 is the browser screenshot taken during the run, cropped to the page content.

## Issues and fixes

Five problems came up. Three were fixed during the run. The Traefik install and the HPA scale-up test are still open.

| # | Problem | Cause | Fix | Status |
| --- | --- | --- | --- | --- |
| 1 | Cluster creation failed at "Joining worker nodes" with `failed while waiting for TLS bootstrap: context deadline exceeded` | The first instance had 951 MiB of RAM, too little for three Kubernetes nodes | Moved to an instance with ~3.8 GiB RAM (t2.medium class) and added 4 GiB of swap | Fixed |
| 2 | `kind create cluster` said `open kind-config.yaml: no such file or directory` | The command was run from the home folder, not `~/notes-app` | `cd ~/notes-app`, then run it again | Fixed |
| 3 | `helm install traefik` failed: `at '/service': additional properties 'type' not allowed` | Traefik Helm chart 40.x changed its Service settings to match Kubernetes syntax, so `traefik-values.yaml` no longer fits the newest chart | Pin the chart version: `helm install traefik traefik/traefik -n traefik --create-namespace -f traefik-values.yaml --version 39.0.9` ([chart 40.x discussion](https://community.traefik.io/t/upgrading-the-chart-40-x-from-39-0-9-will-block-any-ingress-traefik/30118)) | Open |
| 4 | `curl http://localhost/api/info` returned `Connection reset by peer`, and the HPA load test sent no real load | No ingress controller was running (issue 3), so nothing answered on port 80 | After issue 3 is fixed, rerun the load test, or send it to the NodePort: `curl http://localhost:30007/api/load?ms=800` | Open |
| 5 | First `kubectl top nodes` said `Metrics API not available` | metrics-server needs 1–2 minutes to collect its first metrics | Waited and ran it again | Fixed |

After the rollback, the HPA briefly showed `cpu: <unknown>/50%`. This is normal for about a minute while the new pods' metrics are collected.

## Results

| Component | Expected | Observed | Result |
| --- | --- | --- | --- |
| KIND cluster | 3 nodes | control-plane + 2 workers, v1.35.0 | Pass |
| Image | Built and on every node | `notes-app:v1` loaded on 3 nodes | Pass |
| Namespace / ConfigMap / PVC | Created, PVC bound | Created; PVC bound once the Job ran | Pass |
| DB-init Job | Completes once | `Complete 1/1` in 10 s, `DB ready` | Pass |
| Deployment | 2 ready replicas | `2/2` available | Pass |
| NodePort Service | API on port 30007 | JSON from `/api/info` | Pass |
| Traefik Ingress | App on port 80 | Install failed; connection reset | Fail |
| metrics-server + HPA | CPU read, 2–5 replicas | `cpu: 1%/50%`, 2 replicas | Pass |
| HPA scale-up | Replicas rise under load | Not shown; load went to port 80 | Not tested |
| DaemonSet | 1 pod per node | 3 pods on 3 nodes, logging | Pass |
| Self-healing | Deleted pods replaced | 2 new pods ready in 8 s | Pass |
| Rolling update / rollback | v1 → v2 → v1 without downtime | Both rollouts succeeded, history shows `v2 release` | Pass |
| App UI | Page loads and works | `healthy`, live stats (Flask run on port 5000) | Pass |

### Next steps

1. Reinstall Traefik with `--version 39.0.9`, then check `curl http://localhost/api/info` and `http://98.92.49.114` in a browser.
2. Rerun the HPA load test and capture `kubectl get hpa -n notes-app -w` showing replicas above 2.
3. Capture a browser screenshot of the UI served through the cluster, so the Serving Pod card shows pod names (`notes-app-…`) and the version.
4. Stop or terminate the EC2 instance when finished to stop billing.
