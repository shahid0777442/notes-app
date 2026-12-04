# Notes Board on Kubernetes (KIND on AWS EC2)

A small Flask microservice (Notes Board) running on a KIND (Kubernetes IN Docker) cluster on a single EC2 instance. It demonstrates these Kubernetes concepts:

| Concept | File | What it does |
|---|---|---|
| Namespace | `k8s/00-namespace.yaml` | Isolates all resources in the `notes-app` namespace |
| ConfigMap | `k8s/01-configmap.yaml` | App settings (environment variables) |
| PersistentVolumeClaim | `k8s/02-pvc.yaml` | Keeps the SQLite notes database across pod restarts |
| Job | `k8s/03-job-db-init.yaml` | Runs once to create the DB table and add a first note |
| Deployment | `k8s/04-deployment.yaml` | 2 replicas, health probes, rolling updates |
| Service (NodePort) | `k8s/05-service.yaml` | Load-balances across pods, exposed on port 30007 |
| Ingress (Traefik) | `k8s/06-ingress.yaml` | Routes traffic on port 80, plus the `notes.local` host |
| HPA | `k8s/07-hpa.yaml` | Scales from 2 to 5 pods when CPU goes above 50% |
| DaemonSet | `k8s/08-daemonset.yaml` | Runs one "node-agent" pod on every node |

```
Browser ──► EC2 :80 ──► kind control-plane :30080 ──► Traefik ──► notes-service ──► notes-app pods (2..5)
                                                                                       │
                                                                                 PVC /data/notes.db
```

📄 **[Implementation report with screenshots](docs/REPORT.md)** — what was deployed on AWS EC2, the output of each step, and the issues found. Also available as a [Word document](docs/Implementation_Report.docx).

## Output

The Notes Board running on the EC2 instance at `http://98.92.49.114:5000`, reporting `healthy` with live uptime and request counts:

![Notes Board UI running on EC2](docs/images/output-ui.png)

## Project structure

```
notes-app/
├── app/
│   ├── app.py               # Flask API + serves the UI
│   ├── static/index.html    # Notes Board UI
│   ├── requirements.txt
│   ├── Dockerfile
│   └── .dockerignore
├── k8s/                     # Kubernetes manifests (apply in numbered order)
├── kind-config.yaml         # 1 control-plane + 2 workers, port mappings
├── traefik-values.yaml      # Helm values for the ingress controller
├── docs/
│   ├── REPORT.md            # Implementation report
│   └── images/              # Report screenshots
└── README.md
```

## API

| Method | Path | Description |
|---|---|---|
| GET | `/` | Notes Board UI |
| GET | `/api/notes` | List all notes (newest first) |
| POST | `/api/notes` | Create a note: `{"text": "..."}` |
| DELETE | `/api/notes/<id>` | Delete a note |
| GET | `/api/info` | Pod name, app version, uptime, request count for this pod |
| GET | `/api/load?ms=800` | Burns CPU for the given time (for the HPA demo, max 2000 ms) |
| GET | `/healthz` | Liveness / readiness probe |

> **About the ingress controller:** the community `ingress-nginx` project was retired in March 2026 and no longer receives security fixes, so this project uses **Traefik** instead.

---

## Step 1: Launch an EC2 instance

AWS Console → EC2 → **Launch instance**

- Name: `kind-cluster-ec2`
- AMI: **Ubuntu 22.04 / 24.04 LTS**
- Instance type: **t2.medium** (2 vCPU, 4 GB) — the minimum for 3 nodes + Traefik + metrics-server
- Storage: **20 GB** (the default 8 GB is too small for the images)
- Security group inbound rules:
  - SSH `22` — your IP only
  - HTTP `80` — Ingress (main entry point)
  - Custom TCP `30007` — direct NodePort access for testing (optional)

```bash
chmod 400 mykey.pem
ssh -i mykey.pem ubuntu@<EC2_PUBLIC_IP>
```

## Step 2: Install Docker

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y docker.io git unzip
sudo systemctl enable --now docker
sudo usermod -aG docker $USER
newgrp docker          # or log out and back in
docker run --rm hello-world
```

## Step 3: Install kubectl, kind and Helm

```bash
# kubectl
curl -LO "https://dl.k8s.io/release/$(curl -L -s https://dl.k8s.io/release/stable.txt)/bin/linux/amd64/kubectl"
sudo install -m 0755 kubectl /usr/local/bin/kubectl && rm kubectl
kubectl version --client

# kind (pinned version — the "latest" link can change underneath you)
curl -Lo ./kind https://kind.sigs.k8s.io/dl/v0.31.0/kind-linux-amd64
sudo install -m 0755 kind /usr/local/bin/kind && rm kind
kind version

# Helm (used to install Traefik)
curl -fsSL https://raw.githubusercontent.com/helm/helm/main/scripts/get-helm-3 | bash
helm version
```

## Step 4: Get the project onto EC2

Clone it from GitHub:

```bash
git clone https://github.com/<your-username>/<your-repo>.git notes-app
cd notes-app
```

Or copy the zip from your laptop:

```bash
scp -i mykey.pem notes-app.zip ubuntu@<EC2_PUBLIC_IP>:~
# then on EC2:
unzip notes-app.zip && cd notes-app
```

## Step 5: Create the KIND cluster

```bash
kind create cluster --config kind-config.yaml     # --config is required, otherwise the port mappings are not applied
kubectl cluster-info --context kind-notes-cluster
kubectl get nodes                                  # 3 nodes: control-plane + 2 workers, all Ready
```

## Step 6: Build the Docker image and load it into the cluster

KIND nodes are themselves Docker containers, so a locally built image has to be loaded into them with `kind load` (no Docker Hub needed):

```bash
docker build -t notes-app:v1 ./app
kind load docker-image notes-app:v1 --name notes-cluster
```

> To use Docker Hub instead: `docker tag notes-app:v1 <user>/notes-app:v1 && docker push <user>/notes-app:v1`, then change the image name in the manifests.
> **Don't use the `:latest` tag** — Kubernetes always tries to pull `:latest` from a registry, so a locally loaded image fails with `ErrImagePull`.

## Step 7: Namespace, ConfigMap, PVC and DB-init Job

```bash
kubectl apply -f k8s/00-namespace.yaml
kubectl apply -f k8s/01-configmap.yaml -f k8s/02-pvc.yaml
kubectl apply -f k8s/03-job-db-init.yaml

kubectl get ns
kubectl get pvc -n notes-app                 # becomes "Bound" once the Job runs
kubectl wait --for=condition=complete job/notes-db-init -n notes-app --timeout=120s
kubectl logs job/notes-db-init -n notes-app  # "DB ready: /data/notes.db"
```

> To avoid typing `-n notes-app` every time: `kubectl config set-context --current --namespace=notes-app`

## Step 8: Deployment and Service

```bash
kubectl apply -f k8s/04-deployment.yaml -f k8s/05-service.yaml
kubectl rollout status deployment/notes-app -n notes-app
kubectl get pods,svc -n notes-app -o wide
```

Test it (on EC2 or in a browser):

```bash
curl http://localhost:30007/api/info
```

Browser: `http://<EC2_PUBLIC_IP>:30007`

## Step 9: Traefik ingress controller + Ingress

```bash
helm repo add traefik https://traefik.github.io/charts
helm repo update
# Pin chart 39.0.9: chart 40.x changed its Service values and rejects traefik-values.yaml
helm install traefik traefik/traefik -n traefik --create-namespace -f traefik-values.yaml --version 39.0.9
kubectl get pods,svc -n traefik            # svc: NodePort 80:30080, 443:30443

kubectl apply -f k8s/06-ingress.yaml
kubectl get ingress -n notes-app
curl http://localhost/api/info
```

Browser: **`http://<EC2_PUBLIC_IP>`** — the Notes Board opens.

To use the `notes.local` host, add this line to your laptop's hosts file (Linux/Mac `/etc/hosts`, Windows `C:\Windows\System32\drivers\etc\hosts`):

```
<EC2_PUBLIC_IP>  notes.local
```

then open `http://notes.local`.

## Step 10: metrics-server + HPA

KIND's kubelet certificates are self-signed, so metrics-server needs `--kubelet-insecure-tls`:

```bash
kubectl apply -f https://github.com/kubernetes-sigs/metrics-server/releases/latest/download/components.yaml
kubectl patch deployment metrics-server -n kube-system --type=json \
  -p '[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"}]'
kubectl rollout status deployment/metrics-server -n kube-system

kubectl top nodes                      # numbers appear after 1–2 minutes
kubectl apply -f k8s/07-hpa.yaml
kubectl get hpa -n notes-app           # TARGETS: cpu: 2%/50%
```

## Step 11: DaemonSet

```bash
kubectl apply -f k8s/08-daemonset.yaml
kubectl get ds,pods -n notes-app -l app=node-agent -o wide   # 3 pods, one per node
kubectl logs -n notes-app -l app=node-agent --prefix
```

---

## Step 12: Test everything

**a) Notes CRUD** — add and delete notes in the UI.

**b) Persistence (PVC)** — delete the pods; the new pods show the same notes:

```bash
kubectl delete pod -n notes-app -l app=notes-app
kubectl get pods -n notes-app -w        # watch the new pods come up
```

Refresh the page — the notes are still there.

**c) Load balancing** — click **"Pod badal ke dekho"** in the UI: it lists each pod that answered with a ×count (works best through port 80 / the Ingress).

**d) HPA autoscaling** — in one terminal:

```bash
kubectl get hpa -n notes-app -w
```

In another, send load (or click the UI's **"CPU load generate karo"** button several times):

```bash
for i in $(seq 1 300); do curl -s "http://localhost/api/load?ms=800" >/dev/null & done; wait
```

Within 1–2 minutes REPLICAS goes from 2 → 3/4/5, and back to 2 about a minute after the load stops.

**e) Self-healing** — `kubectl delete pod <pod-name> -n notes-app` → the Deployment immediately creates a replacement.

## Step 13: Rolling update and rollback

```bash
# Build v2 (the UI shows "· v2" next to the pod name)
docker build --build-arg APP_VERSION=v2 -t notes-app:v2 ./app
kind load docker-image notes-app:v2 --name notes-cluster

kubectl set image deployment/notes-app notes-app=notes-app:v2 -n notes-app
kubectl annotate deployment/notes-app -n notes-app kubernetes.io/change-cause="v2 release" --overwrite
kubectl rollout status deployment/notes-app -n notes-app
kubectl rollout history deployment/notes-app -n notes-app

# Roll back to v1
kubectl rollout undo deployment/notes-app -n notes-app
kubectl rollout status deployment/notes-app -n notes-app
```

Because of `maxUnavailable: 0`, the app stays up during the update.

---

## Troubleshooting

| Problem | Cause / fix |
|---|---|
| Pod in `ErrImagePull` / `ImagePullBackOff` | The image wasn't loaded with `kind load`, or the tag is `:latest`. Re-run Step 6. |
| PVC stuck in `Pending` | Normal until a pod uses it (`WaitForFirstConsumer`). It becomes `Bound` as soon as the Job runs. |
| New HPA pods stuck in `Pending` | All pods are scheduled on the node that holds the PVC, and that node is out of CPU/memory. Check `kubectl describe pod`; lower `maxReplicas`. |
| HPA shows `<unknown>/50%` | metrics-server isn't ready, or the insecure-tls patch wasn't applied. See Step 10. |
| Port 80 doesn't open in the browser | Is port 80 open in the security group? Was the cluster created with `--config kind-config.yaml`? `docker ps` should show `0.0.0.0:80->30080`. |
| `kubectl port-forward` isn't reachable from outside | It only listens on localhost; add `--address 0.0.0.0` — but the Ingress/NodePort is the better route. |

Useful commands:

```bash
kubectl get all -n notes-app
kubectl describe pod <name> -n notes-app
kubectl logs -f deployment/notes-app -n notes-app
kubectl get events -n notes-app --sort-by=.lastTimestamp
```

## Run locally without Kubernetes

```bash
cd app
pip install -r requirements.txt
DATA_DIR=./data python app.py      # http://localhost:5000
```

## Cleanup

```bash
kind delete cluster --name notes-cluster
```

When you're done, **stop or terminate the EC2 instance** so billing stops.

## Moving to production (EKS)

- SQLite + local-path PVC → **RDS / PostgreSQL**, so pods can scale across multiple nodes
- Locally loaded image → **Amazon ECR**
- Traefik on NodePort → **AWS Load Balancer Controller** (ALB) or Gateway API
- Manual `kubectl apply` → **GitHub Actions / Argo CD** for CI/CD

## Known limitation

KIND's default storage (local-path) creates the volume on a single node, so the scheduler places every notes-app pod on that same node. That's fine for a proof of concept, but it caps how far the HPA can scale on a t2.medium.
