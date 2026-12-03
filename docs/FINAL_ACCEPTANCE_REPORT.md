# BIZMATH V7 · Nghiệm thu phiên bản bàn giao

**READY WITH DOCUMENTED EXTERNAL LIMITATIONS.** Bản phân phối phục vụ dữ liệu kinh tế qua PostgreSQL và FastAPI. Bộ tài chính của nhóm chạy trên máy vận hành qua API xác thực. Các số đếm dưới đây là kết quả kiểm tra ngày 03/12/2026.

| Hạng mục | Bằng chứng nghiệm thu |
|---|---|
| Dữ liệu kinh tế | 5.229 quan sát thuộc 36 chuỗi. MVP có 5.053 quan sát, supporting có 176. Trong tổng số có 66 quan sát ngành. 7/17 P0 đạt tần suất production, thêm 3 mục có fallback năm. |
| PostgreSQL | Bản phát hành công khai nạp 5.433 hàng nghiệp vụ. Kiểm tra số liệu giữa SQLite, PostgreSQL 16 local và Azure, đối chiếu 25 route và kiểm quyền reader. |
| Azure Blob và khôi phục | Snapshot kinh tế có 117 mục. Gói backup PostgreSQL và tài liệu schema có 16 object, 522.410 byte. Tải từ Blob, đối chiếu SHA-256, phục hồi vào database trống và kiểm 12 bảng. API sau restore trả đủ 5.229 quan sát. Lập lại phương án upload cùng backup cho delta 0 byte. |
| Giao diện | Đã mở năm trang bằng trình duyệt trên bản public và bản nội bộ. Đã thử lại một kỳ phát hành cũ bằng hai client SSE. Có 21 quan sát thay đổi và bộ lọc được giữ qua lần cập nhật. |
| Xác thực | Trang nghiên cứu kiểm thành viên, gói bàn giao và thời hạn phiên. Kiểm thử có truy cập ẩn danh, vé dùng một lần, đăng xuất và từ chối dùng lại. Dữ liệu nghiên cứu NHNN và tài chính nội bộ được giữ ngoài Azure và GitHub. |
| Lịch local | Windows Task Scheduler giữ lịch 22:15 ICT. Lần kích hoạt theo yêu cầu lúc 21:20 ICT có mã thoát 0, PostgreSQL trả NO_CHANGE với 0 hàng ghi. Một nhánh nhập BCTC còn chờ đầu vào đạt kiểm định. |
| Drive | OAuth chỉ đọc đã refresh và kiểm cả hai thư mục. Thử tiếp tục một PDF sau mốc 8 MiB, đối chiếu checksum và chạy lại với 0 byte nội dung cần tải. Credential và receipt nội bộ nằm trên máy vận hành. |
| Cloud | Workflow đối chiếu snapshot đã chạy trên Linux ở [PR #12](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/pull/12). Để thực thi định kỳ từ cloud còn cần workflow ở nhánh mặc định, danh tính có quyền trên tài nguyên đã duyệt và đường mạng hợp lệ tới PostgreSQL. Duy trì lịch Windows đến khi có log chạy theo lịch cloud. |

## Bàn giao

- [Hướng dẫn khởi động](../README.md), [hướng dẫn vận hành](HANDOVER.md), [quyền truy cập](SECURITY_HANDOVER.md) và [khôi phục](RECOVERY_GUIDE.md).
- [Ma trận dữ liệu](DATA_INTEGRATION_MATRIX.md), [schema PostgreSQL](DATABASE_SCHEMA.sql), [ERD](DATABASE_ERD.md), [từ điển](DATA_DICTIONARY.md) và [biên nhận backup](database/blob_publication.json).
- [Trạng thái tài nguyên và chi phí](CLOUD_ARCHITECTURE.md). Máy chủ B1ms và 32 GiB đã được phê duyệt. Chi phí thực trả và hạn mức ưu đãi còn lại cần đối chiếu khi hóa đơn cập nhật.
- Quyền đưa dữ liệu tài chính của nhóm lên cloud hoặc công bố ra ngoài vẫn cần xác nhận theo gói. NIM, CAR và các chỉ tiêu thiếu thành phần đúng định nghĩa giữ trạng thái thiếu dữ liệu.
