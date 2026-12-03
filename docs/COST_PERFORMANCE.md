# Chi phí và sức khỏe database V7

Ngày 03/12/2026, Azure Monitor trả số liệu từ 13:47 đến 15:06 UTC cho PostgreSQL mới cấp. Cửa sổ truy vấn là 24 giờ, mỗi điểm một phút. Mỗi metric có kỳ đầu, kỳ cuối và số điểm riêng trong [kết quả đo](database_health.json). Các bảng dài hạn và các bài test đã nghiệm thu được ghi ở [báo cáo V7](FINAL_ACCEPTANCE_REPORT.md).

| Hạng mục | Kết quả thực đo |
|---|---|
| Compute | CPU trung bình 8,51%, đỉnh 46,98% trên 80 điểm. Bộ nhớ đỉnh 57,70%. CPU credits còn 37 tại điểm cuối, thấp nhất 29. |
| Storage | Điểm cuối báo 4.257.562.624 byte đã dùng, 29.244.194.816 byte trống. Backup dịch vụ báo 7.131.825 byte. Logical database `bizmath` chiếm 12.196.887 byte. |
| I/O | Đỉnh 55 IOPS, đỉnh tỷ lệ IOPS đã dùng 25%. Thông lượng đọc và ghi cực đại tương ứng 73.312 và 7.556.014 byte/giây. |
| Kết nối | Azure ghi nhận đỉnh 14, tổng 345 kết nối thành công và 0 kết nối lỗi trong cửa sổ. PostgreSQL đặt `max_connections=50`. API giới hạn pool 4 kết nối mỗi process. |
| Truy vấn | Hai worker chỉ đọc lấy 25 dòng mỗi worker, mất 69,74 và 70,08 ms từ client sau kết nối. Plan cho trang này dùng index-only scan, trúng 3 block cache, thực thi 0,042 ms trên server. |
| Bảng và bảo trì | Bảng observations gồm index chiếm 3.571.712 byte. Mười hai bảng có 0 dead tuple ước tính. Autovacuum đang bật. Database ghi 0 deadlock, 5 giao dịch rollback và 0 temp file theo counter hiện tại. |
| Truy vấn chậm | `pg_stat_statements` chưa bật và metric longest query chưa có điểm. Phân vị độ trễ toàn workload vẫn chưa xác định. |
| Storage account, 24 giờ | 506 giao dịch, 6.796.261 byte ingress và 8.093.632 byte egress theo Azure Monitor. Đây là tổng metric của account. Hóa đơn và lưu lượng Internet tính phí có cách phân loại riêng. |

Các định nghĩa thông lượng do nhà cung cấp công bố. [PostgreSQL metrics](https://learn.microsoft.com/en-us/azure/azure-monitor/reference/supported-metrics/microsoft-dbforpostgresql-flexibleservers-metrics)

Mức sử dụng hiện tại phù hợp để giữ B1ms cho workload public đã đo. Hai lượt đọc nhỏ chưa xác lập p95 khi cả nhóm truy cập hoặc khi ETL và giao diện tranh tài nguyên. Dữ liệu tài chính nội bộ của 27 mã chưa được cấp quyền chuyển lên server. Khi được phép, đo kích thước bảng/index sau import, CPU credits, độ trễ và chờ pool của workload thực trước khi xét đổi SKU. Số liệu hiện tại chưa chỉ ra truy vấn cần thêm index hay cấu hình phải thay.

## Chi phí và hạn mức

- Cost Management cho `rg-bizmath`, kỳ December MonthToDate tại 15:07 UTC ngày 03/12/2026, trả 0,00005496 USD Storage và 0 USD Bandwidth trước thuế. Kết quả chưa có dòng PostgreSQL. Khi hóa đơn cập nhật, đối chiếu các meter compute, storage, backup ở **Cost Management → Cost analysis**.
- Dự toán B1ms và 32 GiB cho 730 giờ là 21,0564 USD trước ưu đãi theo bảng giá đã lưu. Regional quota đã đối chiếu là 1/8 vCPU burstable và 1/24 vCPU PostgreSQL. Spending limit đang bật. [Biên nhận cấu hình và giá](cloud_status.json)
- Hạn mức theo tài khoản và số giờ miễn phí đã tiêu thụ cần kiểm tra ở **Subscriptions → Azure for Students → Free services**. Số dư tín dụng do chủ tài khoản đối chiếu riêng. Education Hub của chủ tài khoản xác nhận hạn tín dụng 26/11/2027. Số giờ miễn phí đã khấu trừ vẫn cần meter thực tế.
- GitHub trả HTTP 404 cho truy vấn billing usage summary của chủ repo với credential vận hành. Số phút còn lại và giá thực trả cần xem ở **Settings → Billing and licensing → Usage** của chủ repo. [GitHub billing API](https://docs.github.com/en/rest/billing/usage)

### Hạn mức do chủ tài khoản đối chiếu ngày 04/12/2026

Ưu đãi đến ngày 26/11/2027. Portal ghi nhận 0/750 giờ B1ms, 0/32 GB-tháng lưu trữ PostgreSQL và 0/32 GB-tháng backup. Hot LRS đã dùng 0,01/5 GB-tháng, dữ liệu truyền ra đã dùng 0,01/15 GB. Số dư tín dụng 100 USD. Trạng thái đối soát chi phí thực thu là `BILLING_USAGE_PENDING`. Mốc đối chiếu tiếp theo là 06/12/2026. Các giá trị dưới đây lưu bằng chứng tại thời điểm đo.

### Đối chiếu lúc 01:26 ICT ngày 04/12/2026

| Bằng chứng | Kết quả |
|---|---|
| Education Hub và ARM | Chủ tài khoản thấy 100/100 USD, chi phí tháng hiển thị 0 USD và ưu đãi 750 giờ B1ms, 32 GB storage, 32 GB backup. Máy chủ ARM ở trạng thái Ready, SKU Standard_B1ms, 32 GiB, PITR 7 ngày. Subscription Enabled, spending limit On. |
| Billing meter | Một truy vấn ActualCost MonthToDate tại resource group, nhóm theo MeterCategory và Meter, trả HTTP 429. Đã dừng truy vấn billing trong lượt này. Khoản PostgreSQL thực thu, số giờ đã khấu trừ và mức miễn phí còn lại đều chưa xác định. So sánh meter B1ms/Storage/Backup sau khi dữ liệu billing được cập nhật. [Độ trễ Free services](https://learn.microsoft.com/en-us/azure/cost-management-billing/manage/check-free-service-usage) |
| PostgreSQL Monitor | Từ 13:47 đến 18:25 UTC ngày 03/12 có 279 mẫu CPU, trung bình 8,21%, đỉnh 46,98%. RAM gần nhất 56,96%, đỉnh 60,95%. Credits còn 58 lúc 18:20 UTC. Đỉnh 55 IOPS, 14 kết nối. Storage dùng 4.425.797.632 byte, backup 8.315.493 byte. |
| SQL reader | Dung lượng logical 12.598.295 byte. Hai truy vấn đồng thời trả 25 hàng sau 58,55 và 58,74 ms phía client. EXPLAIN ghi index-only scan, 1,112 ms ở server. |
| Blob | Metric công bố 110.921.285 byte, 170 object lúc 17:26 UTC ngày 03/12. Trong 24 giờ đến 18:26 UTC, toàn storage account ghi 917 giao dịch, 13.311.324 byte ingress và 19.994.275 byte egress. Egress gồm cả lưu lượng nội bộ Azure. [Định nghĩa metric](https://learn.microsoft.com/en-us/azure/storage/blobs/monitor-blob-storage-reference) |

Khi mở trial, chạy lại `scripts/db_health.py` ngay trước giờ dự kiến và truyền JSON qua `--metrics`. Mỗi số đo dùng timestamp của mẫu Average, kể cả khi bucket kế tiếp chỉ có Maximum. Lượt đối chiếu định dạng bằng Azure Monitor thật đọc CPU 7,09%, RAM 57,12% và 58 credits. Biên nhận đầy đủ nằm trong kho vận hành riêng. Chi phí giao dịch được duyệt cho đúng một kỳ giới hạn ở 0,10 USD. Không có trial hay chuyển lịch trong lượt đối chiếu này.

### Writer PostgreSQL khi máy Windows tắt

Ngày 03/12/2026, writer Windows là đường ghi đang vận hành. Chi phí hạ tầng cloud tăng thêm của đường này là 0 USD. Chủ dự án chưa duyệt mua VM. Bảng dưới ước tính **chi phí tăng thêm mỗi tháng** cho 30 lần phát hành. Giá tính bằng USD trước thuế. Chi phí PostgreSQL hiện có tính riêng. Chưa có hóa đơn tách riêng hay lượt promote một release mới từ cloud.

| Phương án | Ước tính theo mức dùng | Lợi ích và điều kiện triển khai |
|---|---:|---|
| GitHub-hosted Linux, rule IPv4 tạm thời và dịch vụ quản lý thời hạn rule | **2,01 USD** nếu job chạy 10 phút/ngày, hoặc **2,91 USD** ở 15 phút/ngày theo giả định bên dưới, trước ưu đãi | Dùng lại trình phát hành Python. Cần quyền quản lý firewall tách khỏi runner, guard Azure Policy, bộ thu hồi độc lập và phép thử hủy job. |
| PostgreSQL hiện có đọc gói đã duyệt từ Blob qua `pg_cron` và `azure_storage` | **0 USD phí cố định tăng thêm** nếu đủ compute và storage hiện có. Ví dụ 120 lượt đọc Hot LRS tốn khoảng **0,000043 USD**. | Không cần mở đường vào DB cho runner. Canary trên B1ms đã kiểm checksum qua managed identity. Bước promote release mới chờ gói đầy đủ và quyền tương ứng. Chi phí và tải xử lý thực tế phụ thuộc gói phát hành. |
| Azure Functions Flex ghi DB qua Private Endpoint | **8,10 USD** ở 512 MiB hoặc **8,82 USD** ở 2 GiB. Với đủ ưu đãi compute, khoảng **7,87 USD** theo cùng giả định. | Tái sử dụng Python và kết nối private. Chi phí endpoint và DNS riêng đã vượt mục tiêu 6,37 USD/tháng. |

**Đường ghi GitHub.** Giả sử 30 job × 10 phút × 0,006 USD/phút = 1,80 USD. Dịch vụ kiểm soát firewall chỉ gọi Azure Resource Manager, nên không cần private endpoint tới DB. Ví dụ một Function Flex 512 MiB kiểm tra lease mỗi 5 phút, thêm 60 lượt mở/đóng, tổng 8.700 lần/tháng, trung bình một giây tính phí/lần, khoảng 0,147 USD. Ví dụ chi phí host/lease storage là 0,0666 USD cho 1 GB-tháng Hot LRS, 10.000 lượt ghi, 10.000 lượt đọc. Số lần host thao tác storage, thời gian cold start, độ trễ firewall, traffic và log có thể làm thay đổi tổng. Chưa xác minh số dư ưu đãi GitHub Actions và Flex của tài khoản. [Giá runner](https://docs.github.com/en/billing/reference/actions-runner-pricing) · [Hạn mức GitHub](https://docs.github.com/en/billing/reference/product-usage-included) · [Giá Functions](https://azure.microsoft.com/en-us/pricing/details/functions/) · [Giá Azure Storage](https://azure.microsoft.com/en-us/pricing/details/storage/blobs/)

- Runner dùng OIDC chỉ từ repo, workflow, môi trường và nhánh `main` đã duyệt. Dịch vụ nhận yêu cầu phải xác thực token và xác định IPv4 từ đường kết nối tin cậy. Bỏ qua IP hoặc forwarded header do client tự khai. Chỉ danh tính của dịch vụ quản lý rule mới cần các thao tác `firewallRules/read,write,delete`. Trước khi bật, thử quyền trên đúng rule dành riêng, gồm tạo lại sau khi xóa và xác nhận không thể sửa rule khác. Nếu quyền cấp ở child không tồn tại qua chu kỳ xóa, cần ràng buộc bổ sung đã kiểm chứng trước khi cấp quyền. [Phạm vi RBAC](https://learn.microsoft.com/en-us/azure/role-based-access-control/scope-overview)
- ARM đã trả hai alias `startIpAddress` và `endIpAddress`. Azure Policy độc lập phải chặn endpoint thiếu, hai địa chỉ khác nhau và `0.0.0.0` trên rule của writer. Dịch vụ chỉ nhận IPv4 public unicast. Chính sách chỉ kiểm được dải IP, còn danh tính của runner phải do OIDC và đường kết nối xác nhận. Một IPv4 có thể dùng chung. Rule áp dụng cho cả server. Truy vấn catalog xác nhận role Windows hiện tại không có superuser, quyền tạo role/database, replication, bypass RLS hoặc membership azure_pg_admin. Kết nối kiểm tra qua TLS 1.3. Cần cấp riêng danh tính cloud với quyền SQL tối thiểu, TLS `verify-full`, CA tin cậy, hostname chính thức và kiểm release tiền nhiệm trước khi ghi. [Firewall PostgreSQL](https://learn.microsoft.com/en-us/azure/postgresql/security/security-firewall-rules) · [Azure Policy](https://learn.microsoft.com/en-us/azure/governance/policy/concepts/effect-deny) · [TLS PostgreSQL](https://learn.microsoft.com/en-us/azure/postgresql/security/security-tls-how-to-connect)
- Ghi lease bền vững gồm run, attempt, generation và hạn UTC **trước** khi mở rule. Tuần tự hóa mở/đóng. Xóa sau job và kiểm lại qua ARM. Timer riêng thu hồi đúng generation nếu runner bị hủy hoặc mất kết nối, thử lại có giới hạn và cảnh báo nếu ARM chưa xác nhận xóa. Từ chối mở lease mới khi còn rule quá hạn. Thử hủy ngay sau thao tác mở và giữa giao dịch, kiểm rollback, rule trả 404 và kết nối TCP mới bị từ chối sau khi firewall cập nhật. Rule không có TTL gốc, mỗi lần thay đổi có thể mất 5 phút để có hiệu lực. Độ trễ của timer hoặc sự cố ARM có thể kéo dài thời gian mở. Kiểm tra session DB đang mở riêng khi nghiệm thu. [Schema rule](https://learn.microsoft.com/en-us/rest/api/postgresql/firewall-rules/create-or-update?view=rest-postgresql-2025-08-01) · [Hủy job GitHub](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-cancellation) · [Timer Functions](https://learn.microsoft.com/en-us/azure/azure-functions/functions-bindings-timer)

**Đường đọc Blob từ DB.** Canary ngày 03/12 đã xác minh trực tiếp cả ba object với hai lần đọc gói, tổng 4.897.814 byte payload. Đã cài pg_cron 1.6 và azure_storage 1.10 trên B1ms hiện có. Chi phí giao dịch dự toán dưới 0,01 USD trong trần thử 0,10 USD. Hóa đơn chưa tách chi phí của job. Phát hành phiên bản mới cần một gói đầu vào đầy đủ. [Nghiệm thu và điều kiện vận hành](DATABASE_HANDOVER.md#canary-postgresql-đọc-trực-tiếp-azure-blob)

**Chi phí mạng của Flex và quota Container Apps.** Flex hỗ trợ Python 3.12 tại Malaysia West. Với 30 lượt × 8 phút, compute theo giá vùng là 0,238/0,950 USD ở 512 MiB/2 GiB trước ưu đãi. Server hiện dùng public access với hai firewall rule, chưa có private endpoint hoặc delegated subnet. Phương án private cần endpoint 7,30 USD cho 730 giờ, DNS zone 0,50 USD và storage ví dụ 0,0666 USD. Còn phát sinh 0,01 USD/GB qua endpoint, DNS queries và monitoring theo mức dùng. IP ra mặc định của Flex không bảo đảm cố định. [Mạng Functions](https://learn.microsoft.com/en-us/azure/azure-functions/functions-networking-options) · [Azure Private Link](https://azure.microsoft.com/en-us/pricing/details/private-link/) · [Private DNS](https://azure.microsoft.com/en-us/pricing/details/dns/)

Container Apps Jobs ở Malaysia West có quota thực tế **0/0 managed environments**. East Asia, Japan East và Korea Central cũng trả giới hạn 0. India South Central trả HTTP 400 nên chưa thể kết luận quota ở vùng đó. Provider `Microsoft.App` chưa đăng ký. Compute 30 lượt × 8 phút × 0,25 vCPU/0,5 GiB là 0,1296 USD trước ưu đãi, có thể bằng 0 trong grant còn lại. Ngay cả khi được tăng quota miễn phí, chi phí mạng private vẫn còn. Riêng endpoint và DNS khoảng 7,80 USD/tháng, chưa tính tài nguyên mạng của environment. Hai phương án Functions và Container Apps còn ở bước dự toán. Lịch Windows 22:15 ICT tiếp tục đảm nhiệm phát hành. [API quota](https://learn.microsoft.com/en-us/rest/api/resource-manager/containerapps/usages/list?view=rest-resource-manager-containerapps-2026-01-01) · [Tính phí Container Apps](https://learn.microsoft.com/en-us/azure/container-apps/billing) · [Tài nguyên mạng của environment](https://learn.microsoft.com/en-us/azure/container-apps/custom-virtual-networks#managed-resources)

## Chạy lại khi workload hoặc release thay đổi

Dùng Python với `requirements-postgres.txt`, `requirements-azure.txt` và Azure CLI được phép đọc Azure Monitor. Role đọc PostgreSQL của máy vận hành dùng TLS verify-full. Lệnh lấy metric, đọc catalog và thực hiện hai lượt đọc đồng thời có giới hạn. Kết quả JSON chứa số đếm tổng hợp và metadata bảng.

```powershell
. ./scripts/db_session.ps1 -Roles reader
python scripts/db_health.py --output "$env:TEMP/bizmath-health.json"
```
