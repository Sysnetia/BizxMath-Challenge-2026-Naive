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

Lịch nguồn, lần kiểm tra gần nhất và độ trễ có thể tra ở `/api/v1/source-health`, `/api/v1/freshness` và registry. Dữ liệu NHNN nghiên cứu gồm bảy bộ JSON và một bộ PDF lãi suất. Xác nhận của chủ dự án ngày 04/12/2026 cho phép lưu trữ, xử lý, sao lưu trên Azure private và hiển thị cho thành viên được phân quyền. Việc thu thập định kỳ từ nguồn tiếp tục tuân thủ điều kiện của từng nguồn. [Biên nhận phạm vi nội bộ](../data/metadata/private_cloud_authorization.json) Số liệu theo từng định nghĩa, kỳ và tần suất có trong [bảng độ phủ](../data/metadata/historical_coverage.csv), [bảng độ mới](../data/metadata/series_freshness.csv) và [nghiệm thu 17 P0](../BIZMATH_FULL_REVIEW.md).

## Phần nội bộ có xác thực

Bản hiện hành dùng PostgreSQL cho dữ liệu tài chính và NHNN, Azure Blob cho nội dung PDF/OCR. Các bảng mô tả quyền local ở checkpoint cũ được lưu làm lịch sử. [Nghiệm thu dữ liệu nội bộ](FINAL_ACCEPTANCE_REPORT.md)

Trên máy vận hành, nhóm đã kiểm thử BCTC, tỷ lệ tài chính, giá cuối ngày, cơ sở cổ phiếu, sự kiện quyền, định giá, benchmark và screener bằng gói bàn giao có kiểm tra phiên bản. API kiểm thành viên và quyền của gói trước và sau truy vấn. Số liệu tài chính chi tiết, danh sách trường thiếu theo ngân hàng và bằng chứng gốc thuộc kho riêng của nhóm.

Benchmark lưu số thành viên đủ dữ liệu, kỳ, phạm vi BCTC, định nghĩa và mẫu số cho từng kết quả. NIM và CAR còn thiếu thành phần tương thích. Dữ liệu cuối ngày ghi rõ phiên giao dịch. Trường thiếu bằng chứng về phạm vi hợp nhất mang trạng thái chờ xác minh.

Xem [hợp đồng benchmark](bank_benchmarks.md), [quyền truy cập](SECURITY_HANDOVER.md) và [hướng dẫn bàn giao](HANDOVER.md).

Trên máy nghiên cứu, tài khoản đã đăng ký chạy `python -m scripts.private_coverage --data-dir <kho-van-hanh>`. Công cụ ghi bảng độ phủ theo mã, chỉ tiêu, kỳ, định nghĩa và lý do thiếu vào thư mục bảo vệ cạnh database. Số liệu ngày được nhóm theo quý quan sát. BCTC năm giữ nguyên năm tài chính. Chạy lại cùng phiên bản và checksum trả `NO_CHANGE`.

Biên nhận v1 của gói bàn giao cho phép thành viên đã xác thực xem trên máy nghiên cứu. Đối chiếu 10 tệp đầu vào với hai manifest và 8 nhóm dữ liệu chưa tìm được quyền lưu trữ, xử lý hoặc backup trên Azure. Bảng chi tiết theo nguồn và phiên bản ở kho nội bộ, cạnh database nghiên cứu, trong tệp “financial_cloud_rights.md”. Danh mục RAW/OCR có 594 tệp, trong đó 6 bản gốc có binary cần biên nhận theo phiên bản và 588 mục chưa có binary đã kiểm chứng.

Ngày 04/12/2026, cả 10 tệp vẫn khớp kích thước, mã blob bàn giao và SHA-256 trong manifest tài chính. Mẫu thư đề nghị xác nhận theo tám nhóm đã sẵn trong `raw/platform/team/financial_cloud_rights.md` của kho vận hành. Bên có thẩm quyền trả lời riêng theo phiên bản và mục đích sử dụng, gồm quyền sao lưu, kết quả dẫn xuất, hiển thị nội bộ, trình bày cho giám khảo và phát hành công khai. Phần có đủ bằng chứng có thể được xét độc lập.

## Đối chiếu phiên bản ngày 04/12/2026

Bảng độ phủ nội bộ ghi 22.996 nhóm mã–chỉ tiêu–kỳ của 27 ngân hàng. Có 404.273 ô có giá trị và 443.364 ô thiếu trong các kỳ đã nhận. Số nhóm và số ô dùng hai đơn vị đếm khác nhau. Mỗi dòng CSV ghi tần suất gốc, phiên bản định nghĩa, phạm vi, lý do thiếu, tình trạng có giá trị, phạm vi quyền và tham chiếu nguồn trong cùng bản database. `source_ids` truy đến URL và bằng chứng chi tiết trong `research_sources`. `source_sha256s` cho phép đối chiếu tệp hoặc phân vùng đầu vào. Nhãn `observed` xác nhận ô có giá trị, còn phạm vi hợp nhất và ngày công bố được ghi riêng. Khi thiếu ngày công bố, giữ trống và áp dụng quy tắc chống dùng trước thời điểm công bố cho định giá.

**Quyền của gói tài chính.** Tám nhóm hiện có phạm vi `LOCAL_ONLY` theo biên nhận v1 cho thành viên được xác thực trên máy nghiên cứu. Danh mục và các tham chiếu đã duyệt có thể dùng theo quyền metadata của từng nguồn. Gói chưa có phân nhóm có đủ chứng cứ `CLOUD_ALLOWED` hoặc `DERIVED_ONLY`. Quyền cho Designer truy cập giá trị trên thiết bị riêng và quyền trình chiếu cho giám khảo cần được xác nhận tách biệt. Dữ liệu được xử lý bằng mã của nhóm vẫn kế thừa điều kiện của các đầu vào. Bảng xác nhận duy nhất theo tám nhóm, phiên bản, chủ thể, liên hệ, mục đích và phương án thay thế nằm tại `raw/platform/team/financial_cloud_rights.md` trên máy vận hành.

- Vietstock cung cấp DataFeed và API theo sản phẩm. Phiên bản hợp đồng cho bộ báo cáo do nhóm nhận chưa có trong biên nhận. Nguồn thay thế có thể truy về báo cáo IR của ngân hàng và công bố của sở giao dịch theo từng ấn bản. [Vietstock DataFeed](https://datafeed.vietstock.vn/Home/ApiDocumentation)
- Tệp OHLC ghi DNSE và collector gọi trực tiếp nguồn giá. `vnstock` xuất hiện ở dòng cài đặt của notebook, chưa thấy import hay lệnh gọi trong tuyến đã bàn giao. Một tệp giá giao dịch riêng ghi nguồn CafeF. Điều khoản Lightspeed API yêu cầu chấp thuận đối với việc cung cấp cho bên thứ ba. Phạm vi áp dụng cho endpoint và phiên bản OHLC đã sử dụng cần đối chiếu với DNSE cùng quyền của sở giao dịch. [DNSE Market Data](https://developers.dnse.com.vn/docs/dnse/market-data/) · [Điều khoản Lightspeed API](https://hdsd.dnse.com.vn/die-u-khoa-n-di-ch-vu-dnse/dieu-khoan-san-pham-dich-vu/dieu-khoan-san-pham-lightspeed-api) · [CafeF/VCCorp](https://cafef.vn/)
- Trang chứng khoán VSDC cho phép đối chiếu cơ sở cổ phiếu đăng ký và lịch sử thay đổi. Tệp cơ sở cổ phiếu và sự kiện còn dẫn tới IR ngân hàng, sở giao dịch và các nguồn khác. Trước khi dùng cho định giá phải khớp loại cổ phiếu, ngày hiệu lực và cơ sở giá. [Hồ sơ VSDC](https://vsdc.vn/vi/s-detail/12383)

**Phạm vi benchmark ngày 04/12/2026.** Bảy chỉ tiêu có kết quả nội bộ từ BCTC hợp nhất. Mẫu mục tiêu gồm 27 ngân hàng. Bảng ghi hai đầu lịch sử và số ngân hàng thực sự tham gia mỗi phép tính. Bảng độ phủ trên máy nghiên cứu lưu từng kỳ, phương pháp và mẫu số.

| Chỉ tiêu | Kỳ đầu–cuối | Số ngân hàng mỗi kết quả |
|---|---|---:|
| Tỷ lệ tiền gửi không kỳ hạn (CASA) | 2016–2024 | 1–2 |
| Tỷ lệ nợ xấu (NPL) | 2017–2024 | 1–2 |
| Tỷ suất sinh lời trên tài sản (ROA) | 2018–2025 | 1 |
| Tỷ suất sinh lời trên vốn chủ sở hữu (ROE) | 2018–2025 | 1 |
| Tỷ lệ chi phí trên thu nhập (CIR) | 2016–2025 | 1–2 |
| Tăng trưởng tín dụng | 2018–2025 | 1 |
| Tăng trưởng tiền gửi | 2018–2025 | 1 |

NIM và CAR mang trạng thái `DEFERRED_BY_MVP_SCOPE`. Các định nghĩa và bằng chứng đã xác minh được giữ để tra cứu. [Quy tắc tổng hợp](bank_benchmarks.md)

**17 mục tiêu P0.** Có bảy mục đạt tần suất MVP gồm tỷ giá USD/VND tham chiếu chéo Norges theo ngày, ba chuỗi CPI (chỉ số, MoM, YoY) theo tháng, hai chuỗi GDP thực (mức và tăng trưởng) theo quý và NPL IMF FSI/WDI theo năm. Lãi suất cho vay, dư nợ tín dụng và tăng trưởng tín dụng YoY có fallback năm ở lớp supporting. Bảy mục còn lại là lãi suất qua đêm, tái cấp vốn, huy động, tín dụng YTD, tiền gửi dân cư, tiền gửi tổ chức kinh tế và M2. Toàn bộ 17 mục có đại diện trong MVP, supporting hoặc nghiên cứu. Tỷ giá trung tâm NHNN, NPL quý của NHNN và các chuỗi công khai cùng chủ đề giữ định nghĩa riêng. Độ phủ theo kỳ và các thiếu hụt về đồng tiền liên ngân hàng, phiên bản tín dụng và thay đổi định nghĩa tiền gửi/M2 tháng 10/2025 được ghi theo mã. [Indicator Inventory](../data/metadata/indicator_inventory.csv) · [Độ phủ lịch sử](../data/metadata/historical_coverage.csv)


**Bổ sung ngày 04/12/2026.** Hai bộ metadata do nhóm tạo đã lên Blob private và PostgreSQL: danh mục Drive 649 mục và độ phủ tài chính 3.614 dòng. API nghiên cứu yêu cầu tài khoản thành viên. Giá trị tài chính của tám nhóm và nội dung các tài liệu RAW/OCR vẫn chịu điều kiện của từng phiên bản. [Kiểm kê](database/centralization.json) · [Nghiệm thu](FINAL_ACCEPTANCE_REPORT.md)
