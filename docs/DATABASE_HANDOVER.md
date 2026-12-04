# Bàn giao database và API

Khi chạy theo lịch Windows, kiểm tra IP và rule có thời hạn 55 giây. Nếu hết thời gian, tác vụ kiểm tra kết nối tới đúng máy chủ PostgreSQL rồi sử dụng phiên TLS xác minh đầy đủ khi đường kết nối sẵn có. Operator xem trường `preflight` trong `raw/pipeline/scheduler/last-writer-check.json`. Quyền chỉnh rule vẫn thuộc operator.

## Database trung tâm V7

PostgreSQL Flexible Server 16 tại Malaysia West giữ bản phát hành công khai. FastAPI dùng login chỉ đọc qua TLS `verify-full`. Writer đối chiếu staging và nguồn, giữ khóa giao dịch rồi áp dụng số dòng thay đổi. Nếu transaction thất bại, API tiếp tục đọc bản đã commit trước đó. Các kiểu dữ liệu và khóa được trích từ server đã triển khai. [ERD](DATABASE_ERD.md) · [Schema SQL](DATABASE_SCHEMA.sql) · [Từ điển](DATA_DICTIONARY.md) · [Lineage](database/lineage.json)

`python -m src.platform_data.postgres_sync migrate` dùng role migration. `python -m src.pipeline cloud-release` kiểm tra bundle, bản gốc trong Blob và release tiền nhiệm trước khi dùng writer. Trên Windows, `. ./scripts/db_session.ps1 -Roles reader` nạp thông tin xác thực mã hóa riêng cho người dùng hiện tại. Database nghiên cứu local giữ dữ liệu tài chính của nhóm. [Ma trận độ phủ](DATA_INTEGRATION_MATRIX.md) · [Mở platform](HANDOVER.md) · [Phục hồi](RECOVERY_GUIDE.md)

## Backend SQLite offline


SQLite dùng giao dịch và WAL để một tiến trình cập nhật trong khi các trang tiếp tục đọc phiên bản đã phát hành. Mặc định tệp nằm ở `data/raw/platform/bizmath.sqlite3`. Có thể chỉ định `--db` hoặc đặt `BIZMATH_DATABASE_PATH`. Python hỗ trợ sẵn SQLite. Cơ sở dữ liệu local này dùng cho technical MVP.

## Khởi động từ checkout

Chạy các lệnh từ gốc repository bằng Python 3.12. Lệnh `sync` tự chạy các migration còn thiếu, đối chiếu dữ liệu phát hành và nạp vào database.

```powershell
python -m pip install -r requirements/platform.txt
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

## Canary PostgreSQL đọc trực tiếp Azure Blob

Lúc 23:58 ICT ngày 03/12/2026, `pg_cron` trên server B1ms tự gọi hàm thử bằng role chuyên dụng. `azure_storage` dùng system-assigned managed identity để đọc 1 manifest và hai CSV kinh tế của đúng release. Gói có 2.448.907 byte, gồm 5.054 quan sát MVP và 176 supporting. Giá trị trả về và biên nhận chỉ xác nhận các byte của bản phát hành hiện hành. [Hàm kiểm tra](../scripts/postgres_blob_trial.sql) · [Biên nhận nghiệm thu](COMPLETION_LEDGER.json)

- Cửa sổ bảo trì thực tế kéo dài từ 23:52 ngày 03/12 đến 00:01 ngày 04/12 ICT. Trước restart, tác vụ ETL Windows ở trạng thái Ready, không có giao dịch ứng dụng đang xử lý hoặc prepared transaction, khóa phát hành khả dụng. Bản sao lưu đã nghiệm thu khớp bản phát hành và phiên bản migration. Từ lúc yêu cầu restart đến khi kiểm lại SQL/ARM Ready là 62 giây theo đồng hồ máy vận hành. Khoảng mất kết nối của từng client chưa đo trực tiếp.
- Hàm SQL cố định account, container và ba đường dẫn theo SHA-256. Quyền Blob dùng điều kiện khớp tên chính xác và loại thao tác List. Role SQL chỉ được đọc những cột production cần đối chiếu và ghi biên nhận ở schema thử. Mã SQL do người vận hành triển khai từ Git. Dữ liệu Blob chỉ đi qua decoder text, mã hóa lại UTF-8 và kiểm SHA-256 trước khi đọc manifest hay đếm dòng CSV. Bộ thử giới hạn statement 30 giây, lock 2 giây, work_mem 2 MiB và một kết nối cho role.
- Lượt đầu kiểm checksum, provenance và số dòng, thấy một biên nhận trong giao dịch rồi rollback về 0. Lượt `pg_cron` ghi một biên nhận và gọi lại hàm trong cùng giao dịch. Nhánh `NO_CHANGE` kết thúc trước thao tác đọc Blob. Test PostgreSQL 16 local xác nhận nhánh này vẫn chạy khi gỡ hẳn transport giả lập. [Kiểm thử hồi quy](../tests/test_postgres_blob_trial.py)
- Trong mẫu Azure Monitor một phút chứa job, CPU trung bình 8,68%, bộ nhớ 56,04% và 1,5 IOPS cho toàn server. CPU credits là 48 ở mẫu 23:55 và 49 ở mẫu 00:01 ICT sau job. Đây là số đo cấp server, chưa tách được mức sử dụng riêng của job 2,31 giây.
- Đã gỡ job thử, khóa đăng nhập role, thu hồi đăng ký account trong extension, xóa cả hai Azure role assignment và custom role của đợt thử. Cờ đọc Blob công khai ẩn danh đã tắt. Hai extension và managed identity còn sẵn trên server. Firewall giữ nguyên. Windows tiếp tục phát hành lúc 22:15 ICT.

Tham số sau thử nghiệm gồm `shared_preload_libraries=pg_cron,pg_stat_statements,azure_storage`, `azure.extensions=PG_CRON,AZURE_STORAGE`, `cron.database_name=bizmath` và `azure_storage.public_account_access=off`. Khi cần khôi phục cấu hình trước đợt thử, đối chiếu file baseline riêng, kiểm tra không có job, đăng ký storage account hay dependency mới. Gỡ extension trong database sau khi xác nhận không có phụ thuộc. Khôi phục allowlist rỗng, preload `pg_cron,pg_stat_statements` và cron database `postgres`. Chỉ khôi phục cờ truy cập public về mặc định sau khi gỡ extension. Việc hoàn nguyên tham số tĩnh cần cửa sổ restart. Phê duyệt bảo trì ngày 03/12 đã kết thúc. [Cấu hình extension](https://learn.microsoft.com/en-us/azure/postgresql/extensions/how-to-configure-azure-storage-extension)

Để kiểm tra lại gói trên máy có manifest gốc đã lưu, chạy từ repository. Lệnh đầu lập bảng so sánh tám đầu vào. Lệnh thứ hai chỉ xuất SQL cho người vận hành xem xét.

```powershell
python -m scripts.postgres_blob_trial $manifest --promotion-plan
python -m scripts.postgres_blob_trial $manifest
```

Writer cần gói đủ tám đầu vào đã khóa theo release. Hai CSV, document catalog, inventory và freshness khớp. Snapshot thiếu `metadata/banks.json`, `metadata/bank_master.csv` và chứa phiên bản `metadata/source_review.json` có checksum khác. Đã chuẩn bị trên máy vận hành đúng ba file canonical từ checkout, tổng 63.382 byte. Manifest so sánh local có SHA-256 `62f6bdc6a28b27f7314225548d93f85fc26d1690899b008f179c75e04ccaa2cd`. Thư mục riêng phục vụ duyệt là `~/.bizmath/v7/pg-blob-trial-20261203/local-promotion-inputs/<release-id>/`. Các object này thuộc release hiện hành và chưa được upload trong đợt thử. Ngày 04/12, chủ dự án duyệt một kỳ Norges mới. Quyền đọc phải gắn đúng tám object và envelope của kỳ đó, tối đa hai lượt đọc gói và 0,10 USD giao dịch. Biên nhận cũ ghi lại điều kiện tại thời điểm canary. Nghiệm thu promote nguyên tử, phục hồi sau lỗi và lượt chạy lặp trước khi chuyển lịch Windows.

## Gói phát hành tỷ giá cho PostgreSQL

Worker v1 nhận đúng tám đầu vào public của ETL, bao gồm hai CSV quan sát, catalog, inventory, freshness, registry nguồn và hai tệp danh mục ngân hàng. Công cụ so SHA-256 từng tệp với biên nhận platform, kiểm quyền và provenance của từng quan sát với manifest Blob. Nó dựng hai release trong SQLite riêng, tính thay đổi theo khóa và tạo envelope theo nội dung. Bản này chỉ nhận lượt cập nhật tỷ giá Norges Bank có tối đa 14 ngày giao dịch thêm hoặc điều chỉnh. Mọi release có thay đổi ngoài phạm vi đi qua quy trình phát hành đầy đủ.

```powershell
python -m src.data_collection.pg_release_package --previous-data $previousData --data-dir $candidateData --snapshot-manifest $blobManifest --dest $privateOutput --remote-plan
```

Lệnh trả digest của predecessor, candidate, envelope và số byte thiếu theo từng object. Kết quả được lưu riêng trong thư mục đích. Khi có candidate mới, người duyệt đối chiếu quyền, ngân sách, manifest, predecessor và delta. Để chuyển gói đã duyệt, thêm `--apply --approved-package <sha256> --max-bytes <approved-bytes> --cost-reviewed`. Công cụ xác thực byte trước khi ghi, tạo object còn thiếu, đọc lại phần vừa truyền để kiểm SHA và ghi envelope cuối cùng. Retry dùng lại object đã có. Quyền xuất bản vào Blob và quyền PostgreSQL đọc gói là hai quyết định riêng.

**Triển khai database.** Dùng hai role riêng `bizmath_fx_executor` (NOLOGIN) và `bizmath_fx_cron` (LOGIN). Người quản trị cài [SQL đã kiểm thử](../scripts/postgres_fx_worker_v1.sql) sau khi có phê duyệt triển khai. Role cron chỉ được gọi `SELECT bizmath_fx_worker.promote()`. Managed identity cần quyền đọc theo đúng tám object và envelope của candidate được duyệt. Bảng approval do chủ triển khai quản lý, ghim SHA, byte, predecessor và candidate. Lúc khởi tạo một phiên cron mới áp dụng statement timeout 45 giây, lock timeout 3 giây và work_mem 4 MiB. Theo dõi CPU, RAM, CPU credits, thời gian chạy và biên nhận từng lần trên B1ms.

Chỉ lập lịch một lần cho lần phát hành được duyệt. Khi job thành công, đọc lại release qua API và quan sát sự kiện release ở giao diện, replay trả NO_CHANGE, sau đó gỡ lịch thử. Khi job lỗi, giao dịch rollback và writer Windows tiếp tục với cùng khóa giao dịch. Để thu hồi, gỡ lịch, xóa bản ghi approval, thu hồi quyền đọc object và quyền gọi worker. Việc khôi phục release đã commit dùng đường phục hồi có kiểm định. Trước khi chuyển scheduler cần một kỳ mới thực sự phát hành từ cloud.

**Bằng chứng local.** Hai lượt kiểm thử PostgreSQL 16 dùng release public ngày 02 và 03/12/2026. Đầu vào lịch sử có tám object và envelope 4.827 byte, SHA `40f9dabcf388b95e0e73366df0912f35b8c2e83d330a68b18fbc495aebb194f1`. Một quan sát mới, ngày mới nhất của chỉ tiêu và biên nhận sức khỏe nguồn đã đổi. Thử tranh khóa, sai predecessor, sai migration, sai một trong tám object và sai checksum sau ghi đều bảo toàn release. Giao dịch thành công tăng từ 5.229 lên 5.230 quan sát, ghi lịch sử và phát sự kiện qua release journal. Lượt lặp trả NO_CHANGE. Phần đọc Blob của hai bài test dùng transport trong PostgreSQL local. [Kiểm thử](../tests/test_postgres_fx_worker.py)

Để tái lập, đặt `BIZMATH_POSTGRES_TEST_DSN` tới cụm loopback dùng riêng cho test, `BIZMATH_FX_TEST_PREVIOUS_DATA` và `BIZMATH_FX_TEST_CANDIDATE_DATA` tới thư mục data ở hai revision Git `99795df^1` và `99795df`. Đặt `BIZMATH_BLOB_TRIAL_TEST_MANIFEST` tới manifest Blob `1f4612a22251e7083df4fff212aef1a1f8b3ee7dc1c89a36b692893ee8e8fed8`. Chạy `python -m unittest discover -s tests -p test_postgres_fx_worker.py -v`.

**Chạy thử một kỳ mới.** Phê duyệt ngày 04/12 áp dụng cho một ngày giao dịch mới sau kỳ 03/12 của release `a3e765a3`. Công cụ dưới đây dựng kế hoạch riêng, bao gồm SQL chạy một lần và định danh ARM để thu hồi. Tệp đầu ra chỉ dùng nội bộ. Các quyền đọc tự hết hạn hai phút sau giờ đã chọn. [Điều kiện truy cập Blob theo thời gian UTC](https://learn.microsoft.com/en-us/azure/storage/blobs/storage-auth-abac-attributes)

```powershell
python -m scripts.postgres_fx_trial --previous-data $previousData --candidate-data $candidateData --snapshot-manifest $blobManifest --package-dir $privateOutput --subscription $subscriptionId --server-principal $managedIdentityId --run-at $utcMinute --metrics $recentAzureMetrics --estimated-usd $estimate --plan-file $privatePlan
```

Người vận hành đối chiếu thông số mới nhất, chụp trạng thái trước thử, áp dụng grant và lịch trong plan khi các điều kiện khớp. Sequence tiêu thụ quyền đọc trước lần truy cập Blob đầu tiên, kể cả khi giao dịch rollback hoặc mất kết nối. Replay dùng receipt đã commit và đọc lại 0 byte từ Blob. Sau khi job kết thúc hoặc hết hạn, chạy cleanup trong plan và xác minh grant, đăng ký tài khoản và job đã được thu hồi. Giữ lại biên nhận, số dòng, release API/SSE cùng CPU, RAM và CPU credits để quyết định chuyển lịch.

### Kết nối PostgreSQL khi địa chỉ IPv4 của operator thay đổi

Trên Windows, chạy `./scripts/platform.ps1 firewall-check` để so sánh IPv4 hiện tại với quy tắc `operator-single-ip` của server. Khi IP đổi, operator có quyền cập nhật quy tắc có thể chạy `./scripts/platform.ps1 firewall-update`. Công cụ dùng phiên Azure CLI hiện hành, xác nhận IPv4 từ hai dịch vụ HTTPS và đọc lại quy tắc sau khi thay đổi. Kết quả `MATCH` nghĩa là địa chỉ đã khớp. Việc chỉnh quy tắc có thể cần một khoảng thời gian ngắn để có hiệu lực.

Các phiên PostgreSQL do `scripts/db_session.ps1` mở chạy kiểm tra chỉ đọc trước khi nạp thông tin đăng nhập. Khi thiếu quyền đọc cấu hình Azure, công cụ thử đường TCP hiện có và tiếp tục xác thực cơ sở dữ liệu bằng TLS verify-full nếu kết nối được. Designer có thể dùng bản offline hoặc giao diện nghiên cứu đã được cấp quyền. Quyền thay đổi firewall thuộc operator.
