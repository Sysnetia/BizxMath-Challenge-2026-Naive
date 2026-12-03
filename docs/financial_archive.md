# Lưu trữ riêng RAW/OCR tài chính

Connector đọc manifest Drive đã kiểm SHA-256 của hai thư mục được duyệt. Các tệp PDF nằm trong container `documents`, OCR dạng Markdown, JSON hoặc text nằm trong `raw-data`. Mỗi container dùng một object theo SHA-256 dưới `banking-financials/objects/`. Container `metadata` giữ manifest bất biến dưới `banking-financials/manifests/`. Mỗi manifest lưu tên và đường dẫn gốc trên Drive, ID, phiên bản, ngân hàng, kỳ, loại báo cáo, MIME, kích thước, checksum, URL nguồn, căn cứ quyền và liên kết bản gốc khi có.

## Chuẩn bị biên nhận và duyệt chi phí

Bên bàn giao đặt biên nhận vào `data/raw/financials/drive_receipts.json`, khóa theo Drive file ID. Mỗi mục cần các trường `version`, `sha256`, `bank`, `fiscal_period` (hoặc `year`), `report_type`, `original_source_url`, `azure_rights_url`, `independent_origin_verified`, `allow_azure_storage`, `allow_azure_metadata`. Ba trường xác nhận là boolean và phải phản ánh kiểm tra thực tế. Hai URL dùng địa chỉ HTTPS ổn định. OCR có thể ghi thêm `original_pdf_sha256`. Bên quản lý giữ các biên nhận cũ cần để restore trong object `versions` theo số phiên bản và cập nhật quyền nếu bị thu hồi. Quyền local tiếp tục theo hợp đồng trong [hướng dẫn Drive](drive_scheduler.md).

```powershell
python -m src.data_collection.financial_archive plan --data-dir data --save-plan
python -m src.data_collection.financial_archive plan --data-dir data --remote --save-plan
```

Lượt đầu tính giới hạn trên từ bản cache local. Lượt thứ hai đối chiếu object trên Azure qua Azure CLI và SDK của dự án. Đọc `raw/pipeline/financial_azure/latest-plan.json` và manifest trong `plans/` dưới thư mục dữ liệu. Khi thiếu inventory, số tài liệu và byte trên Drive còn chưa xác định. Kế hoạch trả về số byte thực sự cần upload, số byte tải để kiểm SHA, số file trùng và các lý do loại. Dự toán theo giá Hot LRS của account tại thời điểm duyệt, gồm dung lượng delta, giao dịch đọc/ghi và đường truyền cho việc xác minh hoặc restore. Với file lớn, SDK có thể chia nhiều giao dịch. Chỉ thực hiện khi có phê duyệt tài chính riêng cho SHA của manifest và tổng số byte.

## Upload và phục hồi

```powershell
python -m src.data_collection.financial_archive upload --data-dir data --snapshot $snapshot --max-files $fileLimit --max-bytes $byteLimit
python -m src.data_collection.financial_archive restore --data-dir data --snapshot $snapshot --dest $newPrivateDirectory --max-files $fileLimit --max-bytes $restoreByteLimit
```

Trần byte upload bao gồm cả đọc lại để xác minh. Lệnh ghi manifest sau các object. Nhật ký SHA và ETag giúp lượt chạy sau tái sử dụng object đã xác minh. Biên nhận từng phiên bản nằm trong `raw/pipeline/financial_azure/receipts/`. Restore kiểm quyền hiện hành, owner, byte và SHA-256 rồi xuất thư mục mới chứa object và manifest. Sau khi nguồn thay đổi, chạy lại chế độ plan và duyệt delta mới. Toàn bộ thông tin bàn giao và biên nhận thuộc kho riêng.
