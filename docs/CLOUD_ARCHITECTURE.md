# Azure, lịch chạy và bàn giao vận hành

Ngày 03/12/2026, PostgreSQL Flexible Server đã được tạo theo phê duyệt trong resource group hiện có. Kết nối SQL trực tiếp vào database `bizmath` trả về PostgreSQL 16.15 và TLS 1.3 với kiểm tra cả CA và hostname. GitHub-hosted runner đã kiểm chứng hai bảng CSV phát hành trên PR. Lịch phát hành production độc lập với máy local vẫn chờ nghiệm thu. [Biên nhận Azure](cloud_status.json) · [PR #12](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/pull/12) · [Kết quả GitHub Actions](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/actions/runs/47119189523)

```mermaid
flowchart TD
    Source["API và báo cáo được duyệt"] --> Ingest["Python ETL, kiểm định và quyền từng nguồn"]
    Ingest --> Lake["4 container Blob private, object SHA-256"]
    Ingest --> SQL["PostgreSQL bizmath, transaction và release ID"]
    SQL --> API["FastAPI, role chỉ đọc"] --> UI["5 trang, SSE"]
    Local["Drive và tài chính nghiên cứu local"] --> Research["Kho nghiên cứu, phiên thành viên"]
    GitHub["GitHub runner, kiểm checksum trong PR"] --> Receipt["CSV và biên nhận phát hành"]
    GitHub -. "OIDC chờ cấu hình" .-> Lake
    Lake -. "Staging FX và scheduler chờ cutover" .-> SQL
```

## Tài nguyên và chi phí

| Hạng mục | Kết quả kiểm tra |
| --- | --- |
| Subscription | Azure for Students, Enabled, spending limit On. Resource group `rg-bizmath` ở Southeast Asia; Storage và PostgreSQL ở Malaysia West. Azure Policy cho phép Malaysia West, East Asia, India South Central, Japan East và Korea Central. |
| PostgreSQL | `bizmath-postgres`, B1ms, 1 vCore, RAM 2 GiB, Premium SSD P4 32 GiB, tự tăng dung lượng tắt, HA tắt, geo-backup tắt, PITR 7 ngày. Sau khi đăng ký provider, quota region trả 1/24 cores tổng và 1/8 cores dòng BS đã dùng. |
| Azure Blob | `bizmathstorage2026`, Standard_LRS, HTTPS/TLS tối thiểu 1.2, shared key tắt, public container access tắt. Bốn container private là `raw-data`, `documents`, `processed`, `metadata`. Network mặc định Allow với xác thực Azure. Soft delete 7 ngày cho blob và container. Native blob versioning chưa bật; ứng dụng duy trì phiên bản bằng object và manifest theo checksum. UsedCapacity 104.982.062 byte lúc 12:47 UTC trước triển khai database. |
| ACA | Region có loại resource Jobs; provider chưa đăng ký. ARM báo 0/0 managed environments, chưa có environment, registry, job hay Log Analytics. |
| Thực chi | Cost Management MonthToDate trả 0,00005496 USD trước khi database phát sinh thời gian chạy. Truy vấn sau bị HTTP 429. Dữ liệu billing có độ trễ. Có 0 budget tại thời điểm audit. |

Retail USD Malaysia West quan sát cùng ngày là 0,0234 USD/giờ B1ms và 0,1242 USD/GB-tháng storage. 730 giờ và 32 GB tương ứng **21,0564 USD/tháng** trước ưu đãi, thuế, mạng và dịch vụ bổ sung. Tháng 744 giờ tương ứng 21,384 USD. Backup LRS tính thêm 0,095 USD/GB-tháng phần vượt dung lượng backup bao gồm. Kết nối SQL dùng pool nhỏ dùng chung compute. Blob storage, số giao dịch, egress, PITR restore sang server thứ hai, private endpoints/DNS, registry, lưu log và dịch vụ lưu secret có thể phát sinh phí riêng. [Azure Retail Prices API](https://prices.azure.com/api/retail/prices) · [Backup PostgreSQL](https://learn.microsoft.com/en-us/azure/postgresql/backup-restore/concepts-backup-restore)

Trang Azure for Students công bố ưu đãi 12 tháng cho tài khoản đủ điều kiện với 750 giờ B1ms/tháng, 32 GB storage và 32 GB backup. Số dư credit và ngày hết hạn của tài khoản chưa xác minh được qua ARM. Chủ tài khoản mở **Azure Sponsorships → Balance** để đọc số dư và hạn dùng dưới đồ thị, **Azure Portal → Subscriptions → Azure for Students → Free services** để kiểm tra ba meter PostgreSQL. **Education → Overview** hiển thị mức sử dụng và thời gian còn lại. **Cost Management → Budgets** hỗ trợ cấu hình người nhận cảnh báo; budget báo khi vượt ngưỡng, spending limit của gói Students vẫn On. Quyền sử dụng Students áp dụng theo mục đích đào tạo, nghiên cứu phi thương mại và demo theo điều khoản của Microsoft. [Azure for Students](https://azure.microsoft.com/en-us/free/students/) · [Kiểm tra số dư](https://learn.microsoft.com/en-us/azure/cost-management-billing/manage/azurestudents-subscription-disabled) · [Chi phí và budget](https://learn.microsoft.com/en-us/azure/education-hub/navigate-costs)

## Scheduler và ngân sách từng lần chạy

| Workload | Bộ thực thi và bằng chứng |
| --- | --- |
| Kiểm tra phát hành | PR #12 chỉ thêm một workflow. Job `receipt` trên Linux kiểm tra SHA-256, số hàng và số chuỗi thực tế của 5.053 hàng MVP và 176 hàng supporting. Nhánh mặc định `main`; PR #12 đã đóng sau khi main nhận workflow qua PR #14. Job OIDC đọc Azure chạy qua `workflow_dispatch` hoặc cron `15 15 * * *` trên nhánh mặc định sau khi thiết lập. |
| Macro/industry | Chạy `src.pipeline` theo publication cadence hiện hành. Riêng nhánh `cloud-fx` hỗ trợ cửa sổ 14 ngày Norges Bank, hai chân cùng fixing, tối đa một request, 128 KiB response, timeout kết nối 8 giây/đọc 20 giây. Preview thật ngày 03/12 đọc 2.430 byte và 9 fixing đến 02/12. Lịch ngày làm việc 15:15 UTC = 22:15 ICT, tuân theo lịch đóng cửa và giờ nguồn trong registry. WDI/GEM, PDF và phần lịch sử tiếp tục ở pipeline đang nghiệm thu. |
| Checkpoint FX | Một lần chạy đã duyệt ghi original vào `raw-data/macro-industry/fx-staging/objects/<sha256>`, đọc lại và kiểm SHA, rồi tạo `metadata/pipeline-state/norges-fx/YYYY-MM-DD.json` với điều kiện create-only. Retry đọc lại receipt và metadata original, bỏ qua fetch khi đã xong. Original chưa có receipt sau sự cố được tái sử dụng. Kết quả này phục vụ staging. |
| Market, Drive, báo cáo, OCR, ratios, valuation, benchmark | Registry nguồn và quyền cloud của từng bản quyết định workload. Hồ sơ Drive mới/đã sửa kích hoạt catalog, extraction, financial rồi tính lại các đầu ra bị ảnh hưởng. Lịch thị trường phụ thuộc ngày giao dịch và feed được cấp quyền. Kho nội bộ cùng số liệu dẫn xuất tiếp tục trên máy vận hành trong lúc chờ quyền. |
| Chất lượng, phát hành PostgreSQL và backup | So sánh với release trước, hoàn thành workflow tài chính thuộc release, kiểm quyền, transaction có advisory lock, kiểm release ID rồi mới phát SSE. Với snapshot được dựng lại, truyền `--expected-release` lấy từ checkpoint đã chốt. Backup sau release có manifest/checksum, thử phục hồi vào database trống. Không dùng trạng thái tạm của runner làm mốc phát hành. |

GitHub Actions phù hợp cho kiểm chứng nhẹ trên repo private. Mức miễn phí còn lại phụ thuộc gói chủ repo; 31 lượt ở giới hạn 5 phút là tối đa 155 phút cho riêng job Azure-read. Tất cả job dừng sau khi hoàn thành. ACA Consumption có grant chung theo subscription 180.000 vCPU-giây và 360.000 GiB-giây/tháng. Ví dụ 0,25 vCPU/0,5 GiB, 300 giây × 31 lượt dùng 2.325 vCPU-giây và 4.650 GiB-giây, khoảng 0,084 USD phần compute theo retail trước grant. Khi cần private network cho DB, đánh giá ACA và IP egress thực tế sau khi có quota. Azure Functions timer phù hợp workload ngắn, nhưng thêm Function App, storage state và cấu hình runtime. Windows Task Scheduler vẫn chạy trong quá trình nghiệm thu. [Billing Container Apps](https://learn.microsoft.com/en-us/azure/container-apps/billing) · [Container Apps Jobs](https://learn.microsoft.com/en-us/azure/container-apps/jobs) · [GitHub billing](https://docs.github.com/en/actions/concepts/billing-and-usage) · [Schedule trên default branch](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)

## Identity và quyền truy cập

- PostgreSQL public endpoint chỉ nhận một IPv4 của máy vận hành. Kết nối yêu cầu `sslmode=verify-full`. Admin, ETL writer và API reader có thông tin đăng nhập riêng. Windows bảo vệ credential bằng DPAPI theo user; script nạp DSN vào process. Khi đổi IP, kiểm tra egress mới và thay chính xác một rule, giữ quyền cấp firewall ở vai trò vận hành. Sử dụng kênh mạng riêng hoặc egress cố định cho tác vụ cloud ghi DB. [Mạng của GitHub-hosted runners](https://docs.github.com/en/actions/concepts/runners/private-networking)
- Read-only Actions dùng `cloud-check` environment hạn chế ở `main`, federation đúng issuer, audience và subject thực tế của repo/environment. Cấp Storage Blob Data Reader ở đúng hai container `metadata` và `processed`. Đặt environment variables `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, rồi repository variable `BIZMATH_CLOUD_CHECK_ENABLED=true`. Hiện phần Azure OIDC chưa được cấp. Xác thực local dùng Azure CLI; image dành cho ACA dùng managed identity. [GitHub OIDC với Azure](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-azure)
- Workflow ghi FX là thay đổi local riêng. Chỉ bật `BIZMATH_FX_STAGING_ENABLED` sau khi cho phép staging và cấp identity riêng, với điều kiện Azure RBAC/ABAC giới hạn đúng hai prefix FX. Cần đọc properties của hai container và quyền đọc/tạo blob tại các prefix. Workflow giữ concurrency 1, không có quyền thay publication manifest hay ghi PostgreSQL. [Điều kiện quyền Azure Blob](https://learn.microsoft.com/en-us/azure/storage/blobs/storage-auth-abac)
- Drive production chờ quyền xử lý/lưu cloud cho đúng từng phiên bản. Mục tiêu xác thực là Service Account Viewer chia sẻ riêng hai thư mục `0.RAW` và `OCR 27 MÃ`, liên kết Workload Identity Federation để nhận token ngắn hạn. Đếm inventory theo từng root trước khi cho phép download, chỉ scan phần đổi và dùng OCR có sẵn. OAuth External/Testing có thể hết refresh token sau 7 ngày khi dùng Drive scope. Thu hồi/rotate credential đã từng hiện trong log tại chủ tài khoản trước khi cấp quyền cloud. [Google về hết hạn token](https://developers.google.com/identity/protocols/oauth2#expiration) · [WIF](https://cloud.google.com/iam/docs/workload-identity-federation) · [Vận hành Drive](drive_scheduler.md)

## Lệnh và nghiệm thu cutover

Chạy từ gốc checkout, dùng Python 3.12 và Azure CLI đã đăng nhập cho thao tác local. Lệnh kiểm tra snapshot đọc 23.996 byte manifest v3, xác minh SHA-256 và kiểm properties của hai object CSV. Bản restore trước đó có 117 object đã kiểm chứng, 106 object tái sử dụng và 11 tải mới. [Biên nhận restore](../data/metadata/azure_publication.json)

```powershell
python -m pip install -r requirements-platform.txt -r requirements-azure.txt
python scripts/cloud_status.py
python scripts/cloud_workflow.py status
python -m src.pipeline cloud-check
python -m src.pipeline cloud-fx --request-budget 1 --max-bytes 135168
python scripts/cloud_postgres.py
```

Trên nhánh mặc định, `python scripts/cloud_workflow.py trigger` gọi manual run. Dùng `python scripts/cloud_status.py --include-cost` khi cần một truy vấn billing có thể bị throttling. Provisioner có thể đối chiếu hoặc tiếp tục deployment đã duyệt với `python scripts/cloud_postgres.py --apply --cost-reviewed`; kiểm tra monthly envelope và đúng IP trước khi gọi từ máy vận hành. Các credential nằm ngoài Git và Docker build context.

Image dùng entrypoint `python -m src.pipeline`, chạy bằng UID 65532 và chứa bốn tệp metadata công khai. GitHub Actions đã build image trên Linux và chạy trong filesystem chỉ đọc, tắt mạng, bỏ Linux capabilities, giới hạn 0,25 CPU và 512 MiB. Job kiểm trực tiếp mọi tệp trong /app theo allowlist. [Kết quả build và kiểm tra image](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/actions/runs/47130734418)

```shell
docker build -t bizmath-job:local .
docker run --rm --read-only --network none --cap-drop ALL --cpus 0.25 --memory 512m bizmath-job:local --help
```

Để chuyển lịch chính, kiểm chứng một manual run từ identity thực, một lượt đúng cron với máy local tắt, lỗi giữa upload original và checkpoint, chạy lại không trùng, chi phí và so khớp release giữa API, PostgreSQL và manifest. Khi đạt, giao quyền ghi cho một scheduler và tạm dừng tác vụ Windows theo kế hoạch. Khi rollback, giữ nguyên release hợp lệ, thu hồi quyền ghi của scheduler lỗi, cho phép đọc snapshot có nhãn thời gian, rồi phục hồi riêng và đối chiếu hash trước khi chuyển lại. [Vận hành DB](DATABASE_HANDOVER.md)
