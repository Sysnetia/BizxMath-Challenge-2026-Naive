# Google Drive và tác vụ Windows

Tác vụ đọc hai thư mục đã được duyệt, **0.RAW** và **OCR 27 MÃ**. Trong tệp riêng `data/raw/pipeline/config.json`, đặt `drive_folder_ids` thành một mảng chứa đúng hai folder ID do chủ dự án cung cấp. Connector kiểm tra cả hai định danh trước khi gọi Drive. Chia sẻ hai thư mục với tài khoản Google có quyền Viewer và bật Google Drive API trong dự án của OAuth Desktop Client.

Trên máy chạy tác vụ, mở PowerShell bằng cùng tài khoản Windows mà scheduler sử dụng. Giữ tệp OAuth Desktop Client ở thư mục riêng ngoài Git. Lệnh dưới mở trình duyệt để người vận hành xác nhận quyền `drive.readonly` một lần. Sau khi xác nhận, công cụ kiểm thử refresh và lưu Application Default Credentials dưới `%USERPROFILE%/.bizmath/google/application_default_credentials.json` trên Windows. Connector tự đọc tệp này dưới cùng tài khoản scheduler. [Hướng dẫn ADC của Google](https://cloud.google.com/docs/authentication/set-up-adc-local-dev-environment)

```powershell
python -m pip install -r requirements-drive.txt
python -B -m src.data_collection.drive_auth --client-file "<đường-dẫn-Desktop-Client-JSON>"
```

Dùng `--renew` khi cần cấp lại quyền cho cùng OAuth client. Giữ thông tin xác thực và các folder ID ngoài Git và Azure. Nếu Google trả lỗi hoặc từ chối quyền, kiểm tra Drive API, danh sách test users và tài khoản đang đăng nhập trong Google Cloud Console.

Mỗi lượt duyệt cây thư mục qua `files.list` với phân trang và checkpoint theo thư mục. Đặt `drive_max_bytes` bằng 0 cho lượt chỉ kiểm kê. Với ngân sách tải dương, connector chỉ đọc binary có quyền `canDownload`, phiên bản, kích thước và checksum nguồn đủ để đối chiếu. MIME của Google Workspace và shortcut được giữ ở mức metadata. Connector lưu manifest phiên bản và object SHA-256 dưới `data/raw/team_drive/`. Mỗi lượt có thể duyệt lại metadata để phát hiện thay đổi hoặc di chuyển. Hai file cùng SHA trỏ về một object. HTTP 429/503 ghi thời điểm thử lại. [Drive API files.list](https://developers.google.com/workspace/drive/api/reference/rest/v3/files/list)

`python -m src.pipeline status --data-dir <data>` hiển thị biên nhận của lượt chạy gần nhất. `BLOCKED` do thiếu OAuth khác với lỗi HTTP của Google. Chênh lệch checksum giữ nguyên manifest hợp lệ trước đó. Dữ liệu Drive phục vụ bàn giao local. Việc đưa một file lên Azure hoặc công bố cần xác minh quyền riêng của file đó.

Với tài liệu BCTC đã tải, bên bàn giao có thể cung cấp `data/raw/financials/drive_receipts.json`, một object JSON có khóa là file ID. Mỗi mục gồm `version`, `sha256`, `bank`, `year`, `original_source_url`, `rights_evidence` và `allow_local_processing`. Python đối chiếu đúng phiên bản với manifest Drive và checksum trước khi đọc PDF hoặc OCR. File thiếu bằng chứng sẽ có mục tương ứng trong hàng chờ riêng.

Tác vụ Windows hiện có dùng tên `BIZMATH-Macro-Update`. Kiểm tra action, giờ trigger, mã thoát và đối chiếu với run ID cùng thời gian trong nhật ký pipeline. Máy cần bật và cho phép tác vụ chạy lúc 22:15 ICT.

```powershell
(Get-ScheduledTask -TaskName BIZMATH-Macro-Update).Actions
(Get-ScheduledTask -TaskName BIZMATH-Macro-Update).Triggers
Get-ScheduledTaskInfo -TaskName BIZMATH-Macro-Update
```

## Chuyển sang cloud

Nhóm xác nhận chưa cấu hình Workload Identity Federation trên Google Cloud. Quản trị viên Google cần cấp Viewer cho tài khoản dịch vụ ở đúng hai thư mục, cho phép workflow đã duyệt nhận token ngắn hạn, và chỉ đưa phiên bản có quyền cloud vào kế hoạch đồng bộ. Khi có cấu hình, thử liệt kê hai root, checkpoint thay đổi và chạy lại để đối chiếu số byte. [Hướng dẫn liên kết danh tính của Google](https://cloud.google.com/iam/docs/workload-identity-federation-with-deployment-pipelines)
