# Google Drive và tác vụ Windows

`src.pipeline daily` nhận thư mục từ biến môi trường `BIZMATH_DRIVE_FOLDER_ID` hoặc trường `drive_folder_id` trong `data/raw/pipeline/config.json` trên máy vận hành. Chia sẻ thư mục cho danh tính chạy tác vụ với quyền Viewer.

Với tài khoản Google được chia sẻ thư mục, dùng OAuth client dạng Desktop có Drive API v3 được bật. Trên máy chạy tác vụ, đăng nhập một lần với cùng tài khoản hệ điều hành mà Windows Task Scheduler sử dụng. Tệp client và thông tin xác thực ADC thuộc kho riêng của người vận hành. [Hướng dẫn chính thức của Google](https://cloud.google.com/docs/authentication/set-up-adc-local-dev-environment)

```powershell
python -m pip install -r requirements-drive.txt
gcloud auth application-default login --client-id-file="$env:BIZMATH_GOOGLE_DESKTOP_CLIENT" --scopes=https://www.googleapis.com/auth/drive.readonly
```

Có thể dùng ADC đã được hệ thống cấp sẵn quyền đọc Drive. Với tệp đã công bố công khai, connector cũng hỗ trợ API key giới hạn cho Drive API trong `BIZMATH_DRIVE_API_KEY`. Tài khoản được chia sẻ thư mục riêng cần xác thực danh tính qua OAuth. Giữ token, API key, client JSON và folder ID ở ngoài Git.

Mỗi lượt duyệt cây thư mục qua `files.list` với phân trang và checkpoint theo thư mục. Đặt `drive_max_bytes` bằng 0 cho lượt chỉ kiểm kê. Với ngân sách tải dương, connector chỉ đọc binary có quyền `canDownload`, phiên bản, kích thước và checksum nguồn đủ để đối chiếu. MIME của Google Workspace và shortcut được giữ ở mức metadata. Connector lưu manifest phiên bản và object SHA-256 dưới `data/raw/team_drive/`. Mỗi lượt có thể duyệt lại metadata để phát hiện thay đổi hoặc di chuyển. Hai file cùng SHA trỏ về một object. HTTP 429/503 ghi thời điểm thử lại. [Drive API files.list](https://developers.google.com/workspace/drive/api/reference/rest/v3/files/list)

`python -m src.pipeline status --data-dir <data>` hiển thị biên nhận của lượt chạy gần nhất. `BLOCKED` do thiếu OAuth/API key khác với lỗi HTTP của Google. Chênh lệch checksum giữ nguyên manifest hợp lệ trước đó. Dữ liệu Drive phục vụ bàn giao local. Việc đưa một file lên Azure hoặc công bố cần xác minh quyền riêng của file đó.

Với tài liệu BCTC đã tải, bên bàn giao có thể cung cấp `data/raw/financials/drive_receipts.json`, một object JSON có khóa là file ID. Mỗi mục gồm `version`, `sha256`, `bank`, `year`, `original_source_url`, `rights_evidence` và `allow_local_processing`. Python đối chiếu đúng phiên bản với manifest Drive và checksum trước khi đọc PDF hoặc OCR. File thiếu bằng chứng sẽ có mục tương ứng trong hàng chờ riêng.

Tác vụ Windows hiện có dùng tên `BIZMATH-Macro-Update`. Kiểm tra action, giờ trigger, mã thoát và đối chiếu với run ID cùng thời gian trong nhật ký pipeline. Máy cần bật và cho phép tác vụ chạy lúc 22:15 ICT.

```powershell
(Get-ScheduledTask -TaskName BIZMATH-Macro-Update).Actions
(Get-ScheduledTask -TaskName BIZMATH-Macro-Update).Triggers
Get-ScheduledTaskInfo -TaskName BIZMATH-Macro-Update
```
