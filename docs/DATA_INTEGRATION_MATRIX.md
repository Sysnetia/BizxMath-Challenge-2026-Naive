# Ma trận tích hợp dữ liệu V7

Đối chiếu ngày 03/12/2026 trên bản công khai đã dựng lại và kho nghiên cứu riêng của máy vận hành. Số dưới đây là **số bản ghi, số kỳ hoặc số mã**. Các giá trị tài chính, số liệu nguồn, tài liệu gốc và định danh riêng nằm trong kho vận hành. Bản công khai có 27 mã ngân hàng và 17 mục tiêu P0. Dữ liệu kinh tế đã kiểm định trước 2015 được giữ nguyên.

## Phần công khai

| Nhóm | Đầu vào và độ phủ | Database và API công khai | Giao diện và điều kiện cập nhật |
|---|---|---|---|
| Vĩ mô | 5.037 quan sát MVP của 17 chuỗi và 127 quan sát supporting của 4 chuỗi | 5.164 hàng có phạm vi `macro` | Trang vĩ mô lọc theo mã, tần suất và khoảng thời gian. Ngày mới nhất thay đổi theo chuỗi. |
| Ngân hàng toàn hệ thống | 17 quan sát MVP của 1 chuỗi và 49 quan sát supporting của 14 chuỗi | 66 hàng trong `industry`. Cả hai nhóm kinh tế có 5.230 quan sát của 36 chuỗi. | Trang ngành. 7/17 mục tiêu P0 đạt tần suất yêu cầu. Ba phương án thay thế bằng dữ liệu năm ở lớp supporting. |
| Danh mục ngân hàng | 27 mã và 27 ID nội bộ | 27 hàng. Bản dựng đã rà quyền có 0 ISIN, mã chứng khoán của nhà cung cấp, sàn, tên pháp lý hoặc liên kết nguồn VSDC được hiển thị. | Bộ chọn mã tại trang cổ phiếu, screener và báo cáo. Biên nhận nội bộ của gói Tấn/Quỳnh không bao gồm quyền hiển thị hồ sơ VSDC. |
| Thư viện báo cáo | Catalog 94 tài liệu, 118 bản theo phiên bản | 118 tham chiếu qua `reports` | Trang thư viện lọc kỳ, loại và nhà phát hành. Bản gốc và nội dung trích xuất phụ thuộc quyền của từng ấn bản. |
| Báo cáo tài chính, tỷ lệ, giá, cổ phiếu, định giá và benchmark | Bộ phát hành công khai cần biên nhận riêng theo phiên bản, nguồn và loại dữ liệu dẫn xuất | 0 financial facts và 0 benchmark trong bản phân phối | API công khai trả danh sách trống. Cần biên nhận cho từng nguồn trước khi phát hành. |

Lịch nguồn, lần kiểm tra gần nhất và độ trễ có thể tra ở `/api/v1/source-health`, `/api/v1/freshness` và registry. Dữ liệu NHNN nghiên cứu gồm bảy bộ JSON và một bộ PDF lãi suất. Quyền tải lịch sử local không cấp quyền hiển thị nhóm, tải định kỳ hoặc đưa lên cloud. Số liệu theo từng định nghĩa, kỳ và tần suất có trong [bảng độ phủ](../data/metadata/historical_coverage.csv), [bảng độ mới](../data/metadata/series_freshness.csv) và [nghiệm thu 17 P0](../BIZMATH_FULL_REVIEW.md).

## Phần nội bộ có xác thực

Trên máy vận hành, nhóm đã kiểm thử BCTC, tỷ lệ tài chính, giá cuối ngày, cơ sở cổ phiếu, sự kiện quyền, định giá, benchmark và screener bằng gói bàn giao có kiểm tra phiên bản. API kiểm thành viên và quyền của gói trước và sau truy vấn. Số liệu tài chính chi tiết, danh sách trường thiếu theo ngân hàng và bằng chứng gốc thuộc kho riêng của nhóm.

Benchmark lưu số thành viên đủ dữ liệu, kỳ, phạm vi BCTC, định nghĩa và mẫu số cho từng kết quả. NIM và CAR còn thiếu thành phần tương thích. Dữ liệu cuối ngày ghi rõ phiên giao dịch. Trường thiếu bằng chứng về phạm vi hợp nhất mang trạng thái chờ xác minh.

Xem [hợp đồng benchmark](bank_benchmarks.md), [quyền truy cập](SECURITY_HANDOVER.md) và [hướng dẫn bàn giao](HANDOVER.md).

Trên máy nghiên cứu, tài khoản đã đăng ký chạy `python -m scripts.private_coverage --data-dir <kho-van-hanh>`. Công cụ ghi bảng độ phủ theo mã, chỉ tiêu, kỳ, định nghĩa và lý do thiếu vào thư mục bảo vệ cạnh database. Số liệu ngày được nhóm theo quý quan sát. BCTC năm giữ nguyên năm tài chính. Chạy lại cùng phiên bản và checksum trả `NO_CHANGE`.

Biên nhận v1 của gói bàn giao cho phép thành viên đã xác thực xem trên máy nghiên cứu. Đối chiếu 10 tệp đầu vào với hai manifest và 8 nhóm dữ liệu chưa tìm được quyền lưu trữ, xử lý hoặc backup trên Azure. Bảng chi tiết theo nguồn và phiên bản ở kho nội bộ, cạnh database nghiên cứu, trong tệp “financial_cloud_rights.md”. Danh mục PDF có 594 mục, trong đó 6 bản gốc có binary cần biên nhận theo phiên bản và 588 mục chưa có binary đã kiểm chứng.

Ngày 04/12/2026, cả 10 tệp vẫn khớp kích thước, mã blob bàn giao và SHA-256 trong manifest tài chính. Mẫu thư đề nghị xác nhận theo tám nhóm đã sẵn trong `raw/platform/team/financial_cloud_rights.md` của kho vận hành. Bên có thẩm quyền trả lời riêng theo phiên bản và mục đích sử dụng, gồm quyền sao lưu, kết quả dẫn xuất, hiển thị nội bộ, trình bày cho giám khảo và phát hành công khai. Phần có đủ bằng chứng có thể được xét độc lập.
