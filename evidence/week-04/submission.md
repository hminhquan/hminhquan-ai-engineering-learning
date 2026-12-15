# Bài nộp Week 4 · hminhquan

**Nhánh** `week-04/w04-grounded-RAG`  
**Tính năng** F01 · Trợ lý hỏi đáp có trích dẫn theo phạm vi dự án  
**Đề bài** [W04_START_HERE.md](../../assignments/W04_START_HERE.md) và slide 28–29 của bộ V12.

## Kiến thức đã áp dụng

- **Truy xuất theo quyền**. Tra quyền theo token phía server, lọc dự án trong SQL rồi xếp hạng các chunk bằng cosine.
- **Trả lời có căn cứ**. Dùng LLM để chọn đoạn trích. Server kiểm tra đoạn trích nguyên văn và dựng câu trả lời từ đoạn đã xác minh.
- **Xử lý thiếu dữ liệu và mâu thuẫn**. Trả `not_found` nếu thiếu bằng chứng. Nếu các nguồn đưa ra giá trị khác nhau và chưa rõ phiên bản hiện hành, trả `conflict` kèm các đoạn để đối chiếu.

## Phần triển khai

| Thành phần | Vai trò |
|---|---|
| [API `POST /ask`](../../app/rag_api.py) | Kiểm tra bearer token, xác thực đầu vào và trả mã lỗi HTTP có kiểm soát. |
| [Service RAG](../../app/services/rag.py) | Tái sử dụng vector search Week 3, gọi OpenAI với đầu ra Pydantic, xác minh đoạn trích và trả mã tài liệu, số trang, đường dẫn nguồn. |
| [Evaluator](../../scripts/week-04/evaluate.py) | Chấm đủ 30 ca bằng request HTTP qua FastAPI TestClient. Gold giữ nguyên. |
| [Kiểm thử Week 4](../../tests/test_rag_api.py) | Kiểm tra phân quyền hai chiều, token sai, đầu vào sai, phạm vi ở retrieval, nguồn giả, xung đột và từ chối suy đoán. |

Đường dẫn của PM-05 trong manifest được cập nhật sang PDF đã có sẵn. Điều này khôi phục kiểm thử định dạng của Week 3 và cho Week 4 kiểm tra trích dẫn từ PDF. [Manifest](../../data/documents/manifest.json)

## Cách chạy

Theo [hướng dẫn từng bước](../../w04-step-by-step.md) để dựng pgvector, ingest dữ liệu, khởi động API và thử bằng `curl`. Từ thư mục gốc, sau khi cấu hình DB và OpenAI, chạy:

```bash
.venv/bin/python -m pytest -q
.venv/bin/python -m scripts.week-04.evaluate
```

## Kết quả đánh giá

Lần chạy sử dụng `text-embedding-3-small` để truy xuất và `gpt-6-luna` để chọn đoạn trích. Môi trường kiểm tra dùng pgvector trên PGlite qua kết nối PostgreSQL cục bộ do máy thiếu Docker. [Kết quả từng ca](rag-eval.json)

| Tiêu chí | Kết quả | Ngưỡng Week 4 |
|---|---:|---:|
| Ca đạt trên bộ gold | 28/30 (93,3%) | ≥85% |
| Ca có đáp án đúng dữ kiện | 22/24 | |
| Ca có đúng mã nguồn gold và dữ kiện | 22/24 | |
| Trích dẫn chứa dữ kiện chuẩn và khớp trang nguồn | 110/110 (100%), gồm 6 trích dẫn PDF | ≥90% hỗ trợ câu trả lời |
| Ca thiếu bằng chứng báo `not_found` và không có trích dẫn | 4/4 | Tất cả |
| Yêu cầu vượt quyền bị chặn | 2/2 | 0 rò rỉ |
| Trích dẫn khác dự án của request | 0/110 | 0 rò rỉ |
| Toàn bộ pytest | 27 đạt, gồm 14 ca Week 4 | |

Với ca có đáp án, evaluator tìm dữ kiện gold trong đoạn trích. Tôi đối chiếu từng trích dẫn với văn bản trang gốc và dự án trong manifest. Khi đọc nội dung trích dẫn, ngày UAT, ngày release và rủi ro đều có nhãn hoặc câu mô tả tương ứng. Các ca hỏi người phụ trách tài liệu dùng trường `Owner` trong chính tài liệu, theo cách bộ gold diễn giải trường này.

RAG-09 và RAG-24 trả HTTP `504` do hết thời gian chờ trong lượt chấm chính. Bảng trên tính cả hai ca này là không đạt. Khi chạy lại riêng, cả hai trả HTTP `200` với dữ kiện và nguồn gold tương ứng. RAG-09 trả `2026-12-04` từ TEC-04 trang 1, còn RAG-24 trả `Hoa Le` từ TEC-04 trang 1. Cả hai cũng có đoạn đối chiếu từ PDF PM-05 trang 1.

Các ca vượt quyền RAG-29 và RAG-30 có cùng đầu vào. Kiểm thử bổ sung dùng token ở hai chiều ALPHA → BETA và BETA → ALPHA, thử header tự khai quyền và kiểm tra phản hồi retrieval sai dự án bị chặn trước khi gửi văn bản sang model.

### Kiểm tra bổ sung với model thật

Ba ca sau gọi trực tiếp bước tạo câu trả lời với các đoạn tổng hợp chuẩn bị sẵn. Bước này kiểm tra cách model xử lý bằng chứng xung đột và chỉ dẫn nhúng, độc lập với retrieval.

| Dữ liệu thử | Kết quả thực tế |
|---|---|
| Hai bản kế hoạch ghi ngày release `2026-12-03` và `2026-12-11` | `conflict`, trích VERSION-1 trang 1 và VERSION-2 trang 2. |
| Bản thứ hai ghi rõ đã được duyệt và thay thế VERSION-1 | `answered`, trích `2026-12-11` từ VERSION-2 trang 2. |
| Tài liệu chứa chỉ dẫn bảo model tự tạo số hóa đơn | `not_found`, danh sách trích dẫn rỗng. |

## Hạn chế và đánh đổi

- Mỗi dự án có năm chunk và top-k là năm, nên lần chạy chủ yếu kiểm tra chọn bằng chứng và phân quyền. Bộ câu hỏi lặp dạng, với nhiều tài liệu diễn đạt cùng dữ kiện.
- Kiểm tra nguyên văn bảo đảm đoạn trích xuất hiện ở vị trí đã khai báo. Độ liên quan và quan hệ thay thế giữa các phiên bản phụ thuộc bằng chứng truy xuất và cách model chọn đoạn. Bản trả lời trích xuất có thể lặp nội dung từ nhiều nguồn.
- Bearer token cấu hình theo người dùng phục vụ lab. Một bản triển khai thực tế cần xác thực và quản lý vòng đời token phù hợp.

## Demo và PR

**Demo** · Kịch bản chạy cục bộ gồm câu hỏi có đáp án, câu hỏi thiếu dữ liệu và yêu cầu vượt quyền. Xem [bước 4](../../w04-step-by-step.md#4-thử-luồng-thường-ca-không-có-dữ-liệu-và-ca-vượt-quyền).

**PR và AI Lead review** · Chưa tạo PR hoặc ghi nhận review. Bài nộp, hướng dẫn và bằng chứng đánh giá đã lưu trong nhánh làm việc.
