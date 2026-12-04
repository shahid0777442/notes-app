# Notes Board on Kubernetes (KIND on AWS EC2)

Ek chhota Flask microservice (Notes Board) jo KIND cluster par chalta hai, aur in cheezon ka demo deta hai:

| Concept | File | Kya karta hai |
|---|---|---|
| Namespace | `k8s/00-namespace.yaml` | `notes-app` namespace me saare resources alag |
| ConfigMap | `k8s/01-configmap.yaml` | App settings (env vars) |
| PersistentVolumeClaim | `k8s/02-pvc.yaml` | Notes SQLite DB pod restart ke baad bhi bachi rahe |
| Job | `k8s/03-job-db-init.yaml` | Ek dafa DB table banata hai + pehla note |
| Deployment | `k8s/04-deployment.yaml` | 2 replicas, probes, rolling update |
| Service (NodePort) | `k8s/05-service.yaml` | Pods ke aage load balancer, port 30007 |
| Ingress (Traefik) | `k8s/06-ingress.yaml` | Port 80 par traffic, `notes.local` host |
| HPA | `k8s/07-hpa.yaml` | CPU 50% se upar → 2 se 5 pods |
| DaemonSet | `k8s/08-daemonset.yaml` | Har node par ek "node-agent" pod |

```
Browser ──► EC2 :80 ──► kind control-plane :30080 ──► Traefik ──► notes-service ──► notes-app pods (2..5)
                                                                                       │
                                                                                 PVC /data/notes.db
```

## Project structure

```
notes-app/
├── app/
│   ├── app.py               # Flask API + UI serve
│   ├── static/index.html    # Notes Board UI
│   ├── requirements.txt
│   ├── Dockerfile
│   └── .dockerignore
├── k8s/                     # Kubernetes manifests (number order me apply karein)
├── kind-config.yaml         # 1 control-plane + 2 workers, port mappings
├── traefik-values.yaml      # Ingress controller ki Helm settings
└── README.md
```

> **Ingress controller ke baare me:** community `ingress-nginx` project March 2026 me retire ho gaya (ab security fixes nahi aate), is liye yahan **Traefik** use kiya gaya hai.

---

## Step 1: EC2 instance launch karein

AWS Console → EC2 → **Launch instance**

- Name: `kind-cluster-ec2`
- AMI: **Ubuntu 22.04 / 24.04 LTS**
- Instance type: **t2.medium** (2 vCPU, 4 GB) — 3 nodes + Traefik + metrics-server ke liye minimum
- Storage: **20 GB** (default 8 GB images ke liye kam padti hai)
- Security group inbound:
  - SSH `22` — sirf apni IP
  - HTTP `80` — Ingress (main rasta)
  - Custom TCP `30007` — direct NodePort testing (optional)

```bash
chmod 400 mykey.pem
ssh -i mykey.pem ubuntu@<EC2_PUBLIC_IP>
```

## Step 2: Docker install

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y docker.io unzip
sudo systemctl enable --now docker
sudo usermod -aG docker $USER
newgrp docker          # ya logout/login
docker run --rm hello-world
```

## Step 3: kubectl, kind aur Helm install

```bash
# kubectl
curl -LO "https://dl.k8s.io/release/$(curl -L -s https://dl.k8s.io/release/stable.txt)/bin/linux/amd64/kubectl"
sudo install -m 0755 kubectl /usr/local/bin/kubectl && rm kubectl
kubectl version --client

# kind (fixed version — "latest" link kabhi kabhi badal jata hai)
curl -Lo ./kind https://kind.sigs.k8s.io/dl/v0.31.0/kind-linux-amd64
sudo install -m 0755 kind /usr/local/bin/kind && rm kind
kind version

# Helm (Traefik install karne ke liye)
curl -fsSL https://raw.githubusercontent.com/helm/helm/main/scripts/get-helm-3 | bash
helm version
```

## Step 4: Project EC2 par le jayein

Apne laptop se:

```bash
scp -i mykey.pem notes-app.zip ubuntu@<EC2_PUBLIC_IP>:~
```

EC2 par:

```bash
unzip notes-app.zip && cd notes-app
```

(Ya GitHub par push karke `git clone` karein.)

## Step 5: KIND cluster banayein

```bash
kind create cluster --config kind-config.yaml     # --config dena zaroori hai, warna port mappings nahi lagengi
kubectl cluster-info --context kind-notes-cluster
kubectl get nodes                                  # 3 nodes: control-plane + 2 workers, sab Ready
```

## Step 6: Docker image banayein aur cluster me load karein

KIND nodes khud Docker containers hain, is liye local image unhein `kind load` se deni padti hai (Docker Hub zaroori nahi):

```bash
docker build -t notes-app:v1 ./app
kind load docker-image notes-app:v1 --name notes-cluster
```

> Docker Hub use karna ho to: `docker tag notes-app:v1 <user>/notes-app:v1 && docker push <user>/notes-app:v1` aur manifests me image ka naam badal dein.
> **`:latest` tag mat use karein** — us par Kubernetes har dafa pull karne ki koshish karta hai aur local image wala setup `ErrImagePull` deta hai.

## Step 7: Namespace, ConfigMap, PVC aur DB-init Job

```bash
kubectl apply -f k8s/00-namespace.yaml
kubectl apply -f k8s/01-configmap.yaml -f k8s/02-pvc.yaml
kubectl apply -f k8s/03-job-db-init.yaml

kubectl get ns
kubectl get pvc -n notes-app                 # Job chalne ke baad "Bound"
kubectl wait --for=condition=complete job/notes-db-init -n notes-app --timeout=120s
kubectl logs job/notes-db-init -n notes-app  # "DB ready: /data/notes.db"
```

> Har command me `-n notes-app` likhne se bachna ho: `kubectl config set-context --current --namespace=notes-app`

## Step 8: Deployment aur Service

```bash
kubectl apply -f k8s/04-deployment.yaml -f k8s/05-service.yaml
kubectl rollout status deployment/notes-app -n notes-app
kubectl get pods,svc -n notes-app -o wide
```

Test (EC2 par ya browser me):

```bash
curl http://localhost:30007/api/info
```

Browser: `http://<EC2_PUBLIC_IP>:30007`

## Step 9: Traefik Ingress controller + Ingress

```bash
helm repo add traefik https://traefik.github.io/charts
helm repo update
helm install traefik traefik/traefik -n traefik --create-namespace -f traefik-values.yaml
kubectl get pods,svc -n traefik            # svc: NodePort 80:30080, 443:30443

kubectl apply -f k8s/06-ingress.yaml
kubectl get ingress -n notes-app
curl http://localhost/api/info
```

Browser: **`http://<EC2_PUBLIC_IP>`** — Notes Board khul jayega.

`notes.local` host se chalana ho to apne laptop ki hosts file me line daalein (Linux/Mac `/etc/hosts`, Windows `C:\Windows\System32\drivers\etc\hosts`):

```
<EC2_PUBLIC_IP>  notes.local
```

phir `http://notes.local`.

## Step 10: metrics-server + HPA

KIND me kubelet ke certificates self-signed hain, is liye `--kubelet-insecure-tls` lagana padta hai:

```bash
kubectl apply -f https://github.com/kubernetes-sigs/metrics-server/releases/latest/download/components.yaml
kubectl patch deployment metrics-server -n kube-system --type=json \
  -p '[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"}]'
kubectl rollout status deployment/metrics-server -n kube-system

kubectl top nodes                      # 1-2 minute baad numbers aane lagenge
kubectl apply -f k8s/07-hpa.yaml
kubectl get hpa -n notes-app           # TARGETS: cpu: 2%/50%
```

## Step 11: DaemonSet

```bash
kubectl apply -f k8s/08-daemonset.yaml
kubectl get ds,pods -n notes-app -l app=node-agent -o wide   # 3 pods, har node par ek
kubectl logs -n notes-app -l app=node-agent --prefix
```

---

## Step 12: Sab kuch test karein

**a) Notes CRUD** — UI me note add/delete karein.

**b) Persistence (PVC)** — pods delete karein, naye pods wahi notes dikhayenge:

```bash
kubectl delete pod -n notes-app -l app=notes-app
kubectl get pods -n notes-app -w        # naye pods ban rahe hain
```

Page refresh → notes wahin hain.

**c) Load balancing** — UI me **"Pod badal ke dekho"** button: dono pods ke naam ×count ke saath aayenge (port 80 / Ingress se behtar dikhta hai).

**d) HPA autoscaling** — ek terminal me:

```bash
kubectl get hpa -n notes-app -w
```

doosre me load bhejein (ya UI ka **"CPU load generate karo"** button kai dafa dabayein):

```bash
for i in $(seq 1 300); do curl -s "http://localhost/api/load?ms=800" >/dev/null & done; wait
```

1-2 minute me REPLICAS 2 → 3/4/5. Load khatam hone ke ~1 minute baad wapas 2.

**e) Self-healing** — `kubectl delete pod <pod-naam> -n notes-app` → Deployment fauran naya bana deta hai.

## Step 13: Rolling update aur rollback

```bash
# v2 build karein (UI me pod naam ke saath "· v2" dikhega)
docker build --build-arg APP_VERSION=v2 -t notes-app:v2 ./app
kind load docker-image notes-app:v2 --name notes-cluster

kubectl set image deployment/notes-app notes-app=notes-app:v2 -n notes-app
kubectl annotate deployment/notes-app -n notes-app kubernetes.io/change-cause="v2 release" --overwrite
kubectl rollout status deployment/notes-app -n notes-app
kubectl rollout history deployment/notes-app -n notes-app

# Wapas v1
kubectl rollout undo deployment/notes-app -n notes-app
kubectl rollout status deployment/notes-app -n notes-app
```

`maxUnavailable: 0` ki wajah se update ke dauran app band nahi hoti.

---

## Troubleshooting

| Masla | Wajah / Hal |
|---|---|
| Pod `ErrImagePull` / `ImagePullBackOff` | Image `kind load` nahi hui, ya tag `:latest` hai. Step 6 dobara chalayein. |
| PVC `Pending` | Normal hai jab tak koi pod use na kare (`WaitForFirstConsumer`). Job chalate hi `Bound` ho jayega. |
| Naye HPA pods `Pending` | Saare pods PVC wale node par jaate hain; node ka CPU/memory khatam. `kubectl describe pod` dekhein; `maxReplicas` kam karein. |
| HPA `<unknown>/50%` | metrics-server tayyar nahi ya insecure-tls patch nahi laga. Step 10 dekhein. |
| Browser me port 80 nahi khulta | Security group me 80 khula hai? Cluster `--config kind-config.yaml` ke saath bana tha? `docker ps` me `0.0.0.0:80->30080` hona chahiye. |
| `kubectl port-forward` bahar se nahi khulta | Wo sirf localhost par sunta hai; `--address 0.0.0.0` dein — magar Ingress/NodePort behtar hai. |

Useful:

```bash
kubectl get all -n notes-app
kubectl describe pod <naam> -n notes-app
kubectl logs -f deployment/notes-app -n notes-app
kubectl get events -n notes-app --sort-by=.lastTimestamp
```

## Cleanup

```bash
kind delete cluster --name notes-cluster
```

Aur kaam khatam ho to **EC2 instance Stop/Terminate** karein taake billing ruk jaye.

## Production (EKS) ki taraf

- SQLite + local-path PVC → **RDS/PostgreSQL** (multiple nodes par pods scale ho sakein)
- Local image → **ECR**
- Traefik NodePort → **AWS Load Balancer Controller** (ALB) ya Gateway API
- `kubectl apply` hath se → **GitHub Actions / ArgoCD** CI/CD
