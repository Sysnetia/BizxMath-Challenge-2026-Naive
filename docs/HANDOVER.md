# Bàn giao vận hành BIZMATH V7

## Vận hành V7

Từ checkout Windows có Python 3.12, mở **BIZMATH.bat**. Máy mới dùng dữ liệu công khai trong checkout để dựng SQLite. Khi thiếu thư viện, launcher tạo `.venv` trong checkout và dùng pip cài `requirements-platform.txt`. Lần cài cần quyền ghi checkout và truy cập kho gói. Nếu dùng `BIZMATH_PYTHON`, người vận hành cài các phụ thuộc vào đúng interpreter đã chọn. Trên máy đã cấu hình, bản công khai dùng reader Azure; muốn dùng SQLite, chạy `.\BIZMATH.bat --database offline`. Bản nội bộ dùng snapshot công khai và database nghiên cứu cùng máy.

Các lệnh bên dưới chạy từ thư mục repo. Cài thêm `requirements-postgres.txt` cho PostgreSQL và `requirements-azure.txt` cho Blob. Công cụ sao lưu cần `pg_dump` và `pg_restore` tương thích PostgreSQL 16. `requirements-db-tools.txt` bổ sung công cụ tạo tài liệu.

```powershell
.\scripts\platform.ps1 start
.\scripts\platform.ps1 status
.\scripts\platform.ps1 start --mode research
.\scripts\platform.ps1 status --mode research
.\scripts\platform.ps1 source-health
.\scripts\platform.ps1 update
.\scripts\platform.ps1 cloud-status
.\scripts\platform.ps1 cloud-check
.\scripts\platform.ps1 backup
.\scripts\platform.ps1 stop --mode research
.\scripts\platform.ps1 stop
```

Mỗi mode giữ PID, cổng và biên nhận riêng dưới hồ sơ người chạy. Script nhận diện đúng tiến trình trước khi dừng. Mở trang công khai ở `http://localhost:8775/`. Với chế độ nội bộ, lệnh `start --mode research` mở trình duyệt bằng vé dùng một lần, có hiệu lực 90 giây cho tài khoản hệ điều hành đã đăng ký. Phiên nhóm hết hạn sau một giờ. Quản trị viên máy dùng `enroll-member --member <tên>` để đăng ký mật khẩu cho thành viên đã được chấp thuận. `enroll-local` dành cho tài khoản hệ điều hành của thành viên được chủ dự án xác nhận. Phiên nội bộ chỉ phục vụ trên loopback của máy nghiên cứu. [Quyền truy cập và thu hồi](SECURITY_HANDOVER.md)

Dùng `configure --data-dir <kho-riêng>` khi đổi máy và `configure --pg-bin <thư-mục-bin>` khi công cụ PostgreSQL nằm ngoài PATH. Máy mới có thể mở ngay bản offline bằng `start --database offline`. Khi chuyển giữa cloud và offline, dừng instance công khai trước. `refresh-offline` dựng lại snapshot từ dữ liệu có biên nhận trong checkout. Trang hiển thị ngày tạo snapshot và độ mới riêng của từng chỉ tiêu.

`cloud-trigger` gửi workflow dispatch sau khi workflow đã được duyệt trên nhánh mặc định. `sync-azure` lập kế hoạch trước. `publish-backup --manifest <biên-nhận>` tính SHA và lượng truyền của gói phục hồi. Áp dụng cần digest đã duyệt và `--apply --cost-reviewed`. [Phục hồi từ Blob](RECOVERY_GUIDE.md) · [Lịch chạy và chi phí](CLOUD_ARCHITECTURE.md) · [Nghiệm thu](FINAL_ACCEPTANCE_REPORT.md)

## Công cụ pipeline và bản SQLite tương thích


## Mở ứng dụng

Từ gốc checkout, chạy các lệnh sau trên Python 3.12. SQLite tự khởi tạo trong thư mục dữ liệu. FastAPI phục vụ cả HTML, biểu đồ và API trên cùng cổng.

```powershell
python -m pip install -r requirements-platform.txt
python -m src.pipeline platform --data-dir data
python -m src.platform_data serve --data-dir data --port 8765
```

Mở [trang vĩ mô](http://127.0.0.1:8765/#/macro), [ngành ngân hàng](http://127.0.0.1:8765/#/industry), [sàng lọc và so sánh](http://127.0.0.1:8765/#/screener), [phân tích cổ phiếu](http://127.0.0.1:8765/#/stock) hoặc [thư viện báo cáo](http://127.0.0.1:8765/#/reports). [Health](http://127.0.0.1:8765/api/v1/health) trả schema và mã bản phát hành. [OpenAPI](http://127.0.0.1:8765/docs) mô tả endpoint cùng tham số.

Để bàn giao riêng bộ chạy giao diện, sao chép các đường dẫn trong [manifest của bản local](../data/metadata/platform_release_manifest.json) cùng chính manifest. Trong thư mục mới, chạy `python -m src.platform_data.manifest verify`, sau đó `python -m src.platform_data sync` và `python -m src.platform_data serve`. Danh sách này gồm phần mềm và hai bảng đã phát hành cùng metadata dùng bởi ETL. Manifest ghi cách so SHA cho từng tệp. Hai bảng kinh tế dùng SHA-256 của byte nguyên bản.

## Vận hành trên máy giữ kho gốc

Cài các bộ phụ thuộc theo connector cần vận hành. `requirements-drive.txt` dành cho OAuth; `requirements-financial.txt` dành cho xử lý workbook và bảng BCTC; `requirements-azure.txt` dành cho Azure CLI/SDK. Máy chỉ xem ứng dụng dùng `requirements-platform.txt`. Máy xử lý PDF dùng pdfplumber, Windows OCR hoặc Tesseract cục bộ cho trang scan. Kho kết quả MinerU cũ vẫn đọc được.

```powershell
python -m src.pipeline status --data-dir $env:BIZMATH_DATA_DIR
python -m src.pipeline daily --data-dir $env:BIZMATH_DATA_DIR
python -m src.pipeline resume --data-dir $env:BIZMATH_DATA_DIR
python -m src.platform_data serve --data-dir $env:BIZMATH_DATA_DIR --port 8765
```

Đặt `BIZMATH_DATA_DIR` trong shell trỏ đến đường dẫn tuyệt đối của kho dữ liệu vận hành. Tham số `--data-dir` kết nối API với cùng database mà scheduler cập nhật. `BIZMATH_DATABASE_PATH` ghi đè đường dẫn SQLite khi cần.

Tác vụ Windows `BIZMATH-Macro-Update` gọi [run_pipeline.ps1](../scripts/run_pipeline.ps1) lúc 22:15 ICT. Hai tham số của action là đường dẫn Python và thư mục dữ liệu. Giữ trigger, principal và điều kiện nguồn điện hiện tại khi chuyển vị trí mã. Máy phải bật và danh tính scheduler phải đọc được dữ liệu. Run ID, request thực, nguồn đến hạn, revision và lỗi theo stage nằm trong `raw/pipeline/runs/`. Lệnh `resume` tiếp tục theo checkpoint. Nguồn trả 429 có thời gian chờ; một nguồn lỗi vẫn cho phép các nhánh độc lập chạy.

## Drive, BCTC và Azure

Hai manifest Drive riêng ghi các phiên bản đã thấy, tài liệu chuyển vị trí, file rời phạm vi và object SHA-256. Scheduler kiểm kê định kỳ, so sánh phiên bản rồi tải phần thay đổi trong ngân sách. Trên máy đã nghiệm thu, ngân sách binary local là 16 MiB mỗi lượt, chia giữa hai thư mục. File lớn hơn phần ngân sách còn lại nằm trong hàng đợi. Hãy điều chỉnh ngân sách local sau khi xem kích thước file; chi phí Azure có phê duyệt riêng. Một ID bị xóa khỏi Drive sẽ ra khỏi inventory hiện tại, còn object kiểm toán nằm trong cache lịch sử. [Đăng nhập và phục hồi OAuth](drive_scheduler.md)

Catalog bàn giao riêng nằm trong `raw/pipeline/financial_catalog/`. Tên file cho manh mối về năm; trường kỳ chưa xác minh vẫn để trống. Cặp tài liệu theo ngân hàng và năm cần đối chiếu với bản gốc trước khi dùng để tính tỷ số. Chính sách nhận dạng bảng, phạm vi, đơn vị và bằng chứng quyền áp dụng cho từng phiên bản. [Bảng và nguồn công bố](DATABASE_HANDOVER.md)

```powershell
python -m src.preprocessing.drive_statement_replay --data-dir $env:BIZMATH_DATA_DIR --symbol ABB
python -m src.data_collection.financial_archive plan --data-dir $env:BIZMATH_DATA_DIR --save-plan
python -m src.pipeline sync-azure --data-dir $env:BIZMATH_DATA_DIR
```

Lệnh đầu so hai số trong cùng dòng của Markdown với trang PDF đã đọc độc lập, lưu tọa độ và trạng thái để kiểm định. Lệnh hai tính delta tài chính local; lệnh ba lập kế hoạch kho vĩ mô. Quản lý blob hiện có bằng xác thực Azure CLI. [Điều kiện cấp quyền và restore kho tài chính](financial_archive.md) · [Dữ liệu vĩ mô và restore](data_sources.md)

## Kiểm tra và phục hồi

```powershell
python -m unittest discover -s tests -v
python frontend/tests/smoke.py --url http://127.0.0.1:8765
python frontend/tests/release_replay.py
```

Các bài kiểm thử trình duyệt dùng Python Playwright và Chromium. Lệnh replay dùng hai phiên bản Git thực tế trong database tạm. Các test cần bản gốc hoặc bàn giao riêng sẽ báo skip trên checkout công khai. Nếu checksum sai, kiểm tra manifest và restore bản gốc vào thư mục riêng; kiểm tra lại trước khi đổi nguồn phục vụ. API có dữ liệu cũ thì so release ID giữa `/api/v1/release` và database được scheduler cập nhật. Với nguồn tài chính hết quyền, thực hiện thủ tục thu hồi trong [hướng dẫn database](DATABASE_HANDOVER.md).

[Bàn giao UI/UX](DESIGN_HANDOVER.md) · [Ma trận nghiệm thu](FINAL_ACCEPTANCE_REPORT.md)

## Đưa checkpoint tỷ giá cloud qua kiểm định

Từ kho vận hành có dữ liệu và bản gốc đã kiểm chứng, dùng SHA-256 tin cậy của receipt, CSV gốc và một thư mục đích mới. Entrypoint dùng lại parser Norges, chuẩn hóa theo khóa và ghi kết quả trong candidate riêng.

```powershell
python -m src.pipeline replay-staged-fx --data-dir $operationalData --checkpoint-file $receipt --checkpoint-sha256 $receiptSha --staged-original $rawCsv --dest $privateCandidate
```

`NO_NEW_DATA` kèm `quality.status=NO_CHANGE` kết thúc ở bước này. `REVIEW_REQUIRED` giữ kết quả để đối soát. Khi có thay đổi đã vượt kiểm định, thư mục `vetted/processed` chứa hai bảng MVP và supporting. Bản gốc, state và hàng chờ duyệt thuộc kho riêng. Chuẩn bị gói phát hành dựa trên biên nhận snapshot và bộ tám đầu vào public của cùng phiên bản, rồi chạy theo phê duyệt có giới hạn cho kỳ mới. [Thử nghiệm một kỳ PostgreSQL](DATABASE_HANDOVER.md#gói-phát-hành-tỷ-giá-cho-postgresql)
