# Phục hồi PostgreSQL và dữ liệu công khai

Snapshot PostgreSQL công khai đã có logical backup trong container processed và các artifact, migration, manifest trong metadata. Mỗi đường dẫn gắn với release và SHA-256. Máy vận hành đã kiểm nội dung thực tế của 16 object và phục hồi 12 bảng trong database thử mới. Azure Flexible Server cũng giữ backup dịch vụ trong 7 ngày. Khôi phục PITR qua Azure tạo server khác và cần phê duyệt chi phí riêng.

1. Cài Python 3.12, requirements-postgres.txt, requirements-azure.txt cùng PostgreSQL client 16. Đăng nhập Azure CLI dưới identity được quyền đọc hai container.
2. Chọn một thư mục đích mới. Lệnh dưới tra manifest đã pin trong repository, kiểm SHA, dung lượng, container và đường dẫn của từng object trước khi xuất cả gói.
3. Dùng database rỗng riêng để diễn tập. Đặt BIZMATH_RESTORE_DSN trong môi trường tiến trình bằng trình quản lý secret. Dùng TLS xác minh đầy đủ cho server remote. Lệnh restore từ chối khi schema bizmath đã tồn tại.
4. Đối chiếu release ID, checksum bảng, báo cáo và số dòng. Mở API bằng reader đã cấp role trên database phục hồi. Bản gốc vẫn phục vụ cho tới khi người vận hành duyệt chuyển kết nối.

```powershell
.\scripts\platform.ps1 download-backup --destination "$HOME\bizmath-recovery\review-01"
$receipt = Get-ChildItem -LiteralPath "$HOME\bizmath-recovery\review-01" -Filter "bizmath-*-v*.json"
.\scripts\platform.ps1 restore --manifest $receipt.FullName
```

Để làm mới bản backup, chạy **backup** rồi dùng **publish-backup --manifest** để xem số object và byte thay đổi. Nguồn mới hoặc cần phục hồi phải đi qua đúng danh sách quyền của bản phân phối. Quyền tài chính nội bộ áp dụng cho dữ liệu trên máy. Giữ ACL của hồ sơ, chứng từ và dữ liệu nghiên cứu khi sao lưu local theo quy trình riêng.

Khi cloud tạm ngắt, dừng instance đang lỗi rồi dùng **start --database offline**. Trang công khai hiển thị ngày snapshot. Scheduler lưu lỗi và giữ bản phát hành trước giao dịch. Khi cloud trở lại, dùng **stop** và **start --database postgres**, kiểm release ID qua **status**. Nếu scheduler Windows cần rollback, dùng XML của tác vụ trước chuyển đổi đã được xuất vào thư mục runtime riêng của máy. [Manifest phát hành](database/blob_publication.json) · [Sơ đồ và schema](DATABASE_ERD.md) · [Vận hành](HANDOVER.md)

Gói backup PostgreSQL trên Blob dùng release ghi trong biên nhận blob_publication.json. Bản public ngày 03/12, release a3e765a3, có backup riêng tại thư mục backups trong runtime home của máy vận hành. Đã khôi phục file dump 343.815 byte vào PostgreSQL 16 trống và đối chiếu checksum của 12 bảng, gồm 5.230 quan sát. Để chọn bản mới, truyền manifest bizmath-a3e765a3…-v1.json ở thư mục này. [Biên nhận phát hành dữ liệu](../data/metadata/azure_publication.json)
