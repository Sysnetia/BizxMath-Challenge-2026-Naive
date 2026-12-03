# Vận hành dữ liệu vĩ mô và ngân hàng

Chạy từ thư mục gốc với Python 3.12. Platform có thể đọc ngay CSV phát hành trong Git. Các lệnh thu thập, kiểm định nguyên bản và replay sau đây dành cho máy vận hành có kho raw và manifest hợp lệ. Cài `python -m pip install -r requirements.txt`. Cài `python -m pip install -r requirements-azure.txt` để kiểm thử hoặc dùng Azure.

```powershell
python -m src.data_collection.macro_collector backfill
python -m src.data_collection.macro_collector update --reports --scheduled
python -m src.data_collection.verify_production
python -m src.data_collection.replay_updates --holdout-year 2025 --end-year 2026
python -m src.data_collection.indicator_inventory
python -m unittest discover -s tests -v
```

## Thu thập và tái lập

- WDI/GEM dùng trục năm, quý hoặc tháng do nhà cung cấp công bố. Các yêu cầu tải mới lấy từ 2015 hoặc kỳ bắt đầu muộn hơn của nguồn. Các kỳ trước 2015 đã lưu vẫn đọc được từ kho local. Lượt cập nhật thường kiểm 3 năm, 6 quý hoặc 15 tháng cuối tùy chuỗi. Lần rà soát khi nguồn sửa lịch sử tái dùng các cửa sổ đã xác minh. Bản gốc và các phiên bản ở `data/raw/macro/`.
- API SDMX Norges Bank trả CSV cho hai mã B.USD.NOK.SP và B.VND.NOK.SP trong một lần tải. Collector giữ cùng fixing và ngày giữa hai chân. Coverage liệt kê ngày chỉ có một chân từ ngày ghép được đầu tiên. Cuối tuần, ngày nghỉ và các ngày nguồn không trả cả hai chân không được nội suy. Chuỗi dùng attribution và điều khoản NLOD trong [source registry](../data/metadata/source_review.json).
- API Documents & Reports của World Bank phân trang các ấn bản Viet Nam Macro Monitoring. Python đối chiếu hai mã định danh với OKR và kiểm tra giấy phép từng ấn bản trước khi tải. Ba bản CC BY có ghi nguồn số liệu tài chính riêng. Các bản CC BY-NC hoặc chưa ghép được giữ metadata. [Quyền và đối chiếu từng nguồn](../data/metadata/report_sources.json).
- Niên giám thống kê được khám phá qua API bài đăng của Cục Thống kê. Python tải PDF từ trang ấn bản, kiểm tra tên/năm trên trang thư mục sách, trích chương tổng quan và tài khoản quốc gia theo bookmark. Phiên bản đã xác minh tra được theo SHA-256 và số trang PDF. Các hàng tiền tệ được đối chiếu tổng và thành phần. Năm xuất hiện trong hai niên giám dùng số của bản mới hơn. [Nguồn và điều kiện sử dụng](../data/metadata/report_sources.json).
- API khám phá của World Bank OKR tìm các ấn bản Taking Stock / Viet Nam Economic Update. Collector chỉ tải PDF tiếng Anh có định danh, kích thước, checksum của nhà phát hành và giấy phép CC BY khớp URI trên ấn bản. `update` tái dùng PDF đã kiểm tra khi checksum nhà phát hành giữ nguyên. Mỗi SHA mới tạo phiên bản tài liệu. Quyền bị rút khiến kết quả của tài liệu hết điều kiện xuất.
- Python chuyển PDF thật thành JSON chứa số trang vật lý và văn bản native tại `data/raw/reports/converted/<sha256>/`. Parser Taking Stock đọc mọi trang, yêu cầu chủ thể, giá trị phần trăm, cơ sở YoY/YTD và tháng/năm cùng ngữ cảnh. Ứng viên mơ hồ, số dự kiến, mâu thuẫn hoặc ngoài phạm vi chuyển sang hàng đợi local `data/metadata/report_review_queue.csv`. Sửa quy tắc và chạy lại parser khi cần. Các câu không nhận diện được chỉ thể hiện qua giới hạn độ phủ.
- `daily --reports` xét các nguồn đến hạn lúc khởi động và 22:15 giờ Việt Nam khi máy và tiến trình local đang chạy. Norges Bank công bố tỷ giá khoảng 16:00 CET ngày làm việc và nghỉ 24/12. BIZMATH dùng cửa sổ 22:15 ICT quanh năm, kiểm tra từ thứ Hai đến thứ Sáu trừ 24/12 và đối chiếu 14 ngày chồng lấn. Một lần chạy thủ công buổi sáng vẫn cho phép lượt kiểm tra sau công bố cùng ngày. Ngày lễ khác có thể trả dữ liệu cũ. [FAQ tỷ giá Norges Bank](https://www.norges-bank.no/en/topics/statistics/exchange_rates/valutakursar-faq)
- GEM cập nhật cơ sở dữ liệu hằng ngày, WDI có các đợt cập nhật theo quý. Hai nhà cung cấp chưa ấn định ngày phát hành riêng cho từng chuỗi Việt Nam trong các tài liệu đã đối chiếu. Khoảng kiểm tra local của BIZMATH là 7 ngày cho GEM tháng, 14 ngày cho GEM quý và 28 ngày cho WDI năm. Các ấn bản niên giám NSO, Taking Stock và Macro Monitoring đã thu được giữ để đọc và tái lập tại local. Đã dừng khám phá và tải ấn bản mới từ các luồng PDF này. Tác vụ NHNN chỉ được bật theo quyền của từng bộ. [Registry báo cáo](../data/metadata/report_sources.json)

Trên máy vận hành, Windows Task Scheduler chạy tác vụ `BIZMATH-Macro-Update` lúc 22:15 giờ Việt Nam. Action gọi `scripts/run_pipeline.ps1`, dùng cùng entrypoint `python -B -m src.pipeline daily`. [Hướng dẫn vận hành và phục hồi](pipeline.md) Máy cần hoạt động, có mạng, người dùng đã đăng nhập và đáp ứng điều kiện nguồn điện của tác vụ. Windows được cấu hình chạy bù khi có thể. Tác vụ kiểm tra nguồn đủ quyền và đến hạn, giữ kết quả nghiên cứu local và chỉ gửi Azure khi cấu hình có phê duyệt cho đúng manifest. Trên máy đã đăng ký, dùng một mình tác vụ này để tránh chạy song song với lệnh `daily`. Xem lần chạy kế tiếp và kết quả lần trước bằng `Get-ScheduledTaskInfo -TaskName BIZMATH-Macro-Update`.

Kho giữ một bản gốc theo SHA-256, các cửa sổ và snapshot trỏ tới bản gốc. Bản Excel inventory phục vụ review local và có thể xuất lại từ CSV sau restore. Kho raw và bằng chứng kiểm toán được quản lý trên máy vận hành. [Độ phủ lịch sử](../data/metadata/historical_coverage.csv)

Các đường dẫn replay đã hợp nhất bằng hard link cùng trỏ tới một tệp NTFS. Đọc trực tiếp được ở từng đường dẫn. Ghi đè tại chỗ sẽ đổi mọi bản liên kết. Collector ghi phiên bản mới theo SHA-256 và thay tệp bằng thao tác nguyên tử. Khi chuyển máy, cần sao lưu riêng các raw object và manifest được phép lưu. Git clone chỉ mang theo tệp được theo dõi. Sao chép theo đường dẫn hoặc giải nén ZIP có thể tốn thêm dung lượng vì tạo các bản độc lập. Đối chiếu từng SHA-256 sau phục hồi. Trên Windows, Azure restore chuyển tệp đã kiểm định vào đích bằng thao tác đổi tên nguyên tử. Trên POSIX, thư mục đích cần hỗ trợ hard link.
- Để kiểm tra các API và PDF đã lưu, chạy `python -m src.data_collection.verify_production --rebuild` trên máy có raw và manifest tương ứng. Dùng bản restore của snapshot đã phát hành để lấy các CSV và các object được cấp quyền sau khi chuyển máy.
- Các file PDF gốc ở `data/raw/reports/objects/<sha256>.pdf`. Backfill từ nguồn chỉ khôi phục được phiên bản còn được công bố. Giữ kho raw và requests index riêng khi cần bảo toàn đúng vintage. Bản sao Azure chỉ có thể restore sau khi đã upload manifest.
- [Bản Excel](../data/metadata/indicator_inventory.xlsx) là snapshot review. Chạy lại CSV bằng lệnh inventory ở trên. Để xuất lại Excel, chạy `node src/data_collection/export_inventory.mjs` trong môi trường có Node, Python và `@oai/artifact-tool` (có thể đặt `NODE_PATH` tới thư mục node_modules chứa package). Pipeline production chạy độc lập với công cụ tạo Excel.

## Backfill NHNN

Để chạy giao diện tải tự động, cài `python -m pip install -r requirements-sbv.txt` và `python -m playwright install chromium`. Chủ dự án duyệt tải lịch sử qua nút tải công khai của tám bộ cho nghiên cứu local. Chạy tuần tự `python -m src.data_collection.sbv_export backfill --local-research --dataset 404 --start 2015-01-01` hoặc `python -m src.data_collection.sbv_pdf --backfill --start 2015-01-01` cho PDF 23. Bộ 404 dùng khoảng ngày ngắn hơn khi file đạt 1.000 dòng. Python lưu bản gốc theo SHA-256, biên nhận từng khoảng và thông báo của cổng. Kiểm định kinh tế, quyền xuất bản và quyền Azure áp dụng riêng. [Hồ sơ quyền từng bộ](../data/metadata/source_review.json)

## Độ mới và tính liên tục

Sau mỗi lượt backfill/update, pipeline phân loại dữ liệu và cập nhật inventory CSV. Bảng MVP gồm ACTIVE và DELAYED có bằng chứng công bố liên tục. Với WDI năm, GEM tháng, GEM quý và tỷ giá ngày, ngưỡng cảnh báo/quá hạn tính từ cuối kỳ lần lượt là 400/630, 65/185, 120/275 và 5/14 ngày lịch. Đây là ngưỡng vận hành BIZMATH. Ngày công bố, độ trễ chính thức và ngày công bố kế tiếp giữ trống hoặc ghi chưa xác định khi thiếu bằng chứng. Bảng độ mới ghi riêng kết quả poll và trạng thái độ trễ. Một lần poll thành công có thể trả NO_NEW_DATA khi dữ liệu đã quá hạn. Lượt API có kỳ mới ghi UPDATED. Lượt chỉ điều chỉnh hoặc thu hồi khóa ghi REVISED. Trường last_new_observation chỉ thay đổi khi thêm kỳ. [Theo dõi từng mã](../data/metadata/series_freshness.csv).

Replay kiểm tra hai cửa sổ năm tham chiếu tách biệt qua API thật với cùng parser. Kết quả phản ánh số liệu hiện do nguồn cung cấp, gồm cả các điều chỉnh sau kỳ quan sát. Để so sánh đúng vintage cần giữ bản raw và SHA của lần tải đó. [Kết quả replay](../data/metadata/update_replay.csv) và [đối chiếu nguồn cho các mục tiêu ngân hàng](../data/metadata/p0_source_audit.json).

Mỗi 30 ngày, Python đọc danh mục phiên bản WDI tại API nguồn 57. Với 12 mã WDI, pipeline so sánh năm Việt Nam mới nhất giữa bản cuối của hai năm trước và các ấn bản cuối quý có sẵn trong cửa sổ 400 ngày gần nhất. Tháng 4/2026, NPL mới đến 2022. Đến bản tháng 7/2026, WDI đã bổ sung đến 2024. NPL được giữ DELAYED tối đa 1.095 ngày từ cuối kỳ khi bằng chứng còn mới (đã kiểm tra trong 90 ngày), bản so sánh nằm trong 400 ngày và năm mới nhất khớp bảng hiện hành. Nếu bằng chứng hết hạn, pipeline quay về ngưỡng WDI thông thường. [Kết quả qua các ấn bản](../data/metadata/wdi_vintages.csv).

## Azure Blob Storage

Lấy mã manifest, checksum và số quan sát từ [biên nhận phát hành](../data/metadata/azure_publication.json). Snapshot dùng bốn container private. Lệnh `plan` kiểm tra phần tăng thêm và trần dung lượng mặc định 64 MiB. Lịch sử nghiệm thu và giới hạn đã duyệt cho từng lần chuyển được ghi trong [báo cáo phát hành](../BIZMATH_FULL_REVIEW.md).

Snapshot v3 gồm hai bảng MVP/supporting, series_freshness, wdi_vintages, update_replay và p0_source_audit. Bộ lập kế hoạch đối chiếu quyền hiện tại, bản gốc API/PDF, kết quả replay và nội dung hai bảng xuất. Restore kiểm tra SHA-256, quyền và dữ liệu liên quan trong thư mục tạm trước khi xuất sang đích. Thời điểm phát hiện quan sát lần đầu thuộc nhật ký của máy lập snapshot. Snapshot v2 cũ vẫn dùng được.

Module dùng `AzureCliCredential`, địa chỉ storage account trong biến môi trường và bốn container private đã có. Thiết lập biến môi trường theo [file mẫu](../.env.example) trong shell chạy lệnh. Phản hồi API thuộc `raw-data`, PDF thuộc `documents`, CSV chuẩn hóa và số trích xuất thuộc `processed`, catalog và registry thuộc `metadata`. Blob dữ liệu nằm dưới `macro-industry/objects/`. Manifest trong `metadata/macro-industry/snapshots/` ánh xạ object về đường dẫn local. Bản cũ được giữ để kiểm chứng.

| Lệnh sau `python -m src.data_collection.azure_sync` | Kết quả |
| --- | --- |
| `plan --offline` | Kiểm kê file local và ước lượng trần dung lượng. |
| `probe` | Upload hoặc nhận lại file thử cố định 51 byte, tải xuống và xác nhận SHA-256. |
| `plan` | Đối chiếu với blob hiện có, báo số object mới, dung lượng, file loại trừ, kích thước manifest và giới hạn của lần chạy. |
| `push --cost-reviewed` | Sau khi rà soát dry-run, hạn mức và chi phí, upload object mới và ghi manifest khi đã đủ dữ liệu. |
| `pull --snapshot HASH --dest THU_MUC` | Dry-run khôi phục bằng hash do push trả về. Thêm `--apply --cost-reviewed` để khôi phục thật. `--reuse-dir BAN_CU` tái sử dụng file trùng SHA-256. |

## Đọc dữ liệu trên platform

Trên máy cần restore, đăng nhập Azure CLI bằng danh tính có quyền đọc blob trong bốn container, ví dụ Storage Blob Data Reader. Chọn thư mục đích mới cho mỗi lần restore. Từ gốc repo, lập kế hoạch tải tới một thư mục mới bằng PowerShell.

```powershell
$release = Get-Content -Raw data/metadata/azure_publication.json | ConvertFrom-Json
$dest = Join-Path ../restored-production $release.snapshot_sha256
python -m src.data_collection.azure_sync pull --snapshot $release.snapshot_sha256 --dest "$dest" --max-bytes 134217728
```

Lệnh trên chỉ lập kế hoạch. Khi đã duyệt chi phí cho lượt tải trên máy đích, thêm `--apply --cost-reviewed` và chọn thư mục trống. Công cụ kiểm SHA-256 của manifest và nội dung từng object, sau đó tái kiểm quyền. Từ gốc repo có thể dùng ngay bản khôi phục như sau.

```python
import json
from pathlib import Path
from src.data_collection.sustainability import read_mvp_observations

release = json.loads(Path("data/metadata/azure_publication.json").read_bytes())
data = Path("../restored-production") / release["snapshot_sha256"] / "data"
rows = list(read_mvp_observations(data))
assert len(rows) == release["views"]["mvp"]["observations"]
fx = list(read_mvp_observations(data, code="usd_vnd_norges_cross_mid_d"))
```

Để lọc theo nhóm chỉ tiêu, nguồn, đơn vị, tần suất, trạng thái kiểm định hoặc khoảng ngày, dùng giao diện chung dưới đây. `start` và `end` bao gồm hai biên, tính theo ngày cuối kỳ quan sát. Với dữ liệu PDF, bộ lọc nguồn tra nhà xuất bản qua mã và phiên bản trong catalog. Có thể chọn `layer="supporting"` để tra cứu lịch sử.

```python
from src.data_collection.sustainability import read_published_observations

credit = list(read_published_observations(
    data, layer="supporting", code="nso_yb_credit_stock_eoy_a", scope="banking_system",
    frequency="A", source="NSO", validation_status="validated",
    start="2020-01-01", end="2025-12-31",
))
```

Đọc bảng PDF theo `code,period` và nối `document_id,document_version` sang catalog. Định nghĩa, đường dẫn CSV, quy tắc kiểm định và quyền xuất có trong [data dictionary](../data/metadata/data_dictionary.md). Bộ so sánh 27 ngân hàng chờ dữ liệu của Tấn và Quỳnh theo [data contract](bank_benchmarks.md).


## Xử lý lỗi thường gặp

- **Clone mới đọc được CSV nhưng kiểm định báo thiếu raw hoặc requests index.** Restore snapshot đúng phiên bản vào thư mục mới rồi chạy `python -m src.data_collection.verify_production --published-snapshot --data-dir <thu_muc_restore>/data`. Dùng `--rebuild` trên máy lưu đầy đủ các bản gốc cần để replay.
- **Azure báo thiếu cấu hình, thiếu quyền hoặc vượt trần.** Đặt biến ở [.env.example](../.env.example) trong shell đang chạy, đăng nhập Azure CLI với danh tính đã cấp quyền blob và chạy lại `plan`. Đối chiếu lượng dữ liệu mới với hạn mức của lần chuyển trước khi xác nhận chi phí.
- **Collector trả NO_NEW_DATA hoặc NOT_DUE.** Tra `series_freshness.csv` theo mã để xem kỳ gần nhất, lần tải thành công và lịch kiểm tra. Khi có lỗi kết nối hoặc thay đổi schema, giữ snapshot đã kiểm định và xử lý lỗi trước lần chạy tiếp theo.
