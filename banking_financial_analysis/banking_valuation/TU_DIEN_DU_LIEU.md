# Từ điển dữ liệu

CSV UTF-8, dấu phân cách phẩy, số thập phân dùng dấu chấm. Ô rỗng là null. Ngày định dạng YYYY-MM-DD theo phiên Việt Nam. Các trường có đuôi `_pct` dùng điểm phần trăm theo thang 0–100, có thể âm hoặc lớn hơn 100. P/B và P/E là số lần. Nguồn ghép nhiều URL phân cách bằng ` | `. Tỷ lệ và thứ hạng không tính từ số đã làm tròn trên UI.

## chart_daily.csv và screener.csv

Screener lấy bản ghi giá cuối có trong tệp cho từng mã tính đến ngày chốt. Cùng một ngày chốt cho cả 27 mã.

| Cột | Kiểu, ý nghĩa |
| --- | --- |
| `symbol` | Chuỗi, mã giao dịch |
| `cutoff_date`, `price_date` | Ngày chốt và ngày phiên có giá |
| `close_input`, `close_input_scaled_vnd` | Giá nguyên CSV của Quỳnh (nghìn VND) và chính giá đó nhân 1.000 |
| `price_source`, `ohlc_valid` | Nguồn giá nhập và cờ kiểm tra nhất quán OHLC từ CSV Quỳnh |
| `price_basis` | So sánh giá nhập sau quy đổi với giá giao dịch. `matches_trade_close`, `differs_from_trade_close` hoặc `unverified` |
| `unadjusted_close_vnd`, `close_vnd`, `close_basis` | Giá đóng cửa giao dịch đối chiếu, giá dùng tính hệ số và trạng thái `unadjusted_trade_close` hoặc `unverified` |
| `cafef_adjusted_close_vnd`, `trade_price_source` | Giá CafeF điều chỉnh để đối chiếu và URL nguồn giá theo phiên |
| `registered_shares`, `outstanding_shares` | Số cổ phiếu đăng ký trong CSV gốc và số lưu hành có bằng chứng |
| `market_cap_input_vnd_label` | Trường vốn hóa gốc mang nhãn VND từ CSV Quỳnh. Trường giữ giá trị nguồn để đối chiếu đơn vị |
| `market_cap_vnd`, `market_cap_method` | Vốn hóa VND và phương pháp. `trade_close_x_verified_outstanding`, `trade_close_x_registered_proxy` hoặc `unverified` |
| `market_cap_registered_proxy_vnd` | Giá giao dịch VND × số đăng ký, để so sánh phương pháp và phát hiện chênh cơ sở |
| `fiscal_year` | Năm BCTC của phép định giá trong chart, đổi tên thành `valuation_fiscal_year` trong screener |
| `publication_date`, `fiscal_start_session` | Ngày công bố có nguồn, ngày phiên đầu có giá sau ngày đó |
| `publication_source`, `report_url` | Nguồn mốc công bố, liên kết BCTC ghép theo mã–năm |
| `valuation_period_status` | `verified`, `no_verified_publication` hoặc `later_year_date_unverified` |
| `common_equity_million`, `fiscal_end_shares` | Vốn phổ thông cuối FY (triệu VND) và số cổ phiếu phổ thông lưu hành tại cuối FY |
| `eps_as_published_vnd`, `eps_basis_date` | EPS cơ bản trong BCTC năm (VND/cp), ngày muộn nhất đã bao gồm cơ sở quyền của EPS |
| `valuation_financial_source` | Nguồn đọc vốn, số cổ phiếu cuối FY và EPS |
| `share_basis_source`, `share_basis_method` | Bằng chứng và phương pháp xác minh cơ sở số cổ phiếu ở ngày giá. Giá trị `exright_pending_issuance_confirmation` thể hiện cơ sở quyền đã đổi nhưng số lưu hành chưa xác nhận |
| `eps_split_factor`, `bvps_split_factor`, `eps_split_sources` | Tích hệ số quyền cổ phiếu áp riêng cho EPS và BVPS. Mặc định 1. Cột nguồn EPS liệt kê các sự kiện đã áp, còn nguồn đầy đủ trong `split_events.csv` |
| `bvps_basis_shares`, `bvps_vnd`, `eps_annual_vnd` | Số cổ phiếu theo cơ sở BVPS, giá trị sổ sách và EPS năm cùng cơ sở giá, VND/cp |
| `pb`, `pe` | Giá giao dịch chia BVPS hoặc EPS năm dương tương ứng |
| `pb_missing_reason`, `pe_missing_reason` | Lý do thiếu ưu tiên đầu tiên. Xem các trường dữ liệu liên quan để xác định các thiếu hụt đồng thời |

Các mã lý do thiếu gồm `no_verified_publication`, `later_year_date_unverified`, `share_basis_unverified`, `common_equity_unverified`, `year_end_shares_unverified`, `annual_eps_unverified`, `eps_basis_unverified`, `bvps_non_positive`, `eps_non_positive`, `raw_trade_close_unverified`.

### Các cột bổ sung trong screener.csv

| Cột | Kiểu, ý nghĩa |
| --- | --- |
| `financial_fiscal_year`, `assets` | Năm so sánh tài chính thống nhất và tổng tài sản, triệu VND |
| `roe_pct`, `roa_pct`, `npl_pct`, `casa_pct`, `cir_pct` | ROE, ROA, NPL, CASA và CIR theo công thức trong phương pháp |
| `asset_growth_pct`, `loan_growth_pct`, `deposit_growth_pct`, `pat_growth_pct` | Tăng trưởng tài sản, dư nợ cho vay gộp, tiền gửi khách hàng và lợi nhuận sau thuế so với FY trước |
| `npl_coverage_pct`, `ldr_pct` | Dự phòng cho vay khách hàng / nợ xấu và cho vay khách hàng gộp / tiền gửi khách hàng |
| `nim_pct`, `nim_reported_pct`, `nim_reported_source` | NIM cùng định nghĩa, NIM ngân hàng công bố và nguồn |
| `price_status` | `current` có giá dùng được đúng phiên, `stale` có phiên cũ hơn ngày chốt, `basis_unverified` có nến đúng phiên chưa xác minh được giá thực, `missing` không có dòng giá |
| `financial_status`, `data_status` | `available` hoặc `partial` cho bộ tỷ lệ chính. Trạng thái tổng hợp ưu tiên trạng thái giá, sau đó `partial_valuation`, `partial_financial` hoặc `available` |
| `related_valuation_status` | `same_session` hoặc cùng trạng thái với `price_status`. Khi `stale`, các hệ số hiển thị thuộc ngày giá cũ |
| `pb_eligible`, `pe_eligible` | Boolean, được chọn vào mẫu đúng ngày chốt |
| `pb_rank`, `pe_rank` | Hạng tăng dần trong mẫu từng hệ số, null nếu ngoài mẫu |
| `pb_vs_median_pct`, `pe_vs_median_pct` | (Hệ số / trung vị nhóm − 1) × 100 |
| Tiền tố `pb_`, `pe_` với hậu tố `below_median`, `discount_ge_20pct`, `discount_ge_40pct` | Cờ lọc dưới trung vị, giảm tối thiểu 20%, giảm tối thiểu 40%. Null khi ngoài mẫu |

## Tóm tắt và độ phủ

| Bảng | Cột |
| --- | --- |
| `chart_windows` | `cutoff_date`, `symbol`, `metric` (`pb`/`pe`), `window_years`, `window_start`. `current_multiple` tại đúng phiên chốt. `historical_min`, `historical_max`, `historical_median` của mã. `valid_sessions`, `price_sessions` là số phiên có hệ số và số phiên có giá CSV. `first_valid_session`, `last_valid_session` là ngày biên có hệ số. `coverage_status` là `no_data`, `partial` hoặc `full_observed_price_coverage`. `window_available` báo có ít nhất một phiên có hệ số |
| `group_benchmarks` | `cutoff_date`, `metric`, `group_median`, `eligible_count`, `eligible_symbols` là danh sách mã cách nhau bằng dấu phẩy |
| `group_members` | `cutoff_date`, `metric`, `symbol`, `eligible`, `multiple`, `exclusion_reason`. `multiple` có thể thuộc phiên cũ nếu dòng ngoài mẫu |
| `symbol_coverage` | `symbol`, `metric`, `all_price_sessions`, `first_price_session`, `last_price_session`, `all_valid_sessions`, `first_valid_session`, `last_valid_session` |
| `field_coverage` | `dataset`, `field`, `filled` số ô có dữ liệu, `rows` mẫu số, `coverage_pct` = filled/rows × 100 |
| `publication_checks` | Cấu trúc của chart thêm `transition_session`. Hai dòng quanh phiên đổi năm áp dụng |

## BCTC, bằng chứng và ca nghiên cứu

| Bảng | Cột |
| --- | --- |
| `financials_clean` | `symbol`, `fiscal_year`, tài sản `assets`, tiền gửi KH `deposits`, cho vay KH gộp `loans`, tổng vốn `equity`, thu nhập lãi thuần `nii`, chi phí hoạt động `opex`, LNST `pat`, tổng thu nhập `toi`, lợi nhuận trước dự phòng `ppop`, LNTT `pbt`, lãi dịch vụ `fees`, dự phòng `provision`, tiền gửi không kỳ hạn `casa`, nợ xấu `npl`. Số tiền đều triệu VND |
| `annual_ratios` | `symbol`, `fiscal_year`, `assets` và các tỷ lệ tài chính định nghĩa ở trên |
| `correction_impact` | `symbol`, `fiscal_year`, `metric`, `old_value`, `new_value`. Chỉ ghi tỷ lệ thay đổi |
| `financial_review` | `symbol`, `fiscal_year`, `field`, `old_value`, `reconciled_value`, `workbook_source`, `workbook_table`, `workbook_line`, `raw_excerpt`, `external_source`, `finding`, `scope`, `action` (`replace` hoặc `keep`) |
| `inputs/corrections` | `symbol`, `fiscal_year`, `field`, `old_value`, `new_value`, `unit`, `source`, `evidence`, `scope`. `new_value` có thể rỗng để bỏ ô sau khi xác nhận chưa đủ chứng cứ |
| `inputs/opening_overrides` | `symbol`, `fiscal_year` là năm nhận số đầu kỳ, `field`, `opening_value_million`, `source`. Dùng nếu BCTC gốc có số đầu kỳ cùng phạm vi nhưng khác giá trị chốt ở workbook |
| `inputs/annual_valuation` | Một hàng/mã–FY. Dùng các cột công bố và dữ liệu định giá theo giải thích ở bảng chart. Chỉ thêm ngày có bằng chứng và báo cáo công khai |
| `inputs/share_basis` | `symbol`, `start_date`, `end_date` bao gồm hai đầu, `outstanding_shares`, `share_basis_source`, `share_basis_method`. Khoảng của cùng mã phải rời nhau; rỗng số lưu hành trong khoảng đủ bằng chứng về cơ sở quyền vẫn cho phép tính hệ số |
| `inputs/split_events` | `symbol`, `ex_date`, `factor` (ví dụ 1,5 cho 50%), `split_source` |
| `inputs/raw_trade_prices` | Một hàng/mã–phiên. `symbol`, `price_date`, `unadjusted_close_vnd`, `cafef_adjusted_close_vnd`, `trade_price_source` |
| `inputs/reported_nim` | `symbol`, `fiscal_year`, `nim_reported_pct`, `nim_reported_source` |
| `tcb_peer_comparison` | Dữ liệu FY2025 và giá phiên chốt theo screener. `case_role` là `subject`, `peer` hoặc `context`. `case_reason` là tiêu chí chọn hoặc loại |
| `tcb_missing_forecasts` | `method`, `field`, `forecast_period`, `reason`, `source_needed` |
