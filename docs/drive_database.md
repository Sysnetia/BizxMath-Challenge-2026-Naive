# Database BIZMATH từ Google Drive

Bản nhập tạo schema `bizmath_drive` trên PostgreSQL. SQLite dùng cùng dữ liệu và khóa để xem thử cục bộ. Mỗi lần nhập thay snapshot hiện tại trong một giao dịch. Nếu có tệp lỗi, dữ liệu đang có được giữ nguyên. Bảng `source_manifest` lưu ID Drive, tên tệp, thành viên ZIP, SHA-256, số dòng và mã băm CSV thị trường ghi trong gói định giá.

## Dữ liệu

| Bảng | Khóa | Dòng trong bản bàn giao |
| --- | --- | ---: |
| `market_daily` | `symbol, date` | 59.924 |
| `financials_annual` | `symbol, fiscal_year` | 297 |
| `bank_ratios_annual` | `symbol, fiscal_year` | 297 |
| `valuation_daily` | `cutoff_date, symbol, price_date` | 59.924 |
| `valuation_windows` | `cutoff_date, symbol, metric, window_years` | 216 |
| `valuation_screener` | `cutoff_date, symbol` | 27 |

Năm bảng định giá bổ sung lưu trung vị nhóm, thành viên nhóm, độ phủ theo mã và theo trường, cùng kiểm tra ngày công bố. PDF, OCR, notebook và workbook gốc nằm ngoài bản nhập bảng phân tích. Các benchmark ngành tiếp tục dùng hợp đồng riêng về định nghĩa, phạm vi BCTC và bằng chứng đầu vào. [Hợp đồng dữ liệu benchmark](bank_benchmarks.md)

Hai bảng ngày trùng 59.924 khóa mã/phiên, nhưng khác giá đóng cửa nguồn ở 1.478 phiên. `market_daily.close` giữ nguyên giá công bố trong CSV Drive. `valuation_daily.close_input` giữ nguyên giá đầu vào trong gói định giá, còn `close_vnd` là giá dùng cho hệ số tại các dòng có căn cứ. Giữ cờ `ohlc_valid`, cách tính vốn hóa và lý do thiếu hệ số để ứng dụng lọc theo mục đích. Ô trống vào SQL dưới dạng `NULL`. Giá trị tài chính trong PostgreSQL dùng `NUMERIC` hoặc `BIGINT`. SQLite dùng kiểu số của SQLite cho bản xem thử.

## Xem thử cục bộ

Chạy trong PowerShell từ gốc repository. Giữ tệp tải về trong thư mục raw đã được loại khỏi Git.

```powershell
$driveStage = 'data/raw/bizmath-drive'
New-Item -ItemType Directory -Force -Path $driveStage | Out-Null
$driveFiles = [ordered]@{
    'market.csv' = '1ACMIouMSN5Uvus14W43PbpNdb9byIBOv'
    'financials.zip' = '12Zv3THLpGTSZMKwd11pI2y-GC816lIV_'
    'valuations.zip' = '1qelsS1hdyzFBfu-0Ykm83Pjdx77f7MKy'
}
foreach ($entry in $driveFiles.GetEnumerator()) {
    $url = "https://drive.usercontent.google.com/download?id=$($entry.Value)&export=download"
    Invoke-WebRequest -Uri $url -OutFile (Join-Path $driveStage $entry.Key) -ErrorAction Stop
}
python -m src.ingestion.drive_database --input-dir $driveStage --sqlite "$driveStage/bizmath.sqlite"
```

## Triển khai với Azure CLI

Dùng resource group được cấp quyền tạo PostgreSQL và xác nhận vùng, SKU, chi phí trước khi tạo server. Subscription cần đăng ký provider `Microsoft.DBforPostgreSQL`. Với gói giá thấp cho MVP, kiểm tra Burstable `Standard_B1ms` ở vùng đã chọn và hạn mức thực tế của subscription. Chỉ đưa lên Azure các tệp đã xác minh quyền lưu trữ cloud. [Azure CLI cho PostgreSQL Flexible Server](https://learn.microsoft.com/cli/azure/postgres/flexible-server)

Điền tên server duy nhất, IP công cộng của máy chạy import và thông tin quản trị viên Entra của tenant Azure. Ví dụ mở firewall cho đúng IP đó và dùng xác thực Entra.

```powershell
$group = '<resource-group>'
$region = '<azure-region>'
$server = '<globally-unique-server-name>'
$importIp = '<public-ip-of-import-machine>'
$adminObjectId = '<entra-object-id>'
$adminDisplay = '<entra-admin-display-name>'
$database = 'bizmath'

az postgres flexible-server create --resource-group $group --location $region --name $server `
    --tier Burstable --sku-name Standard_B1ms --storage-size 32 --version 16 `
    --public-access $importIp --microsoft-entra-auth Enabled --password-auth Disabled `
    --admin-object-id $adminObjectId --admin-display-name $adminDisplay --admin-type User --output none
if ($LASTEXITCODE -ne 0) { throw 'Azure PostgreSQL server creation failed.' }

az postgres flexible-server db create --resource-group $group --server-name $server --name $database --output none
if ($LASTEXITCODE -ne 0) { throw 'Azure PostgreSQL database creation failed.' }
```

Với server đã có, chạy bước nhập dưới đây bằng một PostgreSQL role có quyền tạo schema hoặc sở hữu schema từ lần nhập trước. Đặt `$pgRole` bằng tên role PostgreSQL tương ứng với danh tính Entra. Dùng CA hệ thống để xác thực TLS. [Đăng nhập PostgreSQL bằng Microsoft Entra và Azure CLI](https://learn.microsoft.com/azure/postgresql/security/security-entra-configure)

```powershell
python -m pip install 'psycopg[binary]>=3.3'
if ($LASTEXITCODE -ne 0) { throw 'Installing the PostgreSQL driver failed.' }

$pgRole = '<postgresql-role-for-your-entra-identity>'
$fqdn = az postgres flexible-server show --resource-group $group --name $server --query fullyQualifiedDomainName -o tsv
if ($LASTEXITCODE -ne 0) { throw 'Could not look up the Azure PostgreSQL hostname.' }

$token = az account get-access-token --resource-type oss-rdbms --query accessToken -o tsv
if ($LASTEXITCODE -ne 0 -or -not $token) { throw 'Could not acquire an Entra token.' }
try {
    $env:PGUSER = $pgRole
    $env:PGPASSWORD = $token
    $env:BIZMATH_DATABASE_URL = "host=$fqdn dbname=$database sslmode=verify-full sslrootcert=system connect_timeout=15"
    python -m src.ingestion.drive_database --input-dir $driveStage --postgres
    if ($LASTEXITCODE -ne 0) { throw 'The database import failed.' }
} finally {
    Remove-Item Env:PGUSER, Env:PGPASSWORD, Env:BIZMATH_DATABASE_URL -ErrorAction SilentlyContinue
    $token = $null
}
```

```sql
SELECT dataset, row_count FROM bizmath_drive.source_manifest ORDER BY dataset;

SELECT price_date, close_vnd, pb, pe, pb_missing_reason, pe_missing_reason
FROM bizmath_drive.valuation_daily
WHERE symbol = 'TCB' AND cutoff_date = DATE '2026-12-01'
ORDER BY price_date DESC
LIMIT 10;
```

