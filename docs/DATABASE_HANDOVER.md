# Bàn giao database và API

## Database trung tâm V7

PostgreSQL Flexible Server 16 tại Malaysia West giữ bản phát hành công khai. FastAPI dùng login chỉ đọc qua TLS `verify-full`. Writer đối chiếu staging và nguồn, giữ khóa giao dịch rồi áp dụng số dòng thay đổi. Nếu transaction thất bại, API tiếp tục đọc bản đã commit trước đó. Các kiểu dữ liệu và khóa được trích từ server đã triển khai. [ERD](DATABASE_ERD.md) · [Schema SQL](DATABASE_SCHEMA.sql) · [Từ điển](DATA_DICTIONARY.md) · [Lineage](database/lineage.json)

`python -m src.platform_data.postgres_sync migrate` dùng role migration. `python -m src.pipeline cloud-release` kiểm tra bundle, bản gốc trong Blob và release tiền nhiệm trước khi dùng writer. Trên Windows, `. ./scripts/db_session.ps1 -Roles reader` nạp thông tin xác thực mã hóa riêng cho người dùng hiện tại. Database nghiên cứu local giữ dữ liệu tài chính của nhóm. [Ma trận độ phủ](DATA_INTEGRATION_MATRIX.md) · [Mở platform](HANDOVER.md) · [Phục hồi](RECOVERY_GUIDE.md)

## Backend SQLite offline


SQLite dùng giao dịch và WAL để một tiến trình cập nhật trong khi các trang tiếp tục đọc phiên bản đã phát hành. Mặc định tệp nằm ở `data/raw/platform/bizmath.sqlite3`. Có thể chỉ định `--db` hoặc đặt `BIZMATH_DATABASE_PATH`. Python hỗ trợ sẵn SQLite. Cơ sở dữ liệu local này dùng cho technical MVP.

## Khởi động từ checkout

Chạy các lệnh từ gốc repository bằng Python 3.12. Lệnh `sync` tự chạy các migration còn thiếu, đối chiếu dữ liệu phát hành và nạp vào database.

```powershell
python -m pip install -r requirements-platform.txt
python -m src.platform_data sync
python -m src.platform_data status
python -m src.platform_data serve --port 8765
```

Mở [giao diện](http://127.0.0.1:8765/), [tài liệu OpenAPI](http://127.0.0.1:8765/docs) hoặc [thông tin release](http://127.0.0.1:8765/api/v1/release). API và frontend cùng nguồn. Server mặc định chỉ lắng nghe trên loopback. Dùng `python -m src.platform_data init` nếu chỉ cần khởi tạo schema.

## Quan hệ và dữ liệu theo thời điểm

| Thành phần | Khóa và ý nghĩa |
|---|---|
| `banks` | Danh mục 27 mã do nhóm quản lý, với `bank_id` và nhóm ngành. Tên pháp lý, ISIN và sàn từ hồ sơ riêng chưa được phát hành. |
| `indicators`, `observations` | Định nghĩa, đơn vị và độ mới theo mã. Khóa quan sát gồm mã và kỳ gốc. Lọc `layer` bằng `mvp` hoặc `supporting`. |
| `industry` | View các quan sát có `scope=banking_system`. |
| `reports`, `report_library` | Migration 003 kết hợp catalog với nguồn BCTC đã đủ quyền hiển thị; bộ lọc mã áp dụng cho báo cáo ngân hàng. Bảng gốc giữ metadata thư mục tài liệu. Khóa gồm ID và phiên bản. Trang báo cáo dẫn về nhà xuất bản. |
| `financial_facts`, `financial_quality` | Giá trị có quyền phát hành và lý do thiếu. Khóa gồm loại tài nguyên, ngân hàng, mã chỉ tiêu, kỳ, phạm vi và phiên bản định nghĩa. |
| `benchmarks` | Chỉ tiêu của mẫu ngân hàng theo kỳ, phạm vi BCTC, phương pháp, cơ sở tính và định nghĩa. Mỗi dòng giữ thành viên hợp lệ và tham chiếu đầu vào. |
| `screener` | View lấy kỳ gần nhất theo ngân hàng, nhóm chỉ tiêu, mã, phạm vi và định nghĩa. |
| `source_health`, `releases`, `revisions` | Tình trạng nguồn, nhật ký công bố, checksum đầu vào, số hàng đổi và các giá trị trước khi cập nhật hoặc thu hồi. |

SQLite dùng khóa ngoại, khóa duy nhất và chỉ mục kỳ quan sát. Danh mục schema nằm trong [migrations](../src/platform_data/migrations/). ETL kiểm tra checksum của các bảng MVP và supporting bằng bản phát hành local hoặc biên nhận Azure trong checkout. Tài liệu RAW, nội dung OCR, trích đoạn nghiên cứu và token nằm ngoài API công khai. Dữ liệu metadata hiển thị theo các trường mà adapter cho phép. Đơn vị, tần suất, nhà cung cấp và các checksum nguồn nằm cùng quan sát. Số liệu dẫn xuất có thể tham chiếu nhiều đầu vào.

Một lần `sync` xử lý các bảng chịu tác động trong một giao dịch. Khi các đầu vào giữ nguyên, lệnh trả `NO_CHANGE`. Với bản sửa, ETL cập nhật đúng khóa và ghi giá trị trước đó vào `revisions`. Lỗi đọc hoặc kiểm định bản phát hành vĩ mô làm rollback. Khi quyền tài chính bị thu hồi, luồng tài chính chủ động rút những hàng đã công bố. Vì lịch sử sửa đổi vẫn nằm trong DB, chỉ chia sẻ qua API hoặc quy trình xuất đã duyệt. Giữ cả tệp DB và bản backup ở kho riêng.

## Đọc dữ liệu

```powershell
Invoke-RestMethod 'http://127.0.0.1:8765/api/v1/observations?code=cpi_index_nsa_m&frequency=M&start=2024-01&end=2024-12&limit=12'
Invoke-RestMethod 'http://127.0.0.1:8765/api/v1/industry?scope=banking_system&limit=20'
Invoke-RestMethod 'http://127.0.0.1:8765/api/v1/banks/ABB'
Invoke-RestMethod 'http://127.0.0.1:8765/api/v1/reports?limit=20&offset=0'
```

Mỗi trang danh sách trả `items`, `total`, `limit`, `offset`. Xem định nghĩa các tham số tại OpenAPI. SSE tại `/api/v1/events` phát sự kiện release sau khi commit giao dịch. Health tại `/api/v1/health`. Điểm vận hành `/api/v1/ops/status` yêu cầu bearer token trùng `BIZMATH_OPS_TOKEN` trong môi trường của server. Các bảng tài chính thiếu quyền trả danh sách trống.

## Hợp đồng phát hành tài chính

Người duyệt công bố phải kiểm tra quyền API, quyền hiển thị, nguồn gốc độc lập và quyền phát hành dẫn xuất trên từng bản tài liệu hoặc tập dữ liệu. Chỉ sau đó người vận hành đặt SHA-256 của manifest đã duyệt trong `BIZMATH_FINANCE_RELEASE_SHA256` cho **cả tiến trình ETL lẫn API**. Tệp chuẩn có đường dẫn `data/approved/financial/<sha256>.json`. Việc bàn giao workbook nhóm, quyền đọc Drive hoặc quyền ghi blob không cấp quyền công bố. Git và frontend không cần bản gốc.

| Khối của manifest | Các trường cần thiết |
|---|---|
| Khai báo | `schema_version=1`, `status=validated`, `layer=public`, `sources` và `observations`. |
| `sources` | Mỗi khóa là SHA-256 bản gốc. Mỗi biên nhận giữ `lineage`, `version`, `status=approved`, `source_url`, `rights_url`, `verified_at`, `available_at`, `public_platform_display`, `public_api_distribution`, `commercial_derivatives_cleared` và `valid_until` nếu có. Dùng URL công khai và timestamp có múi giờ. |
| `observations` | Mỗi dòng giữ `resource`, `symbol`, `code`, `period`, `scope`, `definition_version`, `unit`, `value`, `published_at`, danh sách `input_sha256` và `validation_status=validated`. Feed giá và định giá phải có `as_of` phù hợp ngày phiên và thời điểm các đầu vào sẵn có. |
| Giá trị thiếu | `value=null` đi kèm một lý do được hỗ trợ như `not_disclosed`, `missing_input`, `no_trade` hoặc `unavailable_as_of`. Các lý do này xuất hiện trong `financial_quality`. |
| Tỷ số có thể tổng hợp | Cung cấp `basis` và đơn vị %. Muốn tính trung bình gia quyền, cung cấp thêm `denominator_type` và `denominator_vnd_bn` khớp [hợp đồng benchmark](bank_benchmarks.md). Python tính thống kê từ thành viên hợp lệ và lưu danh sách thành viên. |

[Adapter phát hành](../src/platform_data/financial_release.py) quy định danh sách giá trị, các kiểm tra pháp lý, thời điểm và kiểu dữ liệu cụ thể. Khi đổi hash phê duyệt trong cấu hình, khởi động lại các tiến trình đang dùng biến môi trường cũ rồi chạy `sync`. Khi thu hồi, bỏ biến phê duyệt và khởi động lại API để dừng phục vụ ngay, sau đó chạy `sync` để cập nhật bản phát hành. Một quyền có thời hạn hết hiệu lực sẽ chặn truy cập ngay cả giữa hai lần chạy ETL. Ưu tiên thu hồi phạm vi rộng khi chưa xác định được chính xác các hàng còn quyền.

## Sao lưu và phục hồi

Dùng lệnh backup để SQLite chụp một giao dịch nhất quán, kể cả khi WAL hoạt động. Chọn một đích riêng mới trong kho lưu được phép.

```powershell
python -m src.platform_data backup --dest data/raw/platform/recovery.sqlite3
python -m src.platform_data status --db data/raw/platform/recovery.sqlite3
python -m src.platform_data serve --db data/raw/platform/recovery.sqlite3 --port 8766
```

Đối chiếu `PRAGMA integrity_check`, release ID, số lượng quan sát và checksum bản phát hành trước khi cho người dùng truy cập bản phục hồi. Database vĩ mô có thể dựng lại từ checkout đã phát hành hoặc snapshot Azure được phép và chạy `sync`. Tiến trình lịch cần cùng đường dẫn store/DB với tiến trình phục vụ API. Nếu checksum sai, khôi phục đúng phiên bản từ nguồn phát hành rồi chạy lại. Không cập nhật CSV bằng tay để vượt kiểm định.
