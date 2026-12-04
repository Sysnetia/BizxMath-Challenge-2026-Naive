# Google Drive và tác vụ Windows

Tác vụ đọc hai thư mục đã được duyệt, **0.RAW** và **OCR 27 MÃ**. Trong tệp riêng `data/raw/pipeline/config.json`, đặt `drive_folder_ids` thành một mảng chứa đúng hai folder ID do chủ dự án cung cấp. Connector kiểm tra cả hai định danh trước khi gọi Drive. Chia sẻ hai thư mục với tài khoản Google có quyền Viewer và bật Google Drive API trong dự án của OAuth Desktop Client.

Trên máy chạy tác vụ, mở PowerShell bằng cùng tài khoản Windows mà scheduler sử dụng. Giữ tệp OAuth Desktop Client ở thư mục riêng ngoài Git. Lệnh dưới mở trình duyệt để người vận hành xác nhận quyền `drive.readonly` một lần. Sau khi xác nhận, công cụ kiểm thử refresh và lưu Application Default Credentials dưới `%USERPROFILE%/.bizmath/google/application_default_credentials.json` trên Windows. Connector tự đọc tệp này dưới cùng tài khoản scheduler. [Hướng dẫn ADC của Google](https://cloud.google.com/docs/authentication/set-up-adc-local-dev-environment)

```powershell
python -m pip install -r requirements/drive.txt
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

## Kiểm tra quyền đọc metadata từ GitHub Actions

Ngày 04/12/2026, project `bizmath` đã triển khai service account riêng, pool và OIDC provider bên dưới. Readback tại Google cho thấy hai tài nguyên WIF ở trạng thái ACTIVE, service account có 0 key do người dùng tạo, 0 vai trò IAM cấp project và một binding impersonation theo repository. GitHub chạy workflow từ main, nhận token 300 giây với scope `drive.metadata.readonly` và xác minh hai thư mục bằng đúng hai request. Cờ thử nghiệm đã trả về `false`. [Lượt chạy WIF và Drive](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/actions/runs/47178879246)

Lúc 01:58 ICT ngày 04/12/2026, `permissions.list` trả vai trò trực tiếp `reader` cho đúng email service account trên cả hai thư mục. Lượt xác thực lại sau khi thay vai trò cũng đọc đủ hai thư mục. Ngày 04/12/2026 chủ dự án chốt giữ nguyên cấu hình chia sẻ hiện tại. [Lượt xác minh sau khi cấp Viewer](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/actions/runs/47179784298) Kết quả `files.get` cho biết danh tính truy cập thành công nhưng không xác định ACL nào đã cấp quyền. Chi tiết kiểm tra ACL lưu trong hồ sơ riêng của người vận hành. Phép thử chỉ xử lý ID, loại và trạng thái thùng rác của thư mục gốc. Kiểm kê tên tệp, đọc RAW/OCR và chuyển dữ liệu lên Azure có phạm vi quyền riêng. [Quyền chia sẻ trên Drive](https://developers.google.com/workspace/drive/api/guides/manage-sharing)

Workflow `drive-metadata-admission.yml` mặc định tắt. Trước khi cấp Viewer hoặc bật workflow, lưu bằng chứng riêng rằng chủ nguồn cho phép GitHub Actions xử lý ID và metadata của hai thư mục. Quyền Viewer trên Drive có thể được kế thừa xuống thư mục con. Token của workflow dùng scope `drive.metadata.readonly` trong 300 giây và mã Python chỉ gọi `files.get` trên hai ID đã đối chiếu SHA-256. [Drive files.get](https://developers.google.com/workspace/drive/api/reference/rest/v3/files/get) · [Cấu hình token của action](https://github.com/google-github-actions/auth/blob/7c6bc770dae815cd3e89ee6cdf493a5fab2cc093/action.yml)

1. Dùng dự án `bizmath` (số `537925556396`), đã đối chiếu với cấu hình OAuth Desktop đang dùng. Bật Google Drive API, IAM API, Security Token Service API và IAM Service Account Credentials API. Service account đã triển khai là `bizmath-drive-metadata`. Khi tạo, giữ trống vai trò IAM cấp dự án, khóa JSON và ủy quyền toàn miền. Sau khi nhận quyền nguồn, chủ hai thư mục chia sẻ **0.RAW** và **OCR 27 MÃ** ở mức Viewer cho `bizmath-drive-metadata@bizmath.iam.gserviceaccount.com`. Tra hai ID trong cấu hình riêng của máy vận hành.
2. Dùng các ID đã triển khai `bizmath-drive-github` cho pool riêng và `github-main-admission` cho OIDC provider duy nhất trong pool. Đặt issuer `https://token.actions.githubusercontent.com`, audience mặc định của provider và `google.subject=assertion.sub`. Với từng claim `repository_id`, `repository_owner_id`, `repository`, `ref`, `event_name`, `workflow_ref`, ánh xạ `attribute.<claim>=assertion.<claim>`. Áp dụng nguyên điều kiện CEL bên dưới. [Liên kết danh tính trên Google Cloud](https://cloud.google.com/iam/docs/workload-identity-federation-with-deployment-pipelines) · [Các claim của GitHub](https://docs.github.com/en/actions/reference/security/oidc)

   ```cel
   assertion.repository_id == '1456500917' &&
   assertion.repository_owner_id == '183995389' &&
   assertion.repository == 'Sysnetia/BizxMath-Challenge-2026-Naive' &&
   assertion.ref == 'refs/heads/main' &&
   assertion.event_name == 'workflow_dispatch' &&
   assertion.workflow_ref == 'Sysnetia/BizxMath-Challenge-2026-Naive/.github/workflows/drive-metadata-admission.yml@refs/heads/main'
   ```

3. Trong IAM của chính service account trên, cấp `roles/iam.workloadIdentityUser` cho `principalSet://iam.googleapis.com/projects/537925556396/locations/global/workloadIdentityPools/bizmath-drive-github/attribute.repository_id/1456500917`. Giới hạn quyền sửa workflow và mã nó nạp bằng quy trình duyệt nhánh `main`. [Cấp quyền cho danh tính liên kết](https://cloud.google.com/iam/docs/workload-identity-federation-with-deployment-pipelines#access)
4. Trong GitHub **Settings → Secrets and variables → Actions**, tạo hai repository secrets `BIZMATH_DRIVE_RAW_ROOT`, `BIZMATH_DRIVE_OCR_ROOT` chứa hai ID tương ứng. Đặt repository variables `BIZMATH_DRIVE_SERVICE_ACCOUNT` bằng email trên và `BIZMATH_DRIVE_WIF_PROVIDER` bằng `projects/537925556396/locations/global/workloadIdentityPools/bizmath-drive-github/providers/github-main-admission`. Sau khi xác nhận bằng chứng quyền nguồn còn hiệu lực, đặt `BIZMATH_DRIVE_METADATA_APPROVED=true`.
5. Chọn **Actions → Verify access to approved Drive roots → Run workflow → main**. Mỗi lượt gửi tối đa hai yêu cầu Drive, chỉ lấy `id,mimeType,trashed`. Lượt đạt trả về `{"requests": 2, "verified_roots": 2}`. Lưu URL lượt chạy cùng bằng chứng quyền nguồn. Khi kết thúc phép thử hoặc khi thu hồi quyền, đặt biến phê duyệt thành `false`. Khi thu hồi, gỡ binding IAM và quyền Viewer trên cả hai thư mục.

## Danh mục nội bộ trên Azure

Hai manifest Drive đã kiểm SHA-256 cung cấp cây thư mục, ID, phiên bản, kích thước, dấu vết nguồn và checksum cho từng tệp. Danh mục được lưu bất biến trong container private `metadata/banking-financials/directory/` và trong schema `bizmath_team_drive` trên PostgreSQL. Ngày 04/12/2026, bản `55f2a293569b63a022b5cd69bd7d1e4234154b56f924db7ff25588427bec3cba` có 649 mục (594 tệp, 55 thư mục), 305.559 byte. Đã đọc lại và đối chiếu checksum của cả hai đích. Lượt kế tiếp thêm 0 phiên bản, 0 lần tải lên và 0 lần tải nội dung từ Blob. Tại phiên bản này 6 bản gốc đã cache và 588 tệp còn lại đang chờ bằng chứng cho phép lưu nội dung tương ứng trên cloud.

Từ môi trường vận hành Windows đã cấu hình xác thực, nạp writer rồi chạy `python -m src.ingestion.drive_cloud_catalog --data-dir "$env:BIZMATH_DATA_DIR" --verify`. Biến thư mục luôn trỏ tới kho riêng chứa hai manifest. Mỗi lần phát hành thành công lưu biên nhận trong `raw/pipeline/drive_cloud_catalog/verified.json`. Sau lần đầu, entrypoint `python -m src.pipeline daily` do Windows Scheduler gọi tự cập nhật phiên bản mới, bảo toàn phiên bản trước. Hạn mức tải Drive và số request lấy từ cấu hình pipeline. Bản gốc chỉ chuyển sang Azure khi biên nhận ràng buộc file ID, đúng phiên bản, SHA-256 và quyền lưu trữ. Phần chạy GitHub bằng WIF hiện xác minh hai thư mục gốc; tác vụ kiểm kê đầy đủ vẫn chạy ở máy scheduler.

Chế độ nghiên cứu đã xác thực cung cấp `GET /api/v1/team/drive-catalog?limit=50&offset=0` và `GET /api/v1/team/finance-coverage`. Launcher nạp login PostgreSQL chỉ đọc danh mục riêng nếu đã cấu hình cho tài khoản hệ điều hành. Các phản hồi dùng `Cache-Control: no-store`. Để khởi tạo login trên máy vận hành, quản trị viên chạy `. ./scripts/db_session.ps1 -InitializeTeamMetadata`; file cấu hình đăng nhập được bảo vệ bằng Windows DPAPI. Khi triển khai lại schema danh mục, dùng `--init-schema` với phiên admin và writer đã nạp.
