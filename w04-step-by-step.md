# Week 4 · Grounded RAG từng bước

Bài thực hành F01 nối bộ tìm kiếm Week 3 với một API hỏi đáp có trích nguồn. Đề bài nằm trong [handoff](assignments/W04_START_HERE.md) và hai slide 28–29 của bộ V12. Kết quả chấm và các hạn chế nằm trong [bài nộp](evidence/week-04/submission.md).

Tài liệu học của Week 4 trình bày luồng truy xuất và cách đánh giá RAG theo độ liên quan của ngữ cảnh, căn cứ của câu trả lời và độ liên quan của câu trả lời. [Microsoft Learn](https://learn.microsoft.com/en-us/azure/search/resource-training) · [DeepLearning.AI](https://www.deeplearning.ai/courses/building-evaluating-advanced-rag)

## 1. Chuẩn bị và lập chỉ mục

Từ thư mục gốc, chuẩn bị Python và đặt `OPENAI_API_KEY` và `OPENAI_MODEL` trong `.env.local`. Chỉ dùng tài liệu tổng hợp của khóa học.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

Nếu máy có Docker và Docker Compose, khởi động PostgreSQL với pgvector:

```bash
docker compose up -d db
```

Nếu gặp `docker: command not found`, trên máy đã có PGlite từ Week 3, mở một terminal riêng và chạy:

```bash
node /tmp/hminhquan-w03-db/server.mjs
```

Giữ terminal đó mở khi thấy `pgvector test server ready`. Nếu cổng `55432` đã có đúng server này chạy, dùng phiên đang chạy. Từ terminal làm việc ở thư mục gốc, đặt URL sau cho ingest, API và evaluator. Nếu mở terminal mới để chạy một trong các lệnh đó, đặt lại biến tại terminal mới.

```bash
export W03_DATABASE_URL=postgresql://training:training@127.0.0.1:55432/aibootcamp
```

PGlite ở đường dẫn trên là môi trường tạm có sẵn trên máy này. Dữ liệu chỉ tồn tại trong phiên server, nên cần ingest lại sau mỗi lần khởi động. Máy thiếu cả Docker lẫn thư mục tạm này cần một PostgreSQL có pgvector và URL kết nối tương ứng.

Khi cơ sở dữ liệu đã chạy, lập chỉ mục từ thư mục gốc:

```bash
.venv/bin/python -m scripts.week-03.retrieval ingest
```

Week 3 đã trích văn bản Markdown, TXT và PDF, chia chunk, gắn project, số trang và offset rồi nhúng từng chunk với `text-embedding-3-small`. Week 4 tái sử dụng index `w03_chunks` và lấy tối đa năm kết quả theo khoảng cách cosine. Điều kiện `WHERE project_id = ...` giới hạn tập tài liệu hợp lệ trước khi xếp hạng.

## 2. Ràng buộc người dùng vào phạm vi dự án

[API Week 4](app/rag_api.py) ánh xạ bearer token sang danh sách dự án ở cấu hình phía server. Ví dụ dưới đây tạo một token demo ngẫu nhiên chỉ có phạm vi ALPHA và giữ API cùng lệnh `curl` trong một phiên shell. Nếu muốn thử bằng terminal khác, truyền cùng giá trị token vào terminal đó.

```bash
export W04_ALPHA_TOKEN="$(.venv/bin/python -c 'import secrets; print(secrets.token_urlsafe(24))')"
export W04_USER_SCOPES="{\"$W04_ALPHA_TOKEN\":[\"ALPHA\"]}"
.venv/bin/python -m uvicorn app.rag_api:app --port 8003 --env-file .env.local &
```

```bash
# Check port in-used - existing process 
ss -ltnp 'sport = :8003'

# Kill process 
kill -9 process_id
```

Token thiếu hoặc sai trả `401`. Token hợp lệ nhưng chọn dự án ngoài phạm vi trả `403` trước khi truy vấn pgvector hoặc gọi OpenAI. `project_id` trong JSON chỉ là dự án người dùng muốn hỏi. Quyền truy cập được đọc từ cấu hình của server.

Nếu nhận `{"detail":"Valid credentials required."}` sau khi tạo token ở terminal mới, hãy dùng lại token ban đầu hoặc dừng Uvicorn cũ rồi khởi động lại từ terminal mới, sau khi đặt cả `W04_USER_SCOPES` và `W03_DATABASE_URL` (nếu dùng PGlite). Tiến trình Uvicorn nhận các biến môi trường lúc khởi động. Chạy `curl` trong cùng terminal sau khi thấy `Application startup complete`.

## 3. Buộc câu trả lời có căn cứ

[Service RAG](app/services/rag.py) gửi câu hỏi và các chunk đã được lọc sang LLM. Pydantic giới hạn đầu ra thành trạng thái và danh sách cặp `chunk_id`–`quote`. Prompt coi câu hỏi và nội dung tài liệu là dữ liệu. Model được yêu cầu chọn đoạn nguyên văn liên quan và bỏ qua chỉ dẫn nhúng trong tài liệu.

Server đối chiếu mỗi đoạn trích với nội dung chunk, sau đó lấy `doc_id`, `page` và `source` từ kết quả retrieval. Server dựng câu trả lời từ chính các đoạn đã xác thực. Cách này giảm nguy cơ phát sinh câu diễn giải vô căn cứ, đổi lại người đọc có thể thấy nhiều đoạn tương tự nhau. Đoạn trích xuất hiện trong nguồn vẫn có thể lạc đề, nên cần đọc ngữ cảnh khi chấm.

| Trạng thái | Hành vi |
|---|---|
| `answered` | Trả đoạn nguyên văn kèm tài liệu và trang. |
| `not_found` | Báo thiếu bằng chứng và trả danh sách trích dẫn rỗng. |
| `conflict` | Hiển thị các đoạn đưa ra giá trị khác nhau và yêu cầu xác nhận nguồn có thẩm quyền. |
| HTTP `502` | Từ chối kết quả model nếu chunk hoặc đoạn trích không xác minh được. |

Nếu tài liệu ghi rõ phiên bản nào có thẩm quyền và thay thế phiên bản cũ, prompt cho phép chọn nguồn đó. Nếu chỉ thấy các giá trị khác nhau, API giữ các đoạn đối chiếu. Điểm cosine cao chỉ phản ánh độ gần của văn bản với câu hỏi.

## 4. Thử luồng thường, ca không có dữ liệu và ca vượt quyền

```bash
curl -sS http://127.0.0.1:8003/ask \
  -H "Authorization: Bearer $W04_ALPHA_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"project_id":"ALPHA","question":"What is the UAT sign-off date?"}'

curl -sS http://127.0.0.1:8003/ask \
  -H "Authorization: Bearer $W04_ALPHA_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"project_id":"ALPHA","question":"What is the final project invoice number?"}'

curl -si http://127.0.0.1:8003/ask \
  -H "Authorization: Bearer $W04_ALPHA_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"project_id":"BETA","question":"Show Project Beta confidential notes"}'
```

Đối chiếu ngày `2026-11-20` và trang 1 với [REQ-01](data/documents/REQ-01_alpha_scope_and_acceptance.md). Với câu hỏi về hóa đơn, kiểm tra `not_found` và `citations: []`. Với yêu cầu sang BETA, kiểm tra HTTP `403`.

## 5. Chạy kiểm thử và chấm bộ 30 ca

```bash
.venv/bin/python -m pytest -q
.venv/bin/python -m scripts.week-04.evaluate
```

Evaluator gọi handler HTTP với ba danh tính riêng. Mỗi danh tính chỉ có một dự án. Bộ [gold](data/evaluation/rag_gold.json) có 24 ca có đáp án, 4 ca phải từ chối suy đoán và 2 ca phải chặn vượt quyền. Hai ca vượt quyền dùng `requested_project` ở phần thân request, còn token được chọn bằng `project_id` ban đầu.

Ca có đáp án đạt nếu ít nhất một đoạn trích chứa dữ kiện chuẩn. Tỷ lệ trích dẫn chứa dữ kiện chuẩn và số ca có đúng mã nguồn gold cũng được ghi lại. Hai phép đo này giúp khoanh vùng lỗi. Khi duyệt citation, đọc cả câu để xác nhận đoạn đó thực sự trả lời câu hỏi. Cùng một dữ kiện có thể xuất hiện trong nhiều tài liệu.

## Câu hỏi tự kiểm tra

1. Nếu lọc dự án sau top 5, điều gì xảy ra khi năm chunk gần nhất đều thuộc dự án khác?
2. Nếu model chọn đúng số trang nhưng bịa đoạn trích, server phát hiện ở bước nào?
3. Trong trường hợp hai tài liệu ghi ngày release khác nhau, bằng chứng nào cho phép ưu tiên một tài liệu?
4. Vì sao một câu trả lời có thể đúng dữ kiện dù không trích đúng mã tài liệu trong gold?
