# Tái tạo bản BCTC hiệu chỉnh từ luồng cũ

`xu_ly_bctc.py` là bản tích hợp từ tệp Python người dùng gửi. Hai lệnh `chot` và `ocr` giữ luồng cũ. Lệnh mới `hieu-chinh` chạy hàm `finalize_report` của luồng cũ để kiểm tra hoặc tạo bản chốt 14 chỉ tiêu. Sau đó lệnh đối chiếu số cũ với `inputs/corrections.csv`, áp hiệu chỉnh và xuất workbook kèm sheet `Nhật ký hiệu chỉnh`. Khi chạy lại, chọn tên tệp đầu ra mới.

```bash
python -m pip install -r requirements.txt
python xu_ly_bctc.py hieu-chinh "BCTC_27_ma_cap_nhat_3_4 (1).xlsx" BCTC_tai_tao.xlsx
python financial_indicators.py --corrected-workbook BCTC_tai_tao.xlsx --out chi_so_tai_tao
```

`minh_chung/` có mã gốc, bản diff và kết quả kiểm tra. Đã chạy trực tiếp trên workbook đã chốt mà người dùng cung cấp. Lệnh `chot` xác nhận đúng phiên bản. Lệnh `hieu-chinh` tạo bản mới có đúng 31 ô thay đổi trong sheet `BCTC`. Mỗi ô khớp tọa độ, số cũ và số mới trong nhật ký. Sheet `Tra cứu` khớp bản cũ. Hai CSV tái tạo khớp từng byte với gói bổ sung đã gửi.

Chế độ `ocr` thuộc luồng cũ và cần gói OCR cùng workbook danh mục như mô tả trong mã gốc. Minh chứng lần này bắt đầu từ workbook đã chốt được cung cấp.
