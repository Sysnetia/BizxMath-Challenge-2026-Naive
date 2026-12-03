# Dữ liệu định giá ngân hàng cho IT

**Phiên chốt 01/12/2026, 27 ngân hàng.** Module đã chạy trên CSV Quỳnh bàn giao và workbook BCTC 2015–2025 có sheet `Tra cứu`. Chỉ số tài chính trong screener dùng FY2025 cho cả 27 mã. Phiên chốt có 27 giá giao dịch đối chiếu được, 7 mã có P/B và P/E năm, 7 vốn hóa theo cổ phiếu lưu hành đã xác minh và 20 ước tính vốn hóa theo cổ phiếu đăng ký. [Phương pháp và nghiệm thu](PHUONG_PHAP.md)

| Dữ liệu dùng cho website | Khóa | Kết quả |
| --- | --- | --- |
| `data/chart_daily.csv` | `symbol, price_date` | 59.924 dòng, 2.259 P/B và 2.013 P/E hợp lệ |
| `data/chart_windows.csv` | `cutoff_date, symbol, metric, window_years` | 216 tổ hợp cho bộ chọn 1/3/5/10 năm |
| `data/screener.csv` | `cutoff_date, symbol` | 27 dòng |
| `data/group_benchmarks.csv` | `cutoff_date, metric` | Hai trung vị chéo và số mã từng mẫu |
| `data/group_members.csv` | `cutoff_date, metric, symbol` | 54 quyết định đưa vào hoặc loại khỏi mẫu |
| `data/symbol_coverage.csv` | `symbol, metric` | Khoảng lịch sử thực có theo mã và hệ số |
| `data/field_coverage.csv` | `dataset, field` | Số ô có dữ liệu và tỷ lệ phủ từng cột |

## Chạy lại

Dùng Python 3.10+ và cài thư viện trong `requirements.txt`. Đặt workbook gốc cạnh thư mục giải nén hoặc truyền đường dẫn của workbook đã tải từ cuộc trò chuyện. `--prices` có thể trỏ tới CSV mới cùng cấu trúc và cùng đơn vị; yêu cầu chuỗi lịch sử đầy đủ nếu xuất lại biểu đồ lịch sử. Tên tệp có khoảng trắng cần đặt trong dấu ngoặc kép.

```bash
python -m pip install -r requirements.txt
python bank_valuation.py \
  --prices "./ALL_BANKS_daily_market_cap (1).csv" \
  --workbook "./BCTC_27_ma_cap_nhat_3_4 (1).xlsx" \
  --evidence ./inputs \
  --financial-year 2025 \
  --out ./data_new
python verify_delivery.py --data ./data_new --evidence ./inputs
```

Mặc định ngày chốt là ngày có giá mới nhất trong CSV, theo ngày giao dịch Việt Nam. Có thể cố định bằng `--cutoff YYYY-MM-DD`. Bằng chứng đi kèm kết thúc ở phiên 01/12/2026. Trước khi xuất hệ số cho phiên mới, bổ sung giá đóng cửa giao dịch chưa điều chỉnh vào `inputs/raw_trade_prices.csv`, xác minh lại số cổ phiếu và phạm vi ngày trong `share_basis.csv`, rồi thêm mốc công bố, BCTC năm hoặc sự kiện quyền nếu phát sinh. Khi chỉ thay file giá DNSE, module vẫn tạo các dòng giá mới và nêu phần bằng chứng còn thiếu. Từ điển dữ liệu ghi cấu trúc từng bảng đầu vào và đầu ra. [Từ điển dữ liệu](TU_DIEN_DU_LIEU.md)

## Nguồn và phạm vi

Phiên Cloud không có checkout `BizxMath-Challenge-2026-Naive`. Tìm kiếm workspace, GitHub công khai và Drive được kết nối không thấy repo, README dự án, `Chi_so_tai_chinh.xlsx` hay `Ban_giao_phan_tich_27_ngan_hang.zip`. Gói này là module độc lập để IT tích hợp. Workbook đính kèm, notebook thu thập và CSV Quỳnh được dùng làm đầu vào. Notebook được đọc như tài liệu mô tả nguồn và công thức. Các lệnh cài thư viện, tải tệp trong notebook không được thực thi. Hai báo cáo CFA được đọc qua Drive. Workbook nguồn giữ nguyên SHA-256 trong `input_sha256.txt`.
