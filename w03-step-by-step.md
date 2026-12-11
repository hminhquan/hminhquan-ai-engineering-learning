# Week 3 · Embeddings và tìm kiếm tài liệu theo dự án

Thực hành trên nhánh `week-03/w03-embedding-search`. Dùng [đề bài Week 3](assignments/W03_START_HERE.md) và [hướng dẫn assignment](W03_ASSIGNMENT_GUIDE.md) để đối chiếu tiêu chí. Bài này xây phần tìm kiếm của F01. Đầu ra là các đoạn tài liệu xếp hạng kèm nguồn, để Week 4 dùng làm bằng chứng khi trả lời.

```text
Ingest: manifest → đọc tài liệu → chia chunk → tạo embedding → lưu pgvector
Search: câu hỏi → tạo embedding → lọc dự án → xếp hạng theo cosine → trả top 5
```

## 1. Chuẩn bị môi trường

Từ thư mục gốc, dùng môi trường Python hiện có hoặc tạo `.venv` nếu chưa có. Đặt `OPENAI_API_KEY` trong `.env.local`. CLI chọn model embedding `text-embedding-3-small`.

```bash
git branch --show-current
python3 -m venv .venv  # Chỉ chạy nếu chưa có .venv
.venv/bin/python -m pip install -r requirements.txt
```

| Môi trường | Cách kết nối |
| --- | --- |
| Docker có sẵn | Chạy `docker compose up -d db`. Cấu hình mặc định dùng cổng `5432`. |
| PGlite đã dùng trên máy này | Dùng server ở cổng `55432`. Nếu đã chạy, dùng lại. Nếu chưa chạy và thư mục tạm còn tồn tại, mở terminal riêng và chạy `node /tmp/hminhquan-w03-db/server.mjs`. |

Với PGlite, đặt biến này trong terminal bạn sẽ chạy CLI:

```bash
export W03_DATABASE_URL=postgresql://training:training@127.0.0.1:55432/aibootcamp
```

Đặt lại biến khi chuyển sang terminal khác. PGlite trong lab lưu dữ liệu trong bộ nhớ. Việc chuyển nhánh Git không đổi dữ liệu đang nằm trong PGlite. Nếu dùng cùng PGlite cho cả hai tuần, lần ingest gần nhất quyết định file nguồn nào được lập chỉ mục.

## 2. Lập chỉ mục bằng `ingest`

```bash
.venv/bin/python -m scripts.week-03.retrieval ingest
```

Chương trình đọc 15 tài liệu từ [manifest](data/documents/manifest.json). Mỗi mục có `doc_id`, `project_id` và đường dẫn file. Văn bản được chia thành các chunk tối đa **600 token**, chồng lấn **100 token** nếu một trang dài hơn một chunk. Metadata ghi mã tài liệu, dự án, đường dẫn, số trang và khoảng vị trí ký tự trong văn bản đã trích xuất. Bảng `w03_chunks` lưu cả văn bản lẫn vector. [Mã ingest và chunking](app/services/retrieval.py) · [Schema](scripts/week-03/schema.sql)

Với bộ tài liệu ngắn của lab, kỳ vọng thấy **15 tài liệu, 15 chunk**. Lượt đầu trên cơ sở dữ liệu rỗng tạo embedding cho các chunk. Khi dữ liệu giữ nguyên, lượt ingest tiếp theo tái sử dụng embedding dựa trên mã băm nội dung và báo `Generated 0 embeddings`.

**Khi PGlite báo `DuplicatePreparedStatement`.** CLI trên nhánh Week 03 vẫn có thể gặp lỗi này khi ingest lại qua socket PGlite. Nếu bạn chỉ muốn thử search và bộ dữ liệu đã được nạp, có thể tiếp tục bước 3. Nếu muốn kiểm tra ingest lại trên cùng cơ sở dữ liệu, chạy CLI với cơ chế tự tạo prepared statement tắt cho lần chạy này:

```bash
.venv/bin/python - <<'PY'
import importlib
import sys
from unittest.mock import patch

cli = importlib.import_module("scripts.week-03.retrieval")
connect = cli.psycopg.connect
sys.argv = ["retrieval", "ingest"]
with patch.object(cli.psycopg, "connect", side_effect=lambda *args, **kwargs:
                  connect(*args, prepare_threshold=None, **kwargs)):
    cli.main()
PY
```

## 3. Tìm kiếm và đọc kết quả

```bash
W03_ALLOWED_PROJECTS=ALPHA .venv/bin/python -m scripts.week-03.retrieval search \
  --project ALPHA --question "What is the UAT sign-off date for Project Alpha?"
```

CLI kiểm tra `--project` có nằm trong `W03_ALLOWED_PROJECTS` trước khi tạo embedding cho câu hỏi. SQL dùng `WHERE project_id = ...` để giới hạn các chunk hợp lệ. Toán tử pgvector `<=>` tính cosine distance, và SQL xếp khoảng cách nhỏ nhất trước rồi lấy tối đa năm chunk.

Mở kết quả và tìm `REQ-01`. Đối chiếu `source`, `page` và `content` với tài liệu để thấy ngày `2026-11-20`. Trường `similarity` là `1 - cosine_distance`. Điểm càng cao thì vector càng gần về hướng. Câu hỏi được chấm theo mã tài liệu xuất hiện trong top 5, nên `REQ-01` có thể ở vị trí khác hạng nhất. [Nguồn REQ-01](data/documents/REQ-01_alpha_scope_and_acceptance.md)

## 4. Thử truy vấn ngoài phạm vi

Giữ cấu hình chỉ cho phép ALPHA nhưng yêu cầu tìm trong BETA:

```bash
W03_ALLOWED_PROJECTS=ALPHA .venv/bin/python -m scripts.week-03.retrieval search \
  --project BETA --question "What is the UAT sign-off date?"
```

Kết quả mong đợi là `Project is outside the configured search scope.` và lệnh kết thúc với mã lỗi. `W03_ALLOWED_PROJECTS` là phạm vi do người vận hành đặt cho CLI Week 3. Week 4 lấy phạm vi từ ánh xạ bearer token phía server.

## 5. Chạy kiểm thử và đánh giá

```bash
.venv/bin/python -m pytest -q tests/test_retrieval.py

W03_ALLOWED_PROJECTS=ALPHA,BETA,GAMMA \
  .venv/bin/python -m scripts.week-03.retrieval evaluate \
  --output evidence/week-03/retrieval-eval-practice.json
```

Evaluator dùng 20 câu hỏi trong [retrieval_gold.json](data/evaluation/retrieval_gold.json). Với mỗi câu, lấy số **ID tài liệu liên quan tìm thấy trong top 5** chia cho số **ID tài liệu liên quan trong gold**. Ví dụ, tìm được `REQ-01` ở hạng 4 khi gold chỉ yêu cầu `REQ-01` vẫn cho Recall@5 bằng 100%. Script lấy trung bình 20 câu, với mục tiêu ≥80%. Lệnh lưu một báo cáo thực hành riêng. [Báo cáo đã lưu](evidence/week-03/retrieval-eval.json)

Báo cáo đã lưu đạt **100% Recall@5**, hạng nhất đúng **4/20** và có **0/100** kết quả ngoài dự án được yêu cầu. Mỗi dự án chỉ có năm chunk trong bộ lab, nên top 5 có thể chứa toàn bộ tài liệu của dự án. Kết quả hạng nhất giúp bạn đọc thêm chất lượng xếp hạng.

**Lưu ý về PDF trên nhánh hiện tại.** Lần chạy kiểm thử khi viết hướng dẫn có 3 ca đạt và 1 ca lỗi. Manifest trên nhánh Week 03 đang trỏ `PM-05` vào bản TXT, trong khi `test_manifest_covers_all_formats_and_offsets` yêu cầu cả PDF, TXT và Markdown. Bản PDF có sẵn trong repo, và thay đổi sang PDF đã được thực hiện ở Week 4. [Manifest hiện tại](data/documents/manifest.json) · [Bộ kiểm thử](tests/test_retrieval.py)

## Tự kiểm tra trước khi quay lại Week 4

1. `ingest` chạy khi nào, còn `search` chạy khi nào?
2. Vì sao câu hỏi và chunk dùng cùng model embedding?
3. Nếu SQL lấy top 5 trước rồi mới lọc dự án thì kết quả có thể sai thế nào?
4. Nếu tài liệu đúng đứng hạng 4 và là tài liệu liên quan duy nhất, Recall@5 bằng bao nhiêu?
5. Week 4 dùng các trường nào từ kết quả tìm kiếm để tạo trích dẫn có thể đối chiếu?
