# Scalable RAG & vLLM Serving Platform on AWS EKS

An end-to-end **RAG + LLM Inference** platform deployed on **AWS EKS** using **Terraform**, **IRSA (OIDC)**, **ECR**, **S3**, **Helm**, **ArgoCD (GitOps)**, **GitHub Actions CI**, **Qdrant (`StatefulSet` + `gp3` EBS `PVC`)**, **FastAPI**, **HPA**, **ALB Ingress**, and **Prometheus/Grafana**.

> **Why CPU (`m7i-flex.large`) instead of GPU?**
> This project was built on an AWS account without GPU quota (`g5`/`g6`), so all inference was intentionally engineered and tuned for **x86 Intel Sapphire Rapids CPU nodes (`m7i-flex.large`, 2 vCPU, 8 GiB RAM)** using **AWQ 4-bit quantization** + **GQA (`Qwen2.5-1.5B-Instruct-AWQ`)** and **vLLM CPU backend**. Running under tight compute constraints made benchmarking, memory profiling, and chunked-prefill tuning critical.

---

## Architecture

![Architecture Diagram](docs/architecture.svg)

---

## Tech Stack & Kubernetes Design

| Layer | Component | Purpose |
| :--- | :--- | :--- |
| **IaC & Network** | Terraform (`vpc.tf`, `eks.tf`) | VPC (2 AZs, Public/Private Subnets, Single NAT Gateway), EKS `v1.32` with 3x `m7i-flex.large` nodes |
| **Security (IAM)** | OIDC + 3x IRSA Roles (`irsa.tf`) | Zero static keys: `vllm-s3-sa` (S3 read), `ebs-csi-controller-sa` (EBS volumes), `aws-load-balancer-controller` (ALB) |
| **LLM Serving** | `vllm` (`Deployment` + `ReplicaSet`) | 2 Replicas of `Qwen2.5-1.5B-Instruct-AWQ`, `initContainer` syncs 1.5 GiB weights from S3 to `emptyDir` |
| **Vector DB** | `qdrant` (`StatefulSet` + `gp3` `PVC`) | Persistent `10Gi` EBS volume via EBS CSI Driver; isolated from `vllm` nodes via `podAntiAffinity` |
| **RAG API & UI** | `rag-api` (FastAPI + `fastembed`) | `BAAI/bge-small-en-v1.5` (ONNX, no PyTorch), `/ingest`, `/ingest-file` (`.txt`/`.pdf`), `/query`, and built-in Web UI |
| **Autoscaling** | `HorizontalPodAutoscaler` (`autoscaling/v2`) | Scales `rag-api` from `1 -> 3` replicas at `60%` CPU utilization (verified at `389%` under 12-worker load) |
| **Ingress** | AWS Load Balancer Controller (ALB) | Internet-facing ALB in Public Subnets with `idle_timeout=300s` routing HTTP `:80` to `rag-api:8080` |
| **CI/CD & GitOps** | GitHub Actions + ECR + ArgoCD | On push to `apps/rag-api/**`, CI builds & pushes `<sha>` to ECR, bumps `values.yaml`, and ArgoCD auto-syncs |
| **Observability** | `kube-prometheus-stack` + Metrics Server | Cluster/Pod metrics + `/metrics` scraping (`TTFT`, `ITL`, `TPOT`, `kv_cache_usage_perc`, `prefix_cache_hits_total`) |

---

## Benchmarks & Optimization Results

### 1. vLLM Chunked Prefill Tuning (20 Concurrent Streaming Requests, ~250-token Prompts)

| Metric | `max_num_batched_tokens=2048` *(No Chunking)* | `max_num_batched_tokens=512` *(Tuned 🏆)* | Improvement |
| :--- | :---: | :---: | :---: |
| **Wall Time** | 155.85s | **64.37s** | **2.42x faster** |
| **Aggregate Throughput** | 2.69 tok/s | **6.54 tok/s** | **2.43x higher** |
| **TTFT (Avg)** | 128.59s | **34.61s** | **3.72x lower** |
| **TTFT (P90 / P95 / P99)** | 132.8s / 132.8s / 132.8s | **39.8s / 39.8s / 39.8s** | **3.34x lower** |
| **ITL Per-Token (Avg / P99)** | 1096.3ms / 1293.4ms | **1081.2ms / 1143.3ms** | **Lower tail jitter** |
| **TPOT (Avg / P95)** | 1140.3ms / 2041.7ms | **1131.5ms / 1634.6ms** | **1.25x lower P95** |

**Key Takeaway:** Without chunking (`2048`), simultaneous prefills saturated CPU cache and memory bandwidth, stalling TTFT above 2 minutes. Tuning `max_num_batched_tokens=512` enabled smooth interleaving of prefill and decode steps across both CPU replicas.

### 2. KV Cache Efficiency (GQA + Prefix Caching)
- **KV Cache Allocation:** `1.0 GiB` per pod (`37,376` tokens capacity; ~`28 KB/token` thanks to GQA).
- **Live Peak under 20 Concurrent Requests (`14` active running, `2` momentarily waiting for prefill budget):**
  - **KV Cache Usage:** **`5.50%`** (`94.5%` headroom remaining)
  - **Prefix Cache Hits:** **`3,328` cached tokens**
  - **Preemptions:** **`0`**
- **Sizing Insight:** On `2 vCPU` nodes, compute saturates well before KV cache memory fills up; migrating to `g5.xlarge` (A10G) or `c7i.4xlarge` directly unlocks the remaining 94.5% KV cache concurrency.

### 3. RAG API HPA Autoscaling Verification
- **Load:** 12 parallel workers sending `POST /ingest` batches for 65 seconds (`702` batches = `7,020` embedded chunks).
- **Result:** CPU utilization hit **`389% / 60%`**, triggering `SuccessfulRescale` events **`1 -> 2 -> 3` replicas** within 30 seconds.

---

## Repository Structure

```text
.
├── .github/workflows/ci-rag-api.yml   # GitHub Actions CI -> ECR -> GitOps tag bump
├── apps/rag-api/                      # FastAPI RAG service + Web UI + Dockerfile
├── docs/architecture.svg              # System architecture diagram
├── gitops/
│   ├── apps/                          # ArgoCD Application manifests (vllm, qdrant, rag-api)
│   └── charts/                        # Helm charts (vllm, qdrant, rag-api)
├── k8s-addons/                        # gp3 StorageClass, ArgoCD & Monitoring Helm values
└── terraform/                         # VPC, EKS, S3, ECR, OIDC & IRSA definitions
```

---

## Quick Reproduction

```powershell
# 1. Provision AWS Infrastructure (VPC, EKS, S3, ECR, OIDC, IRSA)
cd terraform
terraform init
terraform apply

# 2. Configure kubectl
aws eks update-kubeconfig --region us-east-1 --name llm-rag-eks

# 3. Apply gp3 StorageClass & Install Core Add-ons (Metrics Server, ArgoCD, Monitoring, ALB Controller)
kubectl apply -f ../k8s-addons/gp3-storageclass.yaml

# 4. Deploy GitOps Applications via ArgoCD
kubectl apply -f ../gitops/apps/
```
