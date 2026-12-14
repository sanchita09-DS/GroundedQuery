# GroundedQuery AWS Production Deployment Guide

This guide describes how to deploy GroundedQuery to AWS using **ECR**, **ECS Fargate**, **private RDS PostgreSQL**, **S3** (MLflow artifacts), **AWS Secrets Manager**, **CloudWatch**, and an **Application Load Balancer (ALB)**.

> **Cost & safety notice:** Running RDS, NAT Gateway, ALB, and ECS Fargate incurs AWS charges. Do not create stack resources until you are ready to run and remember to follow the teardown steps afterwards.

## Architecture Overview

```mermaid
flowchart LR
    User[Browser] -->|HTTP/HTTPS| ALB[Application Load Balancer<br/>Public Subnets]
    ALB -->|:8501| UI[ECS Fargate: Streamlit UI<br/>Private Subnets]
    UI -->|Cloud Map DNS :8002<br/>Bearer Token| Agent[ECS Fargate: Agent API]
    UI -->|Cloud Map DNS :8001| Model[ECS Fargate: Model API]
    Agent -->|HTTPS via NAT| Groq[Groq Cloud LLM API]
    Agent -->|agent_ro / ops_ro<br/>TCP 5432| RDS[(Amazon RDS PostgreSQL 16<br/>Private Subnets Only)]
    Model -->|gq / TCP 5432| RDS
    Model -->|Cloud Map DNS :5000| MLflow[ECS Fargate: MLflow Server]
    MLflow -->|mlflow DB / TCP 5432| RDS
    MLflow -->|S3 API| S3[(S3 Artifacts Bucket)]
    SM[AWS Secrets Manager] -.injects secrets.-> Agent
    SM -.injects secrets.-> Model
    SM -.injects secrets.-> MLflow
    SM -.injects secrets.-> UI
    CW[CloudWatch Logs & Alarms] -.collects logs.-> UI
    CW -.collects logs.-> Agent
    CW -.collects logs.-> Model
    CW -.collects logs.-> MLflow
```

### Security Highlights
- **Private Database:** RDS PostgreSQL has `PubliclyAccessible: false` and sits in private subnets; its security group accepts port `5432` **only** from `ECSSecurityGroup`.
- **Internal Service Mesh:** `agent-api`, `model-api`, and `mlflow` are not exposed directly on the public ALB; Streamlit communicates with them over AWS Cloud Map (`*.groundedquery.local`) inside the VPC, and `AGENT_API_TOKEN` protects Agent API endpoints.
- **Secrets Manager:** `GROQ_API_KEY`, `AGENT_API_TOKEN`, `POSTGRES_PASSWORD`, `AGENT_RO_PASSWORD`, `OPS_RO_PASSWORD`, and `DATA_GOV_API_KEY` are injected into ECS containers at runtime via `secrets.valueFrom` — never baked into Docker images or Git.
- **Least-Privilege IAM:** `WebAndAgentTaskRole` has no S3 write permissions; `MlArtifactTaskRole` has S3 access scoped strictly to the GroundedQuery artifacts bucket.
- **Persistent MLflow:** Metadata lives in the `mlflow` database on RDS PostgreSQL, and model/reference artifacts live in encrypted S3.

## Required Environment Variables & Secrets

| Secret / Variable | Where Stored | Purpose |
|---|---|---|
| `POSTGRES_PASSWORD` | `groundedquery/prod/db-master` (Secrets Manager) | Owner (`gq`) password for ETL, dbt, MLflow backend, and Model API |
| `GROQ_API_KEY` | `groundedquery/prod/app-secrets` (Secrets Manager) | Groq Cloud API key for Text-to-SQL generation |
| `AGENT_API_TOKEN` | `groundedquery/prod/app-secrets` (Secrets Manager) | Shared bearer token between Streamlit UI and Agent API |
| `AGENT_RO_PASSWORD` | `groundedquery/prod/app-secrets` (Secrets Manager) | Password for read-only, gold-only `agent_ro` database role |
| `OPS_RO_PASSWORD` | `groundedquery/prod/app-secrets` (Secrets Manager) | Password for read-only, ops-only `ops_ro` database role |
| `OPS_READONLY_DATABASE_URL` | `groundedquery/prod/app-secrets` (Secrets Manager) | Full SQLAlchemy URL for `ops_ro` |
| `DATA_GOV_API_KEY` | `groundedquery/prod/app-secrets` (Secrets Manager) | Optional Agmarknet API key |

## Step-by-Step Deployment

### 1. Validate the CloudFormation template locally

```powershell
aws cloudformation validate-template --template-body file://deploy/aws/cloudformation.yaml
```

### 2. Deploy core infrastructure (services start at `DesiredCount: 0` until images are pushed)

```powershell
aws cloudformation deploy `
  --stack-name groundedquery-prod `
  --template-file deploy/aws/cloudformation.yaml `
  --capabilities CAPABILITY_IAM `
  --region ap-south-1
```

Inspect outputs (`AppEcrUri`, `MlflowEcrUri`, `DbtEcrUri`, `RdsEndpoint`, `DbMasterSecretArn`, `AppSecretsArn`, `PrivateSubnets`, `EcsSecurityGroupId`).

### 3. Build and push production container images to ECR

```powershell
$REGION = "ap-south-1"
$ACCOUNT = (aws sts get-caller-identity --query Account --output text)
aws ecr get-login-password --region $REGION | docker login --username AWS --password-stdin "$ACCOUNT.dkr.ecr.$REGION.amazonaws.com"

docker build -f docker/Dockerfile.prod.app -t "$ACCOUNT.dkr.ecr.$REGION.amazonaws.com/groundedquery-app:latest" .
docker push "$ACCOUNT.dkr.ecr.$REGION.amazonaws.com/groundedquery-app:latest"

docker build -f docker/Dockerfile.prod.mlflow -t "$ACCOUNT.dkr.ecr.$REGION.amazonaws.com/groundedquery-mlflow:latest" .
docker push "$ACCOUNT.dkr.ecr.$REGION.amazonaws.com/groundedquery-mlflow:latest"

docker build -f docker/Dockerfile.prod.dbt -t "$ACCOUNT.dkr.ecr.$REGION.amazonaws.com/groundedquery-dbt:latest" .
docker push "$ACCOUNT.dkr.ecr.$REGION.amazonaws.com/groundedquery-dbt:latest"
```

### 4. Populate AWS Secrets Manager values

Update `groundedquery/prod/app-secrets` with your real `GROQ_API_KEY`, a strong generated `AGENT_API_TOKEN`, `AGENT_RO_PASSWORD`, `OPS_RO_PASSWORD`, and the private RDS endpoint in `OPS_READONLY_DATABASE_URL`:

```powershell
aws secretsmanager put-secret-value `
  --secret-id groundedquery/prod/app-secrets `
  --secret-string '{
    "GROQ_API_KEY": "gsk_...",
    "AGENT_API_TOKEN": "CHANGE_TO_RANDOM_32_CHAR_TOKEN",
    "AGENT_RO_PASSWORD": "CHANGE_AGENT_RO_PASS",
    "OPS_RO_PASSWORD": "CHANGE_OPS_RO_PASS",
    "OPS_READONLY_DATABASE_URL": "postgresql+psycopg2://ops_ro:CHANGE_OPS_RO_PASS@<RDS_ENDPOINT>:5432/grounded",
    "DATA_GOV_API_KEY": "PASTE_YOUR_KEY_HERE"
  }'
```

### 5. Initialize schemas, read-only roles, data, dbt, and initial ML model via one-off ECS tasks

Start `mlflow` first (`desired-count 1`), then run one-off Fargate tasks in the private subnets using `jobs` and `dbt` task definitions:

1. Start MLflow service:
   ```powershell
   aws ecs update-service --cluster groundedquery-prod --service mlflow --desired-count 1
   ```
   *(First ensure the `mlflow` database, `bronze`/`silver`/`gold`/`ops` schemas, and `agent_ro`/`ops_ro` roles exist on RDS by running `scripts/init_local_db.sql` from a private ECS/bastion task or Python initializer using `DbMasterSecret`.)*
2. Run synthetic backfill: override `jobs` command to `["python", "-m", "ingestion.synthetic_backfill", "--days", "730"]`.
3. Run dbt: override `dbt` task command to `["seed"]`, then `["run"]`, then `["test"]`.
4. Train, promote, and batch-score: override `jobs` command sequentially to `["python", "-m", "ml.train"]`, `["python", "-m", "ml.promote"]`, `["python", "-m", "ml.predict_batch"]`.

### 6. Scale up application services

```powershell
aws ecs update-service --cluster groundedquery-prod --service model-api --desired-count 1
aws ecs update-service --cluster groundedquery-prod --service agent-api --desired-count 1
aws ecs update-service --cluster groundedquery-prod --service ui --desired-count 1
```

Open the `ApplicationUrl` output in your browser and verify the **System health** tab.

## Teardown Steps (Prevent Unexpected AWS Charges)

When finished with your demonstration, scale services down and delete the stack:

```powershell
# 1. Scale ECS services to 0
foreach ($svc in @("ui", "agent-api", "model-api", "mlflow")) {
  aws ecs update-service --cluster groundedquery-prod --service $svc --desired-count 0
}

# 2. Empty S3 artifact bucket and ECR repositories before stack deletion
$BUCKET = (aws cloudformation describe-stacks --stack-name groundedquery-prod --query "Stacks[0].Outputs[?OutputKey=='ArtifactsBucketName'].OutputValue" --output text)
aws s3 rm "s3://$BUCKET" --recursive
foreach ($repo in @("groundedquery-app", "groundedquery-mlflow", "groundedquery-dbt")) {
  aws ecr delete-repository --repository-name $repo --force
}

# 3. Delete the CloudFormation stack (note: RDS has DeletionPolicy: Snapshot; delete final snapshots if not needed)
aws cloudformation delete-stack --stack-name groundedquery-prod
aws cloudformation wait stack-delete-complete --stack-name groundedquery-prod
```
