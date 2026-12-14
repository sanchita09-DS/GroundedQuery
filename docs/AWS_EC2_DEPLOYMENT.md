# GroundedQuery Low-Cost AWS EC2 Deployment Guide

This guide deploys GroundedQuery on a **single `t3.small` EC2 instance** (Ubuntu 24.04 LTS, `x86_64`) in **`ap-south-1` (Mumbai)** using **Docker Compose** and **Caddy**, avoiding ECS Fargate, RDS, NAT Gateway, and Application Load Balancer (ALB).

> **Cost & Security Notice:** Do not launch EC2 resources until you are ready to run. Always stop or terminate the instance when finished. Never commit `.env` or API keys to Git.

## Architecture

- **Public Entrypoint:** Caddy (`:80` / `:443`) reverse-proxies to Streamlit UI (`:8501`).
- **Internal Docker Network Only (no host ports exposed):**
  - `agent_api` (`:8002`) — FastAPI Text-to-SQL with Groq Cloud LLM (`LLM_PROVIDER=groq`) and `AGENT_API_TOKEN` bearer auth
  - `model_api` (`:8001`) — FastAPI champion model serving
  - `mlflow` (`:5000`) — MLflow tracking & Model Registry with persistent `mlartifacts` volume
  - `postgres` (`:5432`) — PostgreSQL 16 (`grounded` & `mlflow` DBs, `agent_ro` & `ops_ro` roles) with persistent `pgdata` volume
- **Excluded to fit 2 GB RAM:** Apache Airflow and local Ollama.

## 1. Launch EC2 Instance (`ap-south-1`)

In the AWS Console (EC2 → **ap-south-1 Mumbai**):
1. **AMI:** Ubuntu Server 24.04 LTS (HVM), `64-bit (x86)`
2. **Instance type:** `t3.small` (2 vCPU, 2 GB RAM)
3. **Key pair:** Create or select an `.pem` key pair (or use EC2 Instance Connect).
4. **Network:** Default VPC, public subnet, **Auto-assign public IP: Enable**.
   *(Do NOT allocate an Elastic IP unless needed—AWS charges for Elastic IPs when an instance is stopped.)*
5. **Security Group inbound rules:**
   - `HTTP` (TCP `80`) from `0.0.0.0/0`
   - `HTTPS` (TCP `443`) from `0.0.0.0/0` (only needed if configuring a domain in `PUBLIC_SITE`)
   - `SSH` (TCP `22`) from **My IP** only
   - **Do NOT** open ports `5000`, `5432`, `8001`, `8002`, or `8501`.
6. **Storage:** `20 GiB` `gp3` EBS root volume (`Delete on termination: Yes`).

## 2. Copy Project & Run Bootstrap on EC2

SSH into the instance and clone your repository:

```bash
git clone <YOUR_REPO_URL> GroundedQuery
cd GroundedQuery
bash deploy/ec2/bootstrap_ec2.sh
```

On the first run, `bootstrap_ec2.sh` installs Docker, creates a 2 GB swap file, and generates `.env` (`chmod 600`) with random database passwords and `AGENT_API_TOKEN`.

Edit `.env` and add your `GROQ_API_KEY` (and optionally `PUBLIC_SITE=<EC2_IP>.nip.io` for automatic HTTPS):

```bash
nano .env
```

Re-run the bootstrap script to build images, initialize PostgreSQL, run `dbt`, train/promote the ML model, and start all services:

```bash
bash deploy/ec2/bootstrap_ec2.sh
```

## 3. Verify Health & Public URL

1. Open `http://<EC2_PUBLIC_IP>` (or `https://<PUBLIC_SITE>` if configured) in your browser.
2. Check all 3 tabs:
   - **Ask the data** — run a sample question and verify SQL grounding.
   - **Price forecast** — request a next-week forecast.
   - **System health** — click **Refresh health checks** and confirm `Agent API`, `Forecast model service`, `Pipeline, promotion, and drift records`, and `Recent agent audit events` are `ok`.
3. Optional CLI check on the EC2 host:
   ```bash
   docker compose -f docker-compose.prod.yml ps
   ```

## 4. Estimated Cost Risks (`ap-south-1`)

| Resource | Approximate Cost | Notes |
|---|---|---|
| `t3.small` EC2 | ~$0.022/hr (~$16/mo if 24/7) | **$0/hr compute when stopped** |
| 20 GB `gp3` EBS | ~$1.60–$2.00/mo | Billed even while stopped until terminated |
| Data transfer out | First 100 GB/mo free | Standard AWS free allowance |
| Groq Cloud API | Separate from AWS | Uses your Groq account quota |

## 5. Pause & Safe Teardown

### Pause Between Demos (keeps database & MLflow artifacts, stops compute billing)
```bash
aws ec2 stop-instances --region ap-south-1 --instance-ids <INSTANCE_ID>
```
When restarted (`start-instances`), containers with `restart: unless-stopped` come back automatically:
```bash
aws ec2 start-instances --region ap-south-1 --instance-ids <INSTANCE_ID>
```

### Complete Teardown ($0 ongoing AWS charges)
1. Terminate the EC2 instance:
   ```bash
   aws ec2 terminate-instances --region ap-south-1 --instance-ids <INSTANCE_ID>
   ```
2. Verify in the AWS Console (**EC2 → Volumes, Snapshots, Elastic IPs**) in `ap-south-1` that no unattached EBS volumes, snapshots, or Elastic IPs remain.
