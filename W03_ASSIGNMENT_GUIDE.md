# Week 03 — Hướng dẫn thực hành Embeddings và Semantic Search

## 1. Xác định mục tiêu và tiêu chí đạt

Tuần 3 xây dựng phần tìm kiếm tài liệu cho F01. Người dùng đưa vào một câu hỏi
và mã dự án. Chương trình trả về tối đa 5 đoạn liên quan kèm nguồn để người dùng
đọc và kiểm tra. Ví dụ, với câu hỏi về ngày ký duyệt UAT của dự án ALPHA, kết quả
cần dẫn về đoạn chứa thông tin trong tài liệu của ALPHA. Phần dùng các đoạn này
để tạo câu trả lời bằng mô hình sẽ được phát triển ở Week 4.

Đọc [handoff Week 3](assignments/W03_START_HERE.md) và slide 26–27 trong
[Slide Package V12](TMA_AI_Engineering_Fast_Track_Member_Package_v12_Self_Learning_Ready.pptx).
Hai bài học được chỉ định là *Vector Databases* của DeepLearning.AI và
*Retrieval* của OpenAI.

| Tiêu chí | Cách kiểm tra |
|---|---|
| Lập chỉ mục đủ 15 tài liệu | Kiểm tra số `doc_id` phân biệt sau khi ingest |
| Metadata nhất quán | Chạy lại với cùng dữ liệu, kiểm tra nguồn, trang và vị trí đoạn |
| Recall@5 ≥ 80% trên 20 câu hỏi | Đối chiếu `doc_id` thu được với nhãn chuẩn |
| Không truy xuất chéo dự án trái phép | Thử một dự án ngoài quyền và kiểm tra phạm vi các đoạn trả về |
| Giải thích các lựa chọn | Trình bày kích thước đoạn, phần chồng lấn, top 5 và cosine similarity |

## 2. Phân biệt tài liệu cần lập chỉ mục và dữ liệu dùng để chấm

| Dữ liệu | Mục đích |
|---|---|
| [`data/documents/`](data/documents/) | Tài liệu giả lập thuộc ALPHA, BETA và GAMMA. Nội dung được đọc, chia đoạn và tạo embedding. |
| [`manifest.json`](data/documents/manifest.json) | Danh sách 15 tài liệu, ánh xạ `doc_id`, `project_id` và đường dẫn nguồn. PM-05 trỏ tới bản PDF, còn bản TXT gốc vẫn dùng để tham khảo. |
| [`retrieval_gold.json`](data/evaluation/retrieval_gold.json) | 20 câu hỏi có nhãn. Dùng `question` để tìm kiếm, `project_id` để giới hạn phạm vi và `relevant_doc_ids` để chấm. Giữ nguyên nhãn. |
| [`security_cases.json`](data/evaluation/security_cases.json) | Ví dụ giúp thiết kế test âm, như yêu cầu truy xuất tài liệu của dự án khác. |

Ví dụ `RET-01` hỏi ngày ký duyệt UAT của ALPHA. Script gửi câu hỏi để tạo
vector tìm kiếm, truy vấn trong ALPHA và sau đó mới kiểm tra xem `REQ-01` có
xuất hiện trong kết quả hay không. Trường `expected_fact` cho biết thông tin
tham chiếu trong tài liệu. Chỉ số Week 3 hiện chấm theo ID tài liệu.

## 3. Chuẩn bị môi trường và chạy ingest

Làm việc trên nhánh `week-03/w03-embedding-search`. Từ thư mục gốc của repo,
cài dependency vào môi trường Python của dự án và khởi động PostgreSQL có
pgvector.

```bash
.venv/bin/python -m pip install -r requirements.txt
docker compose up -d db
```

Đặt `OPENAI_API_KEY` trong file `.env.local` được Git bỏ qua. Nếu dùng
PostgreSQL khác với cấu hình Docker Compose, đặt `W03_DATABASE_URL` trỏ đến
database có pgvector. Lần kiểm chứng đã lưu dùng PGlite và pgvector trên máy
local vì Docker chưa có sẵn.

```bash
.venv/bin/python -m scripts.week-03.retrieval ingest
```

Lệnh ingest thực hiện theo thứ tự sau.

1. Đọc manifest rồi mở từng file. Với PDF, đọc theo trang. Với TXT hoặc
   Markdown, chương trình gán trang quy ước là `1`.
2. Chia văn bản thành các đoạn khoảng **600 token**, với **100 token chồng lấn**
   giữa các đoạn. Một đoạn đủ dài giữ được ngữ cảnh. Phần chồng lấn giảm khả năng
   một thông tin bị tách ở ranh giới, đồng thời làm tăng lượng dữ liệu cần lưu.
3. Gắn metadata gồm ID tài liệu, ID dự án, đường dẫn nguồn, số trang, vị trí bắt
   đầu và vị trí kết thúc. Ví dụ, đoạn từ vị trí 10 đến 40 tương ứng
   `text[10:40]` trong văn bản đã trích xuất.
4. Dùng `text-embedding-3-small` để đổi văn bản thành vector số. PostgreSQL
   lưu văn bản, metadata và vector 1.536 chiều theo [schema SQL](scripts/week-03/schema.sql).
5. Dùng mã băm nội dung để tái sử dụng vector cũ nếu đoạn văn giữ nguyên.
   Chạy lại lệnh ingest trên cùng database và cùng bộ tài liệu để kiểm tra
   số embedding mới bằng `0`.

Xem phần triển khai tại [`app/services/retrieval.py`](app/services/retrieval.py).

## 4. Tìm tài liệu và thử giới hạn quyền truy cập

```bash
W03_ALLOWED_PROJECTS=ALPHA .venv/bin/python -m scripts.week-03.retrieval search \
  --project ALPHA --question "What is the UAT sign-off date for Project Alpha?"
```

Vector của câu hỏi được tạo bằng cùng model đã dùng khi ingest. PostgreSQL
lọc các đoạn thuộc ALPHA, sắp xếp theo **cosine distance** tăng dần và lấy tối
đa 5 đoạn. Cosine so sánh hướng của hai vector. Khoảng cách càng nhỏ thì
`similarity = 1 - distance` càng lớn. Mỗi kết quả cho phép bạn kiểm tra
`doc_id`, `project_id`, `source`, `page` và nội dung đoạn.

Thử đổi `--project ALPHA` thành `--project BETA`, giữ
`W03_ALLOWED_PROJECTS=ALPHA`. Kết quả mong đợi là yêu cầu bị từ chối trước
khi tạo embedding. Lệnh CLI lấy phạm vi từ cấu hình của người vận hành.
Nếu sau này mở HTTP API cho người dùng, phạm vi cần lấy từ danh tính đã xác thực.

## 5. Chạy test, đo Recall@5 và đọc báo cáo

```bash
.venv/bin/python -m pytest -q tests/test_retrieval.py

W03_ALLOWED_PROJECTS=ALPHA,BETA,GAMMA \
  .venv/bin/python -m scripts.week-03.retrieval evaluate \
  --output evidence/week-03/retrieval-eval-practice.json
```

Test cục bộ kiểm tra đủ định dạng, vị trí đoạn và từ chối truy vấn sai phạm vi.
Lệnh đánh giá thật sử dụng OpenAI credit. Đường dẫn `--output` ở trên giữ
riêng lượt thực hành để có thể đối chiếu với kết quả đã lưu.

Công thức cho một câu hỏi là **số ID tài liệu liên quan tìm thấy trong top 5
chia cho tổng số ID tài liệu liên quan trong nhãn chuẩn**. Hai đoạn thuộc
cùng một tài liệu chỉ tính một ID. Script tính trung bình tỷ lệ của 20 câu.
Với `RET-01`, nếu `REQ-01` xuất hiện ở hạng 4, Recall@5 của ca vẫn là
`1/1 = 100%`.

[Kết quả đã lưu](evidence/week-03/retrieval-eval.json) đạt **Recall@5 = 100%**,
với **0/100 đoạn nằm ngoài dự án được yêu cầu**. Mỗi dự án có đúng 5 đoạn, nên
top 5 có thể chứa toàn bộ các đoạn trong dự án. Tài liệu chuẩn chỉ đứng hạng
nhất ở **4/20 câu**. Khi trình bày, dùng cả hai số để giải thích khả năng tìm
thấy tài liệu và chất lượng xếp hạng.

## 6. Chuẩn bị PR và demo

Nộp mã ingest và query, schema SQL, báo cáo đánh giá và kết quả test theo
[mẫu PR](evidence/weekly_pr_template.md). Có thể dùng
[bản nháp Week 3](evidence/week-03/submission.md) để chuẩn bị nội dung.

Trong demo, chạy ingest, tìm câu UAT của ALPHA, chỉ vào nguồn và trang, rồi thử
truy vấn BETA với phạm vi chỉ có ALPHA. Cuối cùng, mở báo cáo để giải thích
Recall@5 và kết quả hạng nhất. Sau demo, lấy review từ AI Lead.

## Câu hỏi tự kiểm tra

1. Vì sao phải tạo embedding cho câu hỏi bằng cùng model đã dùng cho tài liệu?
2. Nếu một sự kiện nằm giữa hai đoạn, phần chồng lấn giúp ích thế nào?
3. Điều gì xảy ra nếu lấy top 5 của toàn bộ database rồi mới lọc dự án?
4. Nếu tài liệu duy nhất có liên quan đứng hạng 4, Recall@5 là bao nhiêu?
5. Vì sao Recall@5 đạt 100% trong lần chạy này dù chỉ 4/20 câu có tài liệu chuẩn ở hạng nhất?
