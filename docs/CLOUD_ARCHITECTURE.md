# Azure, lịch chạy và bàn giao vận hành

PostgreSQL 16.15 tại Malaysia West phục vụ bản public qua TLS xác minh CA và hostname. GitHub-hosted Linux đã đọc snapshot và ghi staging Norges Bank qua hai danh tính riêng. Windows vẫn chạy pipeline phát hành local. [Tài nguyên](cloud_status.json) · [Sức khỏe và chi phí](COST_PERFORMANCE.md) · [Sổ nghiệm thu](COMPLETION_LEDGER.json)

```mermaid
flowchart TD
    Source["API và báo cáo được duyệt"] --> Ingest["Python ETL, kiểm định và quyền từng nguồn"]
    Ingest --> Lake["4 container Blob private, object SHA-256"]
    Ingest --> SQL["PostgreSQL bizmath, transaction và release ID"]
    SQL --> API["FastAPI, role chỉ đọc"] --> UI["5 trang, SSE"]
    Local["Drive và tài chính nghiên cứu local"] --> Research["Kho nghiên cứu, phiên thành viên"]
    GitHub["GitHub runner, kiểm checksum trong PR"] --> Receipt["CSV và biên nhận phát hành"]
    GitHub -->|OIDC đọc snapshot hoặc tạo staging FX| Lake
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

Education Hub của chủ tài khoản ngày 04/12/2026 xác nhận tín dụng còn 100/100 USD, hạn 26/11/2027 và ưu đãi PostgreSQL gồm 750 giờ B1ms, 32 GB storage và 32 GB backup mỗi tháng. Spending limit đang bật. Cần có meter của chính tài nguyên để xác định phần miễn phí đã áp dụng. [Azure for Students](https://azure.microsoft.com/en-us/free/students/) · [Bằng chứng chi phí](COST_PERFORMANCE.md)

## Scheduler và ngân sách từng lần chạy

Tại 01:26 ICT ngày 04/12/2026, GitHub REST trả 0 lượt `event=schedule` trên main. Hai workflow kiểm snapshot và staging FX đang active, hai biến bật tương ứng bằng `true`. Workflow runner tự quản lúc 22:25 ICT chưa được bật. Hai biểu thức sử dụng UTC, `15 15 * * 1-5` cho staging ngày làm việc và `53 15 * * *` cho snapshot hằng ngày. Mốc kế tiếp lần lượt là 22:15 và 22:53 ICT ngày 04/12. Điều kiện lịch có thể đối chiếu bằng `GET /repos/Sysnetia/BizxMath-Challenge-2026-Naive/actions/runs?branch=main&event=schedule` rồi kiểm tra job Azure có thực thi thành công. Tại thời điểm đọc, checkpoint Blob 03/12 tồn tại, 04/12 chưa có và hàm kiểm lịch trả chưa đến hạn. PostgreSQL công khai còn ở `a3e765a3`, với 1.493 kỳ tỷ giá Norges đến 03/12. [Lịch staging](../.github/workflows/cloud-fx.yml) · [Lịch snapshot](../.github/workflows/cloud-check.yml)

Writer Windows tiếp tục phụ trách production. Một kỳ mới đã được duyệt giới hạn theo manifest và thời hạn. Sau khi có bằng chứng giao dịch, API/SSE và thu hồi quyền, đánh giá lịch dài hạn chỉ kích hoạt khi có candidate đủ điều kiện. Managed identity đọc đúng object, role cron chỉ gọi hàm, khóa chặn ghi đồng thời, giữ writer dự phòng. Quyền định kỳ và chi phí theo số gói thực tế cần quyết định sau nghiệm thu một kỳ. [Quy trình một kỳ](DATABASE_HANDOVER.md#gói-phát-hành-tỷ-giá-cho-postgresql)

| Workload | Bộ thực thi và bằng chứng |
| --- | --- |
| Kiểm tra phát hành | Workflow trên main đọc số hàng MVP và supporting từ biên nhận của từng release, rồi đối chiếu với CSV. Azure reader đã kiểm 23.996 byte manifest và properties của hai object. Lịch 15:53 UTC (22:53 ICT) mỗi ngày, sau các khung thu thập 15:15 và phát hành 15:25 UTC. [Lượt chạy cloud](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/actions/runs/47136461452) |
| Macro/industry | Norges Bank công bố khoảng 16:00 giờ Trung Âu trong ngày làm việc. Cloud staging kiểm lúc 15:15 UTC các ngày thứ hai đến thứ sáu. Mỗi ngày tối đa một request, cửa sổ chồng lấn 14 ngày, tối đa 132 KiB cho original và metadata. Registry điều phối các nguồn còn lại trên máy vận hành. |
| Checkpoint FX | Trước khi gọi nguồn, job tạo marker theo ngày. Đã kiểm trên Azure ba object gồm marker 10 byte, original 2.681 byte và receipt 691 byte. Receipt có 10 kỳ hợp lệ đến 03/12/2026. Lần chạy lại đọc receipt và kết thúc ALREADY_STAGED. [Ghi staging](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/actions/runs/47137952780) · [Chạy lại](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/actions/runs/47138163684) |
| Market, Drive, báo cáo, OCR, ratios, valuation, benchmark | Registry nguồn và quyền cloud của từng bản quyết định workload. Hồ sơ Drive mới/đã sửa kích hoạt catalog, extraction, financial rồi tính lại các đầu ra bị ảnh hưởng. Lịch thị trường phụ thuộc ngày giao dịch và feed được cấp quyền. Kho nội bộ cùng số liệu dẫn xuất tiếp tục trên máy vận hành trong lúc chờ quyền. |
| Chất lượng, phát hành PostgreSQL và backup | So sánh với release trước, hoàn thành workflow tài chính thuộc release, kiểm quyền, transaction có advisory lock, kiểm release ID rồi mới phát SSE. Với snapshot được dựng lại, truyền `--expected-release` lấy từ checkpoint đã chốt. Backup sau release có manifest/checksum, thử phục hồi vào database trống. Không dùng trạng thái tạm của runner làm mốc phát hành. |

GitHub Actions phù hợp cho kiểm chứng nhẹ trên repo private. Mức miễn phí còn lại phụ thuộc gói chủ repo; 31 lượt ở giới hạn 5 phút là tối đa 155 phút cho riêng job Azure-read. Tất cả job dừng sau khi hoàn thành. ACA Consumption có grant chung theo subscription 180.000 vCPU-giây và 360.000 GiB-giây/tháng. Ví dụ 0,25 vCPU/0,5 GiB, 300 giây × 31 lượt dùng 2.325 vCPU-giây và 4.650 GiB-giây, khoảng 0,084 USD phần compute theo retail trước grant. Khi cần private network cho DB, đánh giá ACA và IP egress thực tế sau khi có quota. Azure Functions timer phù hợp workload ngắn, nhưng thêm Function App, storage state và cấu hình runtime. Windows Task Scheduler vẫn chạy trong quá trình nghiệm thu. [Billing Container Apps](https://learn.microsoft.com/en-us/azure/container-apps/billing) · [Container Apps Jobs](https://learn.microsoft.com/en-us/azure/container-apps/jobs) · [GitHub billing](https://docs.github.com/en/actions/concepts/billing-and-usage) · [Schedule trên default branch](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)

## Identity và quyền truy cập

- PostgreSQL public endpoint chỉ nhận một IPv4 của máy vận hành. Kết nối yêu cầu `sslmode=verify-full`. Admin, ETL writer và API reader có thông tin đăng nhập riêng. Windows bảo vệ credential bằng DPAPI theo user; script nạp DSN vào process. Khi đổi IP, kiểm tra egress mới và thay chính xác một rule, giữ quyền cấp firewall ở vai trò vận hành. Sử dụng kênh mạng riêng hoặc egress cố định cho tác vụ cloud ghi DB. [Mạng của GitHub-hosted runners](https://docs.github.com/en/actions/concepts/runners/private-networking)
- Azure chấp nhận OIDC theo định danh bất biến của repo, nhánh main và đường dẫn workflow tái sử dụng. Job đọc có quyền trên hai prefix macro-industry/snapshots/ (metadata) và macro-industry/objects/ (processed). Điều kiện ABAC loại quyền liệt kê. Repo variables BIZMATH_READ_AZURE_* định danh subscription, tenant và client. [Workflow kiểm snapshot](../.github/workflows/verify-azure-read.yml)
- Danh tính thứ hai dùng BIZMATH_FX_AZURE_* và role giới hạn quyền đọc và tạo mới trong raw-data/macro-industry/fx-staging/objects/ và metadata/pipeline-state/norges-fx/. Role còn đọc properties của hai container để kiểm tra quyền riêng tư. Các object được tạo có điều kiện và được kiểm checksum. [Workflow ghi staging](../.github/workflows/stage-azure-fx.yml)
- Chủ dự án xác nhận Google Cloud chưa cấu hình danh tính cho scheduler. Để đưa Drive lên cloud, cần Service Account Viewer trên hai thư mục đã duyệt, Workload Identity Federation giới hạn repo/workflow và biên nhận cloud theo phiên bản. Cấu hình hiện tại dùng OAuth Desktop chỉ đọc trên máy vận hành. [Vận hành Drive](drive_scheduler.md)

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

Writer PostgreSQL đang chạy trên Windows. Job promote dành cho runner có mạng đã duyệt hiện tắt. Canary pg_cron đã tự đọc được gói kinh tế qua managed identity và xác minh SHA-256. Để phát hành phiên bản mới từ cloud cần đối chiếu đủ tám đầu vào và thử promote với predecessor cụ thể. [Dự toán và điều kiện thử](COST_PERFORMANCE.md) Các run ghi staging và kiểm snapshot có log riêng theo event. [Vận hành DB](DATABASE_HANDOVER.md)
