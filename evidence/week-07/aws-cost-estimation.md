# Singapore staging cost estimate

Reference date 2026-12-30. USD before taxes, credits and free tiers.
One always-on Single-AZ PostgreSQL instance, 730 hours/month and 168 hours/week.
10,000 HTTP requests and 20,000 total Lambda invocations averaging one second
at 1 GiB. The second invocation is a planning average. Some requests never
reach Data, others perform multiple operations. Hourly amounts are amortized.

| Resource | Unit USD | Quantity/month | USD/hour | USD/week | USD/month |
|---|---:|---:|---:|---:|---:|
| RDS db.t4g.small | 0.051/h | 730 h | 0.05100 | 8.568 | 37.230 |
| gp3 | 0.138/GB-month | 20 GB | 0.00378 | 0.635 | 2.760 |
| Lambda x86 | 0.0000166667/GB-s | 20,000 | 0.00046 | 0.077 | 0.3333 |
| Lambda requests | 0.20/million | 0.02 million | 0.0000055 | 0.00092 | 0.004 |
| HTTP API | 1.25/million | 0.01 million | 0.000017 | 0.00288 | 0.0125 |
| ECR | 0.10/GB-month | 2 GB | 0.000274 | 0.046 | 0.200 |
| CloudWatch Standard ingest | 0.70/GB | 0.1 GB | 0.000096 | 0.016 | 0.070 |
| S3 Standard | 0.025/GB-month | 0.01 GB | 0.00000034 | 0.000058 | 0.00025 |
| IAM, isolated VPC, standard SSM | assumed zero base fee | standard throughput | 0 | 0 | 0 |
| **Estimated total** | | | **0.05563** | **9.35** | **40.61** |

Source data from the AWS regional price lists for
[RDS](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonRDS/current/ap-southeast-1/index.csv),
[Lambda](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AWSLambda/current/ap-southeast-1/index.csv),
[HTTP API](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonApiGateway/current/ap-southeast-1/index.csv),
[ECR](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonECR/current/ap-southeast-1/index.csv),
[CloudWatch](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonCloudWatch/current/ap-southeast-1/index.csv)
and [S3](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonS3/current/ap-southeast-1/index.csv).
The current links change over time. RDS compute SKU EGTBSGEA54PMU4UD and
gp3 SKU FXXDJWB23UZKQHCN. The regional list includes micro at 0.025/h.
[AWS IAM DB guidance](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/UsingWithRDS.IAMDBAuth.html)
calls for roughly 300–1000 MiB of additional memory. Small provides more
headroom. Verify actual orderability, memory use and CPU credits before sizing.

**Alternative only.** A single NAT gateway would add 730 times its hourly
rate, processed GB times the regional processing rate, public IPv4 and
applicable transfer fees. At illustrative unverified rates of 0.059/h,
0.059/GB, 1 GB and 0.005/h per IPv4, the extra would be 46.78/month.
Check [VPC pricing](https://aws.amazon.com/vpc/pricing/) before comparison.
The deployed design budget above includes no NAT or paid endpoints.

Excluded variable items include data transfer, cross-AZ traffic, S3 requests
and old versions, Logs Insights scans, retained log bytes, snapshots,
surplus CPU credits, KMS requests, CI storage and OpenAI. Live model spend
requires actual usage and dated input/output rates. No OpenAI charges were
measured. Review Billing by service, then follow the [cleanup runbook](../../infra/terraform/README.md#4-rollback-and-cleanup).
