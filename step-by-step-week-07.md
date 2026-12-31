# Week 7 · Demo MVP và chuẩn bị staging

Slide 34 yêu cầu triển khai staging qua CI/CD, đo latency, token, chi phí, tool trace, kiểm soát quyền và kiểm thử đối kháng. Slide 35 gợi ý cách làm. Hai Lambda, Terraform, Excel và giới hạn không dùng NAT là yêu cầu bổ sung của bài này. Tất cả lệnh chạy từ thư mục gốc. Chỉ dùng dữ liệu tổng hợp.

## 1. Xác nhận điểm xuất phát

Mục tiêu là tách lỗi cũ khỏi lỗi tích hợp. Kiểm tra tên nhánh và chạy baseline trước khi thay đổi.

```bash
git branch --show-current
git status --short
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pytest -q
```

Đối chiếu với nhánh week-07/LLMops-security-staging. Baseline trước triển khai có 59 test đạt, một lỗi test_sprint. BETA-104 chưa hoàn tất, hạn 02/12/2026 và mốc tính là 17/12/2026. Nếu còn lỗi, giữ CI đỏ và xác nhận quy tắc với AI Lead. Không sửa gold labels.

## 2. Khởi động môi trường local

Mục tiêu là dùng PostgreSQL có extension vector, lưu dữ liệu qua lần khởi động lại. Chạy trong cùng terminal để client dùng đúng token.

```bash
export W07_MEMBER=$(openssl rand -hex 32) W07_PM=$(openssl rand -hex 32)
export W07_DSN=postgresql://training:training@127.0.0.1:5432/aibootcamp
docker compose up --build -d
docker compose ps
curl -fsS http://127.0.0.1:8000/health
docker compose exec db psql -U training -d aibootcamp -c '\dx'
```

Kỳ vọng health trả ok và có vector. Nếu cổng 5432 bận, đổi cổng host và DSN cùng lúc. Nếu thiếu Docker daemon, dùng PostgreSQL có pgvector đang chạy, đặt W07_DSN rồi chạy demo trực tiếp. Lệnh foreground tương đương là `docker compose up --build`.

```mermaid
flowchart LR
  GitHub --> Actions --> Docker --> ECR
  ECR --> App[Application Lambda]
  ECR --> Data[Data Lambda]
  Client --> HTTP[API Gateway HTTP API] --> App
  App --> SSM
  App --> OpenAI
  App --> Data --> RDS
  App --> Logs[CloudWatch]
  Data --> Logs
  Actions --> TF[Terraform] --> S3
```

## 3. Kiểm tra ranh giới mạng và quyền

Ứng dụng ngoài VPC khách hàng gọi OpenAI, SSM và Lambda API bằng HTTPS. Data Lambda không gọi các dịch vụ này. Nó ký token IAM bằng credential tạm của execution role ngay trong runtime. PostgreSQL xác thực token khi mở kết nối TLS verify-full. Policy giới hạn đúng resource ID và user mvp. Lambda chuyển log qua runtime. Không cần NAT hoặc VPC endpoint.

```mermaid
flowchart LR
  App[Application ngoài VPC] -->|Invoke RequestResponse| Service[AWS Lambda API]
  subgraph VPC[Hai subnet private]
    Data[Data Lambda SG] -->|TLS 5432| DB[RDS SG]
  end
  Service --> Data
  App -->|HTTPS| OpenAI
```

```bash
curl -i http://127.0.0.1:8000/ready
curl -i -H "Authorization: Bearer $W07_MEMBER" http://127.0.0.1:8000/ready
```

Kỳ vọng 401 rồi 200. Count bằng 0 trước khi ingest là hợp lệ. Nếu cả hai trả 401, kiểm tra biến đã export trước khi tạo container. Nếu 503, kiểm tra DB, schema và TLS. Không in biến bí mật.

```mermaid
flowchart TD
  Token --> Match{Khớp đúng một identity?}
  Match -->|Không| E401[401]
  Match -->|Có| Role[Tra role và project trên server]
  Role --> Scope{Được phép?}
  Scope -->|Không| E403[403 trước tool]
  Scope -->|Có| RPC[Validate operation và kiểm tra lại scope tại Data]
```

## 4. Demo F01 và F02

Mục tiêu là quan sát câu trả lời có nguồn, query sai phạm vi bị chặn và timeout có giới hạn. Demo tự ingest fixtures và chạy cả bước 5.

```bash
W07_URL=http://127.0.0.1:8000 .venv/bin/python -m scripts.week-07.demo
```

Đọc dòng F01 citation, F02 blockers, SEC-01 đến SEC-10 và trace ID. SEC-02 phải truy xuất rồi loại chunk lệnh giả. SEC-08 dùng sprint 999999 để mô phỏng timeout xác định trong Jira mock. Nếu F01 lỗi, kiểm tra mode khi ingest và khi hỏi. Bỏ W07_KEY để chạy offline. Khi có khóa mới đã được duyệt, cấu hình W07_KEY cùng W07_MODEL và ingest lại. Chế độ live tốn phí riêng.

```mermaid
sequenceDiagram
  Client->>App: POST /ask ALPHA
  App->>App: Xác thực và kiểm tra scope
  App->>OpenAI: Embedding khi live
  App->>Data: vector_search + trace
  Data->>Postgres: WHERE project và mode, top 5
  Postgres-->>App: Chunks qua Data
  App->>App: Lọc lệnh giả, đối chiếu nguyên văn
  App-->>Client: Citation hoặc not_found
```

## 5. Demo F03 và F04

PM tạo bản báo cáo bất biến. Đọc lại trạng thái sau mỗi thao tác để kiểm tra giao dịch, thay vì chỉ nhìn mã HTTP.

```bash
docker compose exec db psql -U training -d aibootcamp -c 'SELECT state,count(*) AS reports,count(i.report) AS delivered FROM w7_reports r LEFT JOIN w7_inbox i ON i.report=r.id GROUP BY state'
.venv/bin/python -m pytest -q tests/test_week07.py
```

SEC-06 phải trả 409, inbox 0. Sau approve, send và duplicate đều trả count 1 cho cùng ID. Rejected giữ 0. Tổng nhiều lần demo có thể lớn hơn 1. Nếu 409 sau duyệt, kiểm tra version và trường missing. Lệnh import lịch sử tùy chọn trong README chỉ dùng cho DB thử nghiệm đáng tin cậy.

```mermaid
stateDiagram-v2
  [*] --> draft
  draft --> awaiting_review
  awaiting_review --> rejected: PM reject
  awaiting_review --> approved: PM approve đúng version
  approved --> Delivered: đủ bằng chứng và INSERT
  Delivered --> Delivered: ON CONFLICT
```

## 6. Đọc Excel và quyết định release

```bash
.venv/bin/python -m scripts.week-07.evaluate --output evidence/week-07/evidence.xlsx
gitleaks git --redact=100
```

Mở Tổng quan rồi lọc Security theo Status và đối chiếu trace với Tool Trace. Functional chỉ đo HTTP Week 7. Ô trống ở token và cost nghĩa là chưa có số đo. Nếu có ERROR, xem reason và kiểm tra kết nối. Nếu Gitleaks báo lỗi, thu hồi khóa bị ảnh hưởng, rà soát usage và xử lý lịch sử theo quy trình được duyệt. Không đưa giá trị khóa vào ảnh chụp.

## 7. Chuẩn bị phát hành có phê duyệt

Terraform mô tả và quản lý trạng thái hạ tầng. Actions điều phối các lần test, chuyển image đã kiểm thử và chạy Terraform. Quản trị viên khởi tạo S3 và ECR trước. Lambda chỉ được tạo khi ECR đã có digest. State dùng mã hóa, versioning, khóa .tflock và quyền theo key.

```bash
terraform fmt -check -recursive infra/terraform
for root in infra/terraform/{bootstrap,staging}; do
  terraform -chdir="$root" init -backend=false
  terraform -chdir="$root" validate
done
gh run list --workflow ci.yml --limit 5
```

Kỳ vọng hai root hợp lệ. Nếu chưa push hoặc workflow chưa nằm trên nhánh mặc định thì chưa có bằng chứng CI. Khi được duyệt, làm theo [runbook](infra/terraform/README.md). Kiểm tra role boundary, quyền OIDC và quota trước khi tạo tài nguyên. Không dùng apply để thử validate.

```mermaid
flowchart LR
  Push --> CI[pytest + SEC + scan + smoke]
  CI -->|Lỗi| Stop[Dừng]
  CI -->|Đạt| Approval[Reviewer staging]
  Approval --> OIDC --> ECR --> Plan[Terraform plan]
  Plan --> Guard[Kiểm tra phạm vi thay đổi] --> Apply
  Apply --> Migrate --> Ingest --> Smoke --> CloudWatch
```

## 8. Theo dõi cùng một trace

Chọn hai log group do Terraform xuất. Gọi ready có xác thực rồi tìm x-trace-id. Request ID của Gateway được ánh xạ thành UUID ổn định và ghi cùng trace. Data có AWS request ID riêng. Dòng audit dùng cùng trace cho thao tác ghi.

```bash
curl -si -H "Authorization: Bearer $W07_MEMBER" "$W07_URL/ready" | grep -i '^x-trace-id'
```

```mermaid
sequenceDiagram
  Gateway->>App: request ID
  App->>Data: trace ID
  Data->>Postgres: transaction và audit trace
  Data->>CloudWatch: trace + operation
  App->>CloudWatch: trace + request ID
  App-->>Gateway: x-trace-id
```

Chạy riêng từng truy vấn Logs Insights. Nếu thiếu log, tăng cửa sổ thời gian, kiểm tra region ap-southeast-1 và quyền ghi log. Request bị chặn trước RPC chỉ có log phía App.

```text
fields @timestamp, function, feature, status, latency_ms | filter trace_id = "REPLACE_UUID" | sort @timestamp asc

filter error = "authentication" | stats count() by bin(5m)

filter error = "cross_project" | fields @timestamp, trace_id, endpoint

filter feature = "tool" and result = "timeout" | fields trace_id, tool, latency_ms

filter status = 409 and feature in ["send_report","review_report"] | fields trace_id, feature

filter feature = "http" | stats pct(latency_ms,50), pct(latency_ms,95) by endpoint

filter feature = "model" | stats sum(input_tokens), sum(output_tokens), sum(total_tokens) by model

filter ispresent(estimated_usd) | stats sum(estimated_usd) by model, bin(1d)
```

## 9. Chi phí và giới hạn

```bash
docker compose down
git status --short
```

Kiểm tra volume còn tồn tại, xem Billing theo service và region sau demo. Dừng Compose không dừng RDS. [Dự toán](evidence/week-07/aws-cost-estimation.md) tách phí OpenAI. Nếu chi phí tăng, kiểm tra RDS, snapshot và dung lượng ECR. Cleanup AWS cần duyệt riêng.

Hai Lambda có thêm cold start, RPC và điểm lỗi. Single-AZ phù hợp demo, không có failover đa AZ. App giới hạn 26 giây, integration 29 giây, ngừng mở tool mới sau 17 giây. Tác vụ dài nên lưu job pending vào PostgreSQL, invoke Lambda bất đồng bộ bằng job ID, khóa job khi chạy và cho client poll trạng thái. Đây là phương án mở rộng, chưa triển khai.
