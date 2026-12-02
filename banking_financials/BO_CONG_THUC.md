# Bộ dữ liệu BCTC và chỉ số tài chính 27 ngân hàng

## Chọn tệp

- **BCTC_27_ngan_hang_da_hieu_chinh.xlsx** là dữ liệu BCTC cuối để dùng tiếp. Sheet `BCTC` chứa 297 dòng mã–năm từ 2015 đến 2025, đơn vị triệu VND. Sheet `Tra cứu` giữ nguyên bằng chứng của workbook nguồn. Sheet `Nhật ký hiệu chỉnh` ghi 31 vị trí đã sửa, số cũ, số mới, đơn vị, nguồn và phạm vi. Tra cứu số cập nhật tại sheet `BCTC`.
- **Chi_so_tai_chinh_27_ngan_hang_2015_2025.xlsx** chứa dữ liệu đầu vào đã hiệu chỉnh và các công thức Excel theo từng dòng. Bảng chỉ số đã có giá trị lưu sẵn để đọc ngay. Nếu đổi cấu trúc bảng hoặc thêm mã–năm, chạy lại module để dựng các tham chiếu.
- **annual_ratios.csv** là bảng kết quả đã tính để IT nạp. ZIP bàn giao trước đã có bảng này tại `data/annual_ratios.csv`. **financials_clean.csv** là bảng BCTC đã sửa dạng CSV. **correction_impact.csv** ghi tỷ lệ thay đổi tại năm sửa và năm kế tiếp.
- **financial_indicators.py** là lệnh chạy chỉ số tài chính riêng, dùng cùng bộ tính với mô-đun website `bank_valuation.py`. Hai tệp Python cùng nằm trong gói. Lệnh này chỉ cần BCTC và bảng bằng chứng. P/B, P/E và vốn hóa thuộc phần định giá theo phiên trong gói trước.

## Công thức

Các giá trị mang đuôi `_pct` ở thang 0–100. Excel và CSV dùng cùng thang. Các tỷ lệ yêu cầu đủ các đầu vào và mẫu số dương. Đầu kỳ lấy đúng mã và đúng năm liền trước, hoặc giá trị đầu kỳ có bằng chứng trong `opening_overrides.csv`. Khi thiếu đầu kỳ, các tỷ lệ liên quan để trống.

| Cột | Cách tính |
| --- | --- |
| `roe_pct` | 100 × LNST / [(vốn đầu kỳ + vốn cuối kỳ) / 2] |
| `roa_pct` | 100 × LNST / [(tài sản đầu kỳ + tài sản cuối kỳ) / 2] |
| `npl_pct` | 100 × trị tuyệt đối nợ nhóm 3–5 / cho vay khách hàng gộp |
| `casa_pct` | 100 × trị tuyệt đối tiền gửi không kỳ hạn khách hàng / tổng tiền gửi khách hàng |
| `cir_pct` | 100 × trị tuyệt đối chi phí hoạt động / tổng thu nhập hoạt động |
| `npl_coverage_pct` | 100 × trị tuyệt đối dự phòng cho vay khách hàng / nợ xấu khách hàng |
| `ldr_pct` | 100 × trị tuyệt đối cho vay khách hàng gộp / tiền gửi khách hàng |
| `asset_growth_pct`, `loan_growth_pct`, `deposit_growth_pct`, `pat_growth_pct` | 100 × (số kỳ này / số cùng kỳ năm trước − 1), lần lượt cho tài sản, dư nợ gộp, tiền gửi khách hàng và LNST |
| `nim_pct` | 100 × thu nhập lãi thuần / tài sản sinh lãi bình quân cùng phạm vi. Cột để trống vì nguồn hiện thiếu mẫu số đồng nhất |
| `nim_reported_pct` | NIM theo công bố của ngân hàng. Nguồn năm 2025 xác minh được trong gói là TCB 3,8% |

## Chạy lại

```bash
python -m pip install -r requirements.txt
python financial_indicators.py --corrected-workbook BCTC_27_ngan_hang_da_hieu_chinh.xlsx --out ./chay_lai
python build_formula_workbook.py --data ./chay_lai
```

Nếu chạy từ workbook ban đầu, dùng `--original-workbook "BCTC_27_ma_cap_nhat_3_4 (1).xlsx"` thay cho tham số `--corrected-workbook`. Chế độ này đối chiếu lại số cũ trước khi áp 31 hiệu chỉnh và tạo bản Excel mới kèm nhật ký.

Hai chế độ đã chạy trên dữ liệu thật và cho cùng kết quả với bảng trong ZIP trước. Đã kiểm tra 31 ô thay đổi, dữ liệu sheet `Tra cứu`, 297 dòng kết quả và 3.267 công thức có giá trị lưu khớp CSV.
