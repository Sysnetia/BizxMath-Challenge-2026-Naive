# Benchmark nhóm ngân hàng BIZMATH

Hàm `aggregate_benchmarks(rows)` trong `src.preprocessing.bank_benchmarks` nhận các tỷ lệ từng ngân hàng do Tấn và Quỳnh bàn giao. Phạm vi mục tiêu gồm 27 mã trong README, được giữ cố định khi nhìn lại lịch sử. Ngân hàng thiếu dữ liệu tại một kỳ sẽ làm giảm cỡ mẫu của kỳ đó. Repo hiện chưa có bộ số liệu đầu vào này.

## Hợp đồng đầu vào

Mỗi dòng là một tỷ lệ đã kiểm định. Hàm nhận iterable các dictionary, kể cả `csv.DictReader`. File CSV dùng UTF-8, dấu phẩy để tách cột và dấu chấm thập phân.

| Trường | Quy ước |
| --- | --- |
| `bank` | Mã viết hoa thuộc danh sách 27 ngân hàng. |
| `indicator_code`, `value_pct` | Mã trong bảng bên dưới. Giá trị tính bằng %, nhập 4.5 cho 4,5%. Ô trống hoặc `None` biểu thị thiếu dữ liệu. |
| `period` | Năm dương lịch `YYYY` hoặc quý dương lịch `YYYY-Q1` đến `YYYY-Q4`. |
| `basis` | Kỳ tham chiếu, theo bảng bên dưới. |
| `statement_scope` | `consolidated` cho hợp nhất, `standalone` cho riêng lẻ. |
| `definition_id` | Mã chung có phiên bản do nhóm dữ liệu cấp cho cùng một định nghĩa. Đổi mã khi đổi chế độ kế toán, quy định CAR/NPL, cấu phần tử số, mẫu số, cách lấy bình quân hoặc cách thường niên hóa. |
| `input_ref` | Khóa truy xuất bản ghi đầu vào có phiên bản. Bản ghi gốc cần chỉ đến tài liệu, ngày công bố, ngày cập nhật, trang nếu có và nguồn của cả tỷ lệ lẫn trọng số. |
| `usage_status` | Chỉ nhận `commercial_derivatives_cleared`. Nhóm cung cấp đối chiếu với bằng chứng quyền xử lý và công bố benchmark, lưu bằng chứng và yêu cầu ghi nguồn theo `input_ref`. |
| `denominator_type`, `denominator_vnd_bn` | Tùy chọn. Khi có trọng số, cung cấp đúng loại mẫu số trong bảng dưới và số tiền quy về **tỷ VND**. Trọng số phải khớp kỳ, phạm vi hợp nhất và định nghĩa của chính tỷ lệ đó. |

Snapshot đầu vào chỉ chứa một phiên bản cho mỗi bộ `bank × indicator_code × period × basis × statement_scope × definition_id`. Khi có điều chỉnh, cập nhật bản ghi trong snapshot và thay `input_ref` bằng khóa phiên bản mới. Dòng trùng khóa, giá trị vô hạn, mã ngoài danh mục hoặc quyền chưa duyệt làm lệnh dừng với số dòng cần xử lý.

## Chỉ tiêu và trọng số

Các định nghĩa dưới đây là quy ước đầu vào cho benchmark BIZMATH. Các tỷ lệ và mẫu số do nhóm chỉ tiêu từng ngân hàng chuẩn bị.

| Mã | Tỷ lệ và kỳ quan sát | `denominator_type` |
| --- | --- | --- |
| `NIM` | Thu nhập lãi thuần / tài sản sinh lãi bình quân. | `average_interest_earning_assets` |
| `CASA` | Tiền gửi không kỳ hạn của khách hàng / tổng tiền gửi khách hàng cuối kỳ. | `customer_deposits_end` |
| `NPL` | Dư nợ cho vay khách hàng nhóm 3–5 / tổng dư nợ cho vay khách hàng trước dự phòng, cuối kỳ. | `gross_customer_loans_end` |
| `ROA` | Lợi nhuận sau thuế / tổng tài sản bình quân. | `average_total_assets` |
| `ROE` | Lợi nhuận sau thuế / tổng vốn chủ sở hữu bình quân. Khi dùng BCTC hợp nhất, cả hai đại lượng bao gồm phần lợi ích không kiểm soát. | `average_total_equity` |
| `CIR` | Chi phí hoạt động (biểu diễn là khoản chi dương) / tổng thu nhập hoạt động trước dự phòng trong cùng kỳ. | `operating_income` |
| `CAR` | Vốn tự có đủ điều kiện / tài sản có rủi ro tương đương theo cùng quy định an toàn vốn. | `risk_weighted_assets` |
| `CREDIT_GROWTH` | Mức thay đổi dư nợ gốc cho vay khách hàng / dư nợ tại kỳ gốc. Phạm vi này loại trừ trái phiếu doanh nghiệp và cho vay liên ngân hàng. | `gross_customer_loans_base` |
| `DEPOSIT_GROWTH` | Mức thay đổi tiền gửi khách hàng / tiền gửi khách hàng tại kỳ gốc. | `customer_deposits_base` |

CASA, NPL và CAR nhận `basis=end` tại cuối năm hoặc quý. Tăng trưởng nhận `yoy` (cùng kỳ năm trước) và tại quý còn nhận `ytd` (so với cuối năm trước). Tại Q4, hai chuỗi vẫn giữ nhãn gốc.

NIM, ROA và ROE nhận `fy` cho cả năm. Tại quý, `quarter_annualized` dùng dòng thu nhập/chi phí của quý nhân 4, `ytd_annualized` dùng số lũy kế nhân 4 chia số quý, `ttm` dùng bốn quý liên tiếp. Mẫu số bình quân phủ đúng khoảng lấy tử số. CIR nhận `fy` cho cả năm và `quarter`, `ytd`, `ttm` cho quý. Các số bình quân theo ngày và theo đầu/cuối kỳ sử dụng `definition_id` riêng.

Cách chọn trọng số NPL và CAR phù hợp với mẫu số dùng trong hướng dẫn FSI của IMF. Các định nghĩa áp dụng vào nhóm theo dõi được ghi rõ ở bảng trên. [IMF, FSI Compilation Guide, chương 7](https://www.elibrary.imf.org/view/book/9781484396209/ch07.xml)

## Kết quả và cách chạy

Mỗi nhóm cùng chỉ tiêu, kỳ, basis, phạm vi báo cáo và định nghĩa tạo `mean` (trung bình cộng) và `median` (trung vị). Khi có mẫu số dương hợp lệ, `denominator_weighted_mean` bằng tổng của tỷ lệ từng ngân hàng nhân mẫu số tương ứng, chia cho tổng các mẫu số. Tỷ lệ đầu vào đã làm tròn có thể gây chênh lệch so với phép chia tổng tử số cho tổng mẫu số. Với tăng trưởng, trọng số là số dư **kỳ gốc** của chính các ngân hàng có tỷ lệ tăng trưởng hợp lệ.

Tỷ lệ đã kiểm định với trọng số còn thiếu vẫn tham gia trung bình và trung vị. Với ROE hoặc CIR có mẫu số âm, chỉ hai phép tính đó sử dụng bản ghi. Mẫu số bằng 0 mâu thuẫn với một tỷ lệ có giá trị và bị báo lỗi. Nhóm hoặc phương pháp thiếu toàn bộ đầu vào hợp lệ sẽ không sinh dòng kết quả.

Mỗi dòng kết quả có `dataset_scope=bizmath_bank_sample`, `frequency`, `unit=%`, `validation_status`, `method`, `value`, `n_valid`, `target_count=27`, danh sách `sample_banks` thực sự sử dụng và ánh xạ `input_refs` từ mã ngân hàng đến bản ghi đầu vào. Hai trường cuối là list/dict trong Python và chuỗi JSON trong CSV. Khi so sánh các kỳ hoặc các phương pháp, đối chiếu thành phần mẫu vì các ngân hàng có thể thiếu tỷ lệ hoặc trọng số.

Từ thư mục gốc repo, chạy lệnh sau khi nhận được file đầu vào đã duyệt. Thay đường dẫn đầu vào bằng vị trí snapshot thực tế.

```powershell
python -m src.preprocessing.bank_benchmarks path/to/bank_indicators.csv data/processed/bank_benchmarks.csv
python -m unittest discover -s tests -p test_bank_benchmarks.py -v
```
