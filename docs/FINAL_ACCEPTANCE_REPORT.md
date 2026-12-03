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

## Kiểm thử và phạm vi triển khai

| Môi trường | Đạt | Lỗi | Bỏ qua | Bằng chứng |
|---|---:|---:|---:|---|
| Windows, PostgreSQL và kho bàn giao riêng trên máy vận hành | 137 | 0 | 0 | Suite đầy đủ chạy trong 97,06 giây. Trình duyệt mở năm trang nội bộ, xác nhận 401 khi truy cập ẩn danh, dùng lại vé hoặc dùng phiên đã đăng xuất. |
| Ubuntu, PostgreSQL 16, checkout phân phối | 126 | 0 | 11 | 11 test cần chứng từ hoặc đầu vào riêng. Trình duyệt mở năm trang và kiểm tra viewport 390 px, bộ lọc, khôi phục kết nối. [Nhật ký CI](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/actions/runs/47130734418) |

Cùng job Linux đã build Docker và kiểm toàn bộ danh sách tệp trong image dưới cấu hình read-only và không có mạng. Workflow độc lập đã đối chiếu checksum của hai CSV phát hành. PR #13 đã merge vào Demo-1, sau đó PR #14 đã merge cùng cây Git vào main. PR #12 đã đóng vì main chứa workflow có cùng checksum. [PR V7 vào Demo-1](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/pull/13) · [Kiểm tra snapshot](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/actions/runs/47130734421) · [PR workflow vào main](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/pull/12)

Máy vận hành đã kiểm tra phát hành từ nguồn đã duyệt đến Azure PostgreSQL và truy vấn lại qua FastAPI. Thư viện public có 118 tham chiếu theo phiên bản, bản nghiên cứu có thêm tham chiếu tài chính theo biên nhận của nhóm. Mã chứng khoán và metadata kinh tế đủ quyền có thể chuyển cho đội thiết kế. Chi tiết kiểm định theo mã ngân hàng nằm trong ma trận riêng của nhóm.

## Phần còn chờ

| Hạng mục | Điều kiện để nghiệm thu |
|---|---|
| Lịch cloud độc lập máy cá nhân | Workflow đã có trên main. Quản trị viên gắn identity quyền tối thiểu, cấu hình môi trường được bảo vệ và runner có mạng được phép. Đối chiếu một lần dispatch và một lần chạy đúng cron trước khi chuyển lịch Windows. |
| Phạm vi tài chính và Drive | Nhóm có thể đọc gói đã cấp quyền trên máy nghiên cứu. Xử lý qua cloud và hiển thị rộng hơn cần biên nhận theo chủ dữ liệu và phiên bản. Quản trị viên OAuth thu hồi Desktop Client cũ sau khi client thay thế đã được kiểm tra. |
| Dữ liệu và chi phí | NIM và CAR thiếu thành phần tương thích. Giá thị trường có tần suất cuối ngày. Kiểm tra meter ưu đãi và số tiền thực thu khi Azure cập nhật hóa đơn. |

## Bàn giao

- [Hướng dẫn khởi động](../README.md), [hướng dẫn vận hành](HANDOVER.md), [quyền truy cập](SECURITY_HANDOVER.md) và [khôi phục](RECOVERY_GUIDE.md).
- [Ma trận dữ liệu](DATA_INTEGRATION_MATRIX.md), [schema PostgreSQL](DATABASE_SCHEMA.sql), [ERD](DATABASE_ERD.md), [từ điển](DATA_DICTIONARY.md) và [biên nhận backup](database/blob_publication.json).
- [Trạng thái tài nguyên và chi phí](CLOUD_ARCHITECTURE.md). Máy chủ B1ms và 32 GiB đã được phê duyệt với dự toán trước ưu đãi khoảng 21,06 USD mỗi 730 giờ. Spending limit đang bật. Chi phí thực trả và hạn mức ưu đãi còn lại cần đối chiếu khi hóa đơn cập nhật.
- Quyền đưa dữ liệu tài chính của nhóm lên cloud hoặc công bố ra ngoài vẫn cần xác nhận theo gói. NIM, CAR và các chỉ tiêu thiếu thành phần đúng định nghĩa giữ trạng thái thiếu dữ liệu.

[Checkpoint phát hành và điều kiện còn thiếu](COMPLETION_LEDGER.json) · [Bản ổn định trên main](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/pull/14)
