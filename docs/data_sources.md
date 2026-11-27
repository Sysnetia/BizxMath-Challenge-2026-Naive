# Chạy và tích hợp dữ liệu vĩ mô, ngân hàng

Đã kiểm tra với Python 3.12. Từ thư mục gốc chạy `python -m pip install -r requirements.txt`. Cài thêm `python -m pip install -r requirements-azure.txt` cho SDK và bộ test Azure. WDI/GEM và kho World Bank dùng endpoint công cộng.

| Lệnh | Tác dụng |
| --- | --- |
| `python -m src.data_collection.macro_collector backfill` | Kiểm tra lại toàn bộ khoảng từ 2015 đến năm hiện tại, lưu các phản hồi API được phép và xuất dataset. |
| `python -m src.data_collection.macro_collector update` | Rà soát năm hiện tại và hai năm trước. Sau 30 ngày kể từ lần rà soát toàn bộ của từng chuỗi, lệnh tự kiểm tra lại lịch sử. Sổ đối chiếu trong repo được đọc lại toàn bộ mỗi lần chạy. |
| `python -m src.data_collection.macro_collector daily` | Chạy cập nhật ngay rồi lặp lúc **08:00 giờ Việt Nam** khi tiến trình và máy đang hoạt động. Dừng bằng Ctrl+C. Có thể dùng Windows Task Scheduler gọi riêng lệnh `update` nếu cần khởi động cùng máy. |
| `python -m unittest discover -s tests -v` | Kiểm thử bộ đọc nguồn, cập nhật, tính toàn vẹn, file platform và phương pháp benchmark. Backfill trước để chạy cả phép so sánh với bản raw trên máy. |

Nếu checkout không có `data/raw/macro/objects/`, test `test_published_world_bank_values_match_raw_observations` tự skip vì không thể đối chiếu raw. Chạy backfill sẽ tải lại phản hồi API hiện tại và cho phép chạy phép đối chiếu đó.

Dùng `--data-dir THU_MUC` sau tên chế độ để chạy vào kho riêng. Mã thoát 0 biểu thị các chuỗi hoạt động đã xử lý thành công. Nếu một lần lấy dữ liệu lỗi, log ghi mã chuỗi và lỗi, lệnh trả 1 sau khi xử lý các chuỗi còn lại. Chạy lại `update` để thử lại. Hai tiến trình cùng ghi một kho sẽ bị chặn bởi khóa hệ điều hành.

## Báo cáo và lịch cập nhật

`python -m src.data_collection.macro_collector backfill --reports` chạy cả hai luồng. Dùng `update --reports` cho lần kế tiếp hoặc `daily --reports --azure plan` để tiến trình local kiểm kê Azure sau mỗi lần cập nhật. Có thể chạy riêng `python -m src.data_collection.report_archive update`. Lỗi mạng được ghi theo tài liệu hoặc theo nguồn.

[Catalog](../data/metadata/document_catalog.csv) lập chỉ mục các ấn bản NSO, NHNN và các tổ chức quốc tế. API của World Bank Open Knowledge Repository cung cấp metadata và checksum của PDF tiếng Anh. Pipeline kiểm tra giấy phép từng ấn bản, kích thước, checksum và cấu trúc PDF. Bản gốc nằm tại `data/raw/reports/objects/<sha256>.pdf`. Khi checksum của nguồn giữ nguyên, update kiểm tra bản local. PDF điều chỉnh có SHA-256 và dòng phiên bản riêng. Các mục chỉ lưu metadata có trường `storage_reference` trống. Điều khoản và lý do nằm trong [registry tài liệu](../data/metadata/report_sources.json).

Đối với trang đã duyệt, pypdf trích số từ thuyết minh của PDF có đúng SHA-256. Khi nguồn đổi phiên bản, cần duyệt lại trang và câu chứa số. Bảng trích xuất giữ trang gốc, kỳ, cơ sở so sánh và độ chính xác của ngày công bố. Với PDF lãi suất NHNN do nhóm nhận hợp pháp, chạy `python -m src.data_collection.review_deposit_pdf --help` để xem cách nhập file local, tháng, URL và bằng chứng quyền xử lý. Lệnh in số liệu gợi ý ra stdout. Người phụ trách kiểm tra cận lãi suất, kỳ hạn, ngày công bố và quyền sử dụng trước khi thêm vào [sổ ngân hàng](../data/metadata/banking_releases.json).

## Azure Blob Storage

Module dùng `AzureCliCredential`, tài khoản `bizmathstorage2026` và bốn container private đã có. Thiết lập biến môi trường theo [file mẫu](../.env.example) trong shell chạy lệnh. Phản hồi API thuộc `raw-data`, PDF thuộc `documents`, CSV chuẩn hóa và số trích xuất thuộc `processed`, catalog và registry thuộc `metadata`. Blob dữ liệu nằm dưới `macro-industry/objects/`. Manifest trong `metadata/macro-industry/snapshots/` ánh xạ object về đường dẫn local. Bản cũ được giữ để kiểm chứng.

| Lệnh sau `python -m src.data_collection.azure_sync` | Kết quả |
| --- | --- |
| `plan --offline` | Kiểm kê file local và ước lượng trần dung lượng. |
| `probe` | Upload hoặc nhận lại file thử cố định 51 byte, tải xuống và xác nhận SHA-256. |
| `plan` | Đối chiếu với blob hiện có, báo số object mới, dung lượng, file loại trừ, kích thước manifest và giới hạn của lần chạy. |
| `push --cost-reviewed` | Sau khi rà soát dry-run, hạn mức và chi phí, upload object mới và ghi manifest khi đã đủ dữ liệu. |
| `pull --snapshot HASH --dest THU_MUC` | Dry-run khôi phục bằng hash do push trả về. Thêm `--apply --cost-reviewed` để khôi phục thật. `--reuse-dir BAN_CU` tái sử dụng file trùng SHA-256. |

Ngày 27/11/2026, phép thử thực tế đã xác minh file 51 byte trong container metadata và lần chạy lại nhận đúng blob đã có. Billing của subscription trả về số dư 100 USD. Hạn mức Hot LRS miễn phí còn lại chưa xác minh được. Lần đồng bộ hàng loạt dừng ở dry-run. [Kiểm tra mức sử dụng miễn phí](https://learn.microsoft.com/en-us/azure/cost-management-billing/manage/check-free-service-usage) · [API số dư credit](https://learn.microsoft.com/en-us/rest/api/consumption/credits/get?view=rest-consumption-2024-08-01).

## Đọc dữ liệu

```python
from decimal import Decimal
from src.data_collection.macro_collector import indicator_catalog, read_observations

catalog = indicator_catalog()
for row in read_observations(code="system_credit_stock_a", scope="banking_system"):
    print(row["period"], Decimal(row["value"]), row["unit"], row["source_status"])
print(catalog["system_credit_stock_a"]["attribution"])
```

Hai đầu ra công khai là [số liệu dạng dài](../data/processed/macro_observations.csv) và [độ phủ thực tế](../data/processed/macro_coverage.csv). Khóa, đơn vị, điểm gãy và bằng chứng quyền được mô tả trong [từ điển dữ liệu](../data/metadata/data_dictionary.md). Platform có thể đọc CSV trực tiếp hoặc dùng hai hàm trên. [Hợp đồng với Tấn và Quỳnh](bank_benchmarks.md) mô tả quy trình tạo benchmark khi có snapshot chỉ tiêu từng ngân hàng.

## Phạm vi cập nhật và quyền khai thác

| Nguồn | Kết luận sử dụng |
| --- | --- |
| World Bank Indicators API v2 | 11 chuỗi WDI năm và 6 chuỗi GEM tháng/quý. Bộ đọc xác nhận mã cơ sở dữ liệu, Việt Nam, mã chỉ tiêu, kỳ và số bản ghi từng lần tải. Quyền CC BY 4.0 theo metadata của từng chuỗi WDI và catalog GEM. Ghi công World Bank, bộ dữ liệu và nhà cung cấp nêu trong registry. Gửi kèm giấy phép, điều khoản và ghi chú chuẩn hóa khi chia sẻ. [Điều khoản](https://www.worldbank.org/ext/en/legal/terms-conditions/datasets) · [GEM](https://datacatalog.worldbank.org/search/dataset/0037798/global-economic-monitor) |
| Niên giám NSO, báo cáo và quyết định NHNN | Sổ do BIZMATH lập từ các số liệu, mốc thời gian và mức lãi suất đã đối chiếu. Cơ sở sử dụng các sự kiện/số liệu và giới hạn truy cập nằm trong từng registry. Người phụ trách tra ấn bản mới, xác nhận phạm vi, đơn vị, số trang và tình trạng sơ bộ trước khi cập nhật sổ. Việc chạy pipeline sau đó tự chuẩn hóa và kiểm tra lại. Quyền đối với bản trình bày, PDF và tải tự động cần xét riêng. [Luật Sở hữu trí tuệ, Điều 15](https://vanban.chinhphu.vn/?docid=219876&pageid=27160) · [Danh mục NSO](https://www.nso.gov.vn/wp-content/uploads/2025/08/QD1043-danh-muc-du-lieu-mo-nso-2025.pdf) |
| NSDP, SBV, IMF, BIS, DBnomics, Vnstock | URL đã khảo sát, phương pháp truy cập, quyền còn thiếu và kết quả thử nằm trong [official_sources.json](../data/metadata/official_sources.json). NSDP có XML CPI. Portal SBV chưa cung cấp luồng lịch sử ổn định, có quyền phù hợp cho sản phẩm. Quyết định đưa một chỉ tiêu vào danh mục mở chưa xác nhận điều kiện tự động khai thác từng tệp. Dữ liệu IMF trực tiếp và các bản phân phối lại cần xét điều khoản của nguồn gốc. |
| ADB KIDB và ADB Data Library | Kiểm tra ngày 25/11/2026. API KIDB v5 trả CSV cho `DF_MF/A..VIE`, có đơn vị, hệ số nhân và nhà cung cấp từng dòng. Dữ liệu tiền tệ Việt Nam có xuất xứ SBV/IMF. Điều khoản KIDB yêu cầu kiểm tra quyền của nhà cung cấp gốc. Chưa bật bộ thu thập. Trang bộ SME Monitor của Data Library trả HTTP 403 khi kiểm tra từ máy local. [API](https://kidb.adb.org/api) · [Điều khoản KIDB](https://kidb.adb.org/terms) · [Điều khoản Data Library](https://data.adb.org/terms-use-data) |

Dữ liệu liên ngân hàng là các ngày có số liệu đã đối chiếu. Dữ liệu tài sản hệ thống có khoảng trống giữa các ấn bản được xác minh. Tỷ giá trung tâm hằng ngày, lịch sử liên ngân hàng theo kỳ hạn, M2 đúng định nghĩa NHNN, IIP, tổng mức bán lẻ, FDI đăng ký và thực hiện chưa có luồng tự động đủ căn cứ để phát hành. Kim ngạch hàng hóa đã có qua WDI/GEM. Dữ liệu đầu tư nước ngoài ròng theo cán cân thanh toán có định nghĩa khác FDI đăng ký và thực hiện.

## Kiểm tra bản gốc, chạy lại và điều chỉnh

Phản hồi API được giữ nguyên trong `data/raw/macro/objects/<sha256>`. `requests.json` ánh xạ URL tới mã băm, thời điểm tải và các phiên bản trước. Khu vực raw nằm ngoài Git theo cấu hình có sẵn. File đã lưu được giữ lại để đối chiếu. URL có ETag hoặc Last-Modified sẽ được kiểm tra bằng HTTP có điều kiện. Với nguồn thiếu hai header này, lệnh vẫn cần tải cửa sổ yêu cầu để phát hiện sửa đổi. Nội dung trùng chỉ chiếm một bản trên đĩa.

**Tái tạo raw cache.** Các phản hồi World Bank WDI/GEM có thể tải lại từ API bằng `python -m src.data_collection.macro_collector backfill`. Backfill lấy phản hồi API hiện tại. Nếu cần chứng minh chính xác một vintage đã quan sát trước đó, giữ cache local ở `data/raw/macro/` trong kho lưu trữ nhóm được phép sử dụng. Bản cache cũ không thể bảo đảm tái tạo từ API nếu nhà cung cấp đã sửa chuỗi. `requests.json`, `series_state.json` và `writer.lock` là chỉ mục/trạng thái/khóa chạy local, không phải tài liệu nguồn. Sổ số liệu NSO/NHNN và metadata được version trong repository, nhưng file PDF gốc không được lưu tại đây. Khi cần kiểm chứng tài liệu gốc, lưu bản được phép trong kho tài liệu của nhóm và giữ đường dẫn cùng trang trong registry. Không đưa PDF, credential hoặc cache vào Git nếu chưa xác nhận quyền phân phối.

Pipeline xác thực toàn bộ kết quả của từng chỉ tiêu trước khi sửa dữ liệu đã xuất. Giá trị mới thay thế cùng khóa, giá trị `null` do API trả về rút quan sát đó khỏi dataset. Một kỳ vắng khỏi phản hồi không đủ để rút số cũ. Sổ thủ công là snapshot đầy đủ và có thể sửa cả ngày của một quan sát. File CSV được thay nguyên tử để bên đọc nhận một bản hoàn chỉnh. Khi cần theo dõi thời điểm người dùng thực sự biết số liệu, dùng ngày công bố đã xác minh và đúng ấn bản gốc.

Các kiểm thử tái hiện thêm kỳ mới, sửa số gần đây và sửa lịch sử, rút số, lỗi nguồn, truy vấn có điều kiện, khóa ghi, đối chiếu từng giá trị WDI/GEM với JSON gốc và đọc kết quả benchmark. Các phép thử thay đổi dùng fixture trong thư mục tạm. Dataset công khai chỉ chứa quan sát từ nguồn thực.

**Lần kiểm tra ngày 26/11/2026.** Đã chạy backfill từ API và các sổ đối chiếu, đọc được 947 quan sát thuộc 30 chuỗi qua interface Python. Đã đối chiếu 856 giá trị WDI/GEM với raw và 51 quan sát niên giám với trang nguồn, gồm cả hai thành phần tiền gửi. Chạy lại backfill và một lượt cập nhật thật từ chế độ daily giữ nguyên SHA-256 của cả hai CSV. Cả 20 kiểm thử đạt trên Python 3.12, gồm phép kiểm tra tăng trưởng tín dụng với số dư cùng phạm vi qua hai năm liên tiếp. Lần thử daily đã dừng tại bước chờ. Chưa có dashboard triển khai trong checkout này.

## File bàn giao

### Độ phủ đối chiếu ngày 27/11/2026

Dataset chính có 1.119 quan sát, gồm đủ 947 giá trị của Phase 1. Trong 63 chuỗi, 17 dùng API và 46 đọc sổ đối chiếu. Tỷ lệ lấy số liệu tự động từ nguồn là 27,0%. Bảng trích xuất có thêm 7 số liệu tín dụng trên 2 chuỗi World Bank. Bảng hiệu lực có 36 khoảng của 3 lãi suất. Hai bảng này được tính riêng với số quan sát của dataset chính.

Kho có 79 mục, gồm 14 PDF gốc (60.936.219 byte) và 65 mục chỉ lưu metadata. World Bank có 21 ấn bản giai đoạn 2015–2026, trong đó 14 PDF đủ quyền thuộc các năm 2015–2022. NSO có 4 niên giám và các báo cáo kinh tế, ngân hàng. NHNN có báo cáo thường niên, quyết định và bản tin. Catalog còn ghi nhận IMF Article IV 2025 và ADB Asian Development Outlook 2026. Một quyết định NHNN năm 2014 là căn cứ cho lãi suất đầu năm 2015. Lọc theo `publisher, report_type, reference_period, download_status` để xem chi tiết từng ấn bản.

Đã chạy backfill và update trực tuyến, đối chiếu 14 mã băm và kích thước PDF với catalog, kiểm tra bảng trích xuất và kiểm định toàn bộ khóa quan sát. Bộ unittest trên máy có cả raw và SDK Azure gồm 43 test đạt. Phép thử upload/download một file là tích hợp Azure thực. Kiểm thử snapshot, giới hạn dung lượng, khôi phục có kiểm tra hash và lỗi ghi đè dùng bộ giả lập trong thư mục tạm. Các PDF, cache và khóa tiến trình nằm dưới `data/raw/`, ngoài Git.

Lượt update sau backfill giữ nguyên SHA-256 của bốn CSV dữ liệu và catalog. Dry-run có đối chiếu Azure ghi nhận 64 file đủ quyền, tổng 61.694.264 byte, toàn bộ là object mới. Manifest dự kiến thêm 12.791 byte. Có 65 mục chỉ chuyển thông tin thư mục qua catalog. Tiền tố của module trên Azure hiện có một blob thử 51 byte.

| Chỉ tiêu | Độ phủ và giới hạn so sánh |
| --- | --- |
| Liên ngân hàng | Qua đêm có 4 ngày trong 2022–2026. Ngày 25/11/2026 có thêm 1 tuần, 2 tuần, 1, 3, 6 và 9 tháng. Lịch sử ngày còn gián đoạn. |
| Lãi suất điều hành | Ba công cụ có khoảng hiệu lực từ 01/01/2015 đến ngày rà soát 27/11/2026. Mốc đầu dựa trên QĐ 496 năm 2014. |
| Lãi suất huy động | Bình quân năm kỳ hạn 3, 6 và 12 tháng có đủ 2015–2025. Hai khoảng kỳ hạn từ 1 đến dưới 6 tháng và từ 6 đến 12 tháng có tháng 3, 6, 7/2025. |
| Tín dụng | Dư nợ năm 2015–2025 tách tại điểm gãy 2018. Có thêm hai số dư trong 2026, 13 mốc YTD từ 24/06/2024 tới 30/09/2026 và một mốc YoY ngày 30/09/2026. |
| Tiền gửi và cung tiền | Chuỗi tiền gửi năm 2015–2025 có đổi phân tổ. Tiền gửi dân cư và tổ chức kinh tế có số dư tháng 6–8/2026. Tổng phương tiện thanh toán theo NHNN có số dư tháng 8/2026. Huy động vốn YTD, tổng phương tiện thanh toán YTD và broad money IFS là các khái niệm riêng. |
| Tổng tài sản và nợ xấu | Tài sản có mốc 2018, bảng năm 2020–2023 và số ước gần 28,9 triệu tỷ đồng cuối 2025 cho 127 TCTD. NPL theo IMF FSI có 2015–2024. Nợ xấu nội bảng NHNN có tháng 12/2018, 3/2019 và 12/2020. Phạm vi các nhóm tổ chức khác nhau. |
| USD/VND | Tỷ giá trung tâm có 3 ngày từ 04/01/2016 tới 26/11/2026, bình quân năm 2019–2025. Chuỗi tỷ giá bình quân tháng GEM tới tháng 8/2026. |
| GDP, CPI và thương mại | GDP thực YoY của NSO đến quý III/2026, bao gồm số quý I và II đã chỉnh lý. CPI MoM, CPI YoY, xuất khẩu và nhập khẩu hàng hóa NSO có 10 tháng đầu 2026. GDP quý điều chỉnh mùa vụ của GEM đến quý II, CPI và kim ngạch tháng của GEM đến tháng 7/2026. |
| IIP, bán lẻ và FDI | Có 10 kỳ tháng trong 2026 cho IIP YoY, doanh thu bán lẻ và dịch vụ theo giá hiện hành, vốn nước ngoài đăng ký lũy kế và FDI thực hiện lũy kế. |

Sổ số liệu nội địa cần người duyệt thêm từng ấn bản. SBV có bảng trực tuyến và công bố định kỳ, nhưng quyền tự động tải lịch sử và tái phân phối từng tập dữ liệu còn cần xác nhận. Phép thử API GEM `RETSALESSA` không trả giá trị cho Việt Nam trong cửa sổ kiểm tra. `IPTOTNSKD` trả sản lượng công nghiệp theo USD cố định, khác chỉ số IIP do NSO công bố. Benchmark chờ snapshot có cỡ mẫu, kỳ, phạm vi hợp nhất và định nghĩa chỉ tiêu của Tấn và Quỳnh.

| Đầu ra Phase 2 | File |
| --- | --- |
| Dữ liệu có thể đọc ngay | [Quan sát](../data/processed/macro_observations.csv), [độ phủ từng chuỗi và kỳ thiếu](../data/processed/macro_coverage.csv), [khoảng hiệu lực](../data/processed/policy_rate_intervals.csv), [số trích xuất](../data/processed/report_extracted_facts.csv), [catalog](../data/metadata/document_catalog.csv) |
| Collector bổ sung | [Số liệu hoạt động ngân hàng](../src/data_collection/banking_releases.py), [báo cáo kinh tế NSO](../src/data_collection/nso_releases.py), [PDF tháng do nhóm cung cấp](../src/data_collection/review_deposit_pdf.py) |
| Tài liệu gốc và lưu trữ | [Kho báo cáo](../src/data_collection/report_archive.py), [đồng bộ Azure](../src/data_collection/azure_sync.py), [quyền theo nguồn tài liệu](../data/metadata/report_sources.json) |
| Kiểm thử Phase 2 | [Ngân hàng](../tests/test_banking_releases.py), [truy xuất nguồn](../tests/test_release_provenance.py), [tài liệu](../tests/test_report_archive.py), [đồng bộ](../tests/test_azure_sync.py) |

Các file tích hợp được chỉnh trong đợt này gồm `README.md`, `requirements.txt`, `requirements-azure.txt`, `.env.example`, `docs/data_sources.md`, các module `macro_collector.py`, `macro_http.py`, `official.py`, `wdi.py`, cùng data dictionary và các sổ `nso_series.json`, `nso_reviewed_facts.csv`, `official_sources.json`, `sbv_assets.json`, `wdi_series.json`, `banking_releases.json`, `nso_releases.json` và `report_extraction.json`.

### Các thành phần Phase 1

| Nhóm | File tạo hoặc chỉnh sửa |
| --- | --- |
| Dataset | [macro_observations.csv](../data/processed/macro_observations.csv), [macro_coverage.csv](../data/processed/macro_coverage.csv) |
| Thu thập và chuẩn hóa | [macro_collector.py](../src/data_collection/macro_collector.py), [macro_http.py](../src/data_collection/macro_http.py), [wdi.py](../src/data_collection/wdi.py), [nso.py](../src/data_collection/nso.py), [official.py](../src/data_collection/official.py), [sbv_assets.py](../src/data_collection/sbv_assets.py) |
| Danh mục và sổ đối chiếu | [wdi_series.json](../data/metadata/wdi_series.json), [nso_series.json](../data/metadata/nso_series.json), [nso_reviewed_facts.csv](../data/metadata/nso_reviewed_facts.csv), [official_sources.json](../data/metadata/official_sources.json), [sbv_assets.json](../data/metadata/sbv_assets.json) |
| Benchmark và kiểm thử | [bank_benchmarks.py](../src/preprocessing/bank_benchmarks.py), [test_bank_benchmarks.py](../tests/test_bank_benchmarks.py), [test_macro_pipeline.py](../tests/test_macro_pipeline.py) |
| Tài liệu | [data_dictionary.md](../data/metadata/data_dictionary.md), [bank_benchmarks.md](bank_benchmarks.md), [data_sources.md](data_sources.md) |
| Khởi tạo package Python | Ba file rỗng ban đầu chứa BOM UTF-16 gây lỗi import. Đã chuẩn hóa [src/__init__.py](../src/__init__.py), [data_collection/__init__.py](../src/data_collection/__init__.py) và [preprocessing/__init__.py](../src/preprocessing/__init__.py). |
