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

Khi chỉ thay dữ liệu, dùng backup của release đã kiểm định cùng một thư mục đích mới. Ví dụ dưới dùng biến $manifest cho đường dẫn biên nhận backup và $artifacts cho thư mục mới. Lệnh thứ hai chỉ lập kế hoạch. Sau khi duyệt đúng digest và ngân sách, thêm --apply --cost-reviewed --snapshot <sha256> vào lệnh đó để đồng bộ. Snapshot giữ checksum và release gốc của từng artifact được dùng lại.

~~~powershell
.\scripts\platform.ps1 artifacts --manifest $manifest --destination $artifacts
.\scripts\platform.ps1 publish-backup --manifest $manifest --artifact-dir $artifacts
~~~

Khi cloud tạm ngắt, dừng instance đang lỗi rồi dùng **start --database offline**. Trang công khai hiển thị ngày snapshot. Scheduler lưu lỗi và giữ bản phát hành trước giao dịch. Khi cloud trở lại, dùng **stop** và **start --database postgres**, kiểm release ID qua **status**. Nếu scheduler Windows cần rollback, dùng XML của tác vụ trước chuyển đổi đã được xuất vào thư mục runtime riêng của máy. [Manifest phát hành](database/blob_publication.json) · [Sơ đồ và schema](DATABASE_ERD.md) · [Vận hành](HANDOVER.md)

Biên nhận trên Git trỏ gói PostgreSQL của release a3e765a3. Azure lưu 8 object mới với 372.953 byte và tái sử dụng 8 object cũ. Đã tải lại đủ 16 object (524.526 byte). SHA-256 của file dump giống bản đã phục hồi trên PostgreSQL trống với 12 bảng và 5.230 quan sát. [Biên nhận backup](database/blob_publication.json)
