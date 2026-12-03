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
- Hạn mức theo tài khoản và số giờ miễn phí đã tiêu thụ cần kiểm tra ở **Subscriptions → Azure for Students → Free services**. Số dư tín dụng do chủ tài khoản đối chiếu riêng. Quyền đọc resource group và truy vấn hóa đơn hiện tại chưa cho biết hạn dùng credit hoặc số giờ PostgreSQL miễn phí còn lại.
- GitHub trả HTTP 404 cho truy vấn billing usage summary của chủ repo với credential vận hành. Số phút còn lại và giá thực trả cần xem ở **Settings → Billing and licensing → Usage** của chủ repo. [GitHub billing API](https://docs.github.com/en/rest/billing/usage)

## Chạy lại khi workload hoặc release thay đổi

Dùng Python với `requirements-postgres.txt`, `requirements-azure.txt` và Azure CLI được phép đọc Azure Monitor. Role đọc PostgreSQL của máy vận hành dùng TLS verify-full. Lệnh lấy metric, đọc catalog và thực hiện hai lượt đọc đồng thời có giới hạn. Kết quả JSON chứa số đếm tổng hợp và metadata bảng.

```powershell
. ./scripts/db_session.ps1 -Roles reader
python scripts/db_health.py --output "$env:TEMP/bizmath-health.json"
```
