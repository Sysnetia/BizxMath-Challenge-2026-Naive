# Dữ liệu vĩ mô và ngân hàng Việt Nam

Platform đọc `data/processed/macro_observations.csv`, CSV UTF-8 dạng dài. Mỗi dòng có một giá trị cho Việt Nam với khóa duy nhất `(code, period)`. Phạm vi quan sát, tần suất và đơn vị là một phần của định nghĩa từng mã.

| Cột | Ý nghĩa |
| --- | --- |
| `code`, `series_id` | Mã ổn định trong BIZMATH và mã chỉ tiêu nguồn hoặc khóa dòng trong sổ đối chiếu. |
| `period`, `frequency` | Năm `YYYY` (A), quý `YYYY-Qn` (Q), tháng `YYYY-MM` (M), ngày `YYYY-MM-DD` (D). Với `event`, ngày là ngày hiệu lực của quyết định. |
| `value`, `unit` | Số thập phân, dấu chấm. Giữ đơn vị của chuỗi, ví dụ tỷ VND, nghìn tỷ VND, VND/USD, điểm chỉ số hoặc %. Giá trị 5 ở chuỗi phần trăm là 5%. |
| `scope` | `macro` cho vĩ mô, `banking_system` cho quần thể trong định nghĩa của cơ quan thống kê. Chỉ tiêu IMF FSI và bảng NHNN có thể khác phạm vi tổ chức. |
| `source`, `source_url`, `page` | Nguồn, đường dẫn API hoặc tài liệu, số trang nếu có. NSO dùng trang PDF đếm từ 1. Bảng tài sản NHNN dùng trang in theo registry. Với phản hồi phân trang, các URL cách nhau bằng khoảng trắng. |
| `published_at` | Ngày công bố của tài liệu/phiên bản tham chiếu nếu xác minh được. Ô trống biểu thị chưa biết. Ngày cập nhật cơ sở dữ liệu World Bank không cung cấp ngày công bố riêng từng quan sát. |
| `updated_at` | Thời điểm UTC khi BIZMATH ghi nhận giá trị hoặc thông tin quan sát thay đổi. Không dùng để suy ra nhà đầu tư đã biết số liệu tại ngày chốt kỳ. |
| `validation_status`, `source_status` | `validated` là đã qua kiểm tra cấu trúc, kỳ và miền giá trị của pipeline. `preliminary` là số sơ bộ theo niên giám, `reported` là giá trị ở cột thông thường. Ô trống khi nguồn không có nhãn trong bộ thu thập. |
| `raw_sha256` | SHA-256 của phản hồi API đã lưu khi ghi nhận quan sát. Các mã băm cách nhau bằng khoảng trắng nếu phụ thuộc nhiều phản hồi. Các sổ thủ công có đường dẫn, trang hoặc quyết định thay cho bản sao tài liệu. |

## Định nghĩa, dữ liệu gốc và quyền

Hàm `indicator_catalog()` trả về định nghĩa, phạm vi, đơn vị, phương thức thu thập, ghi công và quyền áp dụng theo `code`. Khi xuất dữ liệu, gửi kèm định nghĩa, `attribution`, đường dẫn nguồn, `license_url`, điều khoản của nhà cung cấp và mô tả biến đổi. Các registry có dữ liệu cụ thể cho từng chỉ tiêu.

| Registry | Nội dung |
| --- | --- |
| [wdi_series.json](wdi_series.json) | Mã API WDI/GEM, đơn vị, nhà cung cấp gốc, điều khoản thương mại, bằng chứng giấy phép và ngày kiểm tra. |
| [nso_series.json](nso_series.json) và [nso_reviewed_facts.csv](nso_reviewed_facts.csv) | Số liệu theo từng ấn bản, bảng và trang. Trường `component_vnd` và `component_fx` là hai số dư cùng đơn vị trích từ cùng một bảng. |
| [official_sources.json](official_sources.json) | Quyết định NHNN, mức lãi suất thị trường đã đối chiếu, điều kiện sử dụng và các nguồn chưa được kích hoạt. |
| [sbv_assets.json](sbv_assets.json) | Tổng tài sản cuối năm trong phạm vi bảng thống kê của NHNN, danh sách khối tổ chức, báo cáo và số trang. |
| [banking_releases.json](banking_releases.json) | Mốc tín dụng YTD/YoY, huy động vốn, lãi suất, tỷ giá trung tâm, tiền gửi, tổng phương tiện thanh toán và NPL theo từng thông báo. Số dư quy về tỷ đồng bằng hệ số ghi ngay bên cạnh số nguồn. |
| [nso_releases.json](nso_releases.json) | Giá, thương mại, GDP, IIP, bán lẻ và vốn đầu tư nước ngoài. Mỗi ấn bản có URL, ngày đăng, kỳ tham chiếu, ngày chốt vốn đăng ký và các số điều chỉnh. |
| [report_sources.json](report_sources.json), [document_catalog.csv](document_catalog.csv) | Quyền theo ấn bản, phương thức phát hiện, lý do chỉ lưu link, vị trí file gốc, SHA-256 và phiên bản. Khóa catalog là `(document_id, version)`. |
| [report_extraction.json](report_extraction.json) | Trang PDF, câu nhận dạng, kỳ quan sát và cơ sở so sánh cho các số tín dụng trích từ báo cáo World Bank. |

## Kỳ quan sát và phiên bản báo cáo

- [Khoảng hiệu lực của lãi suất điều hành](../processed/policy_rate_intervals.csv) dùng `valid_from <= ngày < valid_until_exclusive`. Với khoảng cuối, chỉ tra tới `reviewed_through`. Trường `decision_effective` giữ ngày có hiệu lực gốc, kể cả quyết định năm 2014 áp dụng vào đầu 2015. CSV sự kiện chỉ ghi đúng ngày có quyết định.
- Chuỗi `*_as_of_d` ghi ngày chốt số liệu trong bản tin. YTD dùng mẫu số cuối năm trước, YoY dùng cùng kỳ năm trước. Kỳ chốt có thể nằm trước ngày cuối quý. Khoảng lãi suất huy động gồm hai mã cận dưới và cận trên cho mỗi nhóm kỳ hạn.
- Các dòng tiền gửi dân cư, tổ chức kinh tế và tổng phương tiện thanh toán của NHNN dùng cách phân tổ có hiệu lực từ 10/2025 theo ghi chú trên bảng tháng 8/2026. Hai thành phần tiền gửi trong bản tin chỉ bao phủ các khu vực được nêu. Chuỗi tổng phương tiện thanh toán giữ riêng với broad money WDI/IFS.
- `nso_gdp_real_yoy_q` đo tăng trưởng GDP thực trong riêng quý. `nso_iip_yoy_m` là mức tăng của IIP so với cùng tháng năm trước. `nso_retail_sales_vnd_m` và hai chuỗi kim ngạch hàng hóa là dòng phát sinh riêng tháng. FDI thực hiện và vốn nước ngoài đăng ký là lũy kế từ đầu năm. Vốn đăng ký gồm cả góp vốn và mua cổ phần. Tháng 4/2026 có ngày chốt đăng ký 27/4.
- Trong [bảng số liệu trích từ báo cáo](../processed/report_extracted_facts.csv), khóa là `(code, period)`. Tháng trong `publication_date` giữ độ chính xác của ấn bản. `source_status` giữ cách tác giả diễn đạt mức xấp xỉ. Nối `document_id, document_version` với catalog để lấy tên ấn bản, tác giả, URL giấy phép và PDF. Số trang đếm từ 1. Mỗi bản ghi lấy từ phần thuyết minh tại trang được dẫn.

## Các điểm gãy khi so sánh

- **Tín dụng.** Từ 2018, bảng loại phần nhận ủy thác và trái phiếu đặc biệt VAMC. Dùng mã `system_credit_legacy_*` đến 2017 và `system_credit_*` từ 2018. Tăng trưởng là tỷ lệ so với cuối năm trước do nguồn công bố. Năm 2018 dùng mẫu số 2017 quy đổi về phạm vi mới.
- **Tiền gửi.** Đến 2024, BIZMATH cộng tiền gửi VND và ngoại tệ quy VND, loại giấy tờ có giá. Từ tháng 12/2025, NHNN đổi phân tổ khu vực thể chế và phương pháp thống kê. `system_deposits_revised_stock_a` lấy số tổng công bố, đơn vị tỷ VND. Hai chuỗi có mã và đơn vị riêng.
- **Giá, tỷ giá, lãi suất.** CPI bình quân năm, CPI tháng chưa điều chỉnh mùa vụ và mức tăng YoY tháng đã điều chỉnh mùa vụ có mã riêng. Phân biệt tỷ giá chính thức bình quân WDI/GEM với tỷ giá trung tâm bình quân của NHNN. Tách lãi suất thị trường liên ngân hàng qua đêm khỏi lãi suất cho vay qua đêm của NHNN. Số lãi suất huy động 12 tháng VND có quy định kỳ hạn riêng.
- **Thời điểm và luồng.** GDP và kim ngạch phản ánh cả kỳ. Dư nợ, tiền gửi và tài sản ghi tại cuối năm. Phân biệt GDP giá hiện hành, GDP giá so sánh và GDP quý đã điều chỉnh mùa vụ. WDI công bố `broad_money_vnd_a` theo định nghĩa IFS. Việc xác nhận tương đương với M2 theo phương pháp hiện hành của NHNN còn bỏ ngỏ.

[macro_coverage.csv](../processed/macro_coverage.csv) có kỳ đầu, kỳ cuối và số quan sát thực có. `unobserved_closed_periods` liệt kê các tháng, quý hoặc năm đã khép lại trong phạm vi định nghĩa nhưng chưa có giá trị, kể cả kỳ đang chờ nguồn công bố. Với dữ liệu ngày rời rạc và dữ liệu theo quyết định, cột `calendar` ghi rõ giới hạn kiểm đếm. Cột trống ở các chuỗi đó không xác nhận đủ mọi ngày giao dịch. Pipeline bỏ kỳ thiếu và giữ số 0 nếu nguồn trả số 0.

Benchmark nhóm 27 ngân hàng có hợp đồng riêng, cỡ mẫu thực tế và nguồn theo từng ngân hàng. [Phương pháp benchmark](../../docs/bank_benchmarks.md)
