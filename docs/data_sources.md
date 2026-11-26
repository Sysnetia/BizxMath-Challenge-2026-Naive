# Chạy và tích hợp dữ liệu vĩ mô, ngân hàng

Từ thư mục gốc của repository, dùng Python 3.10 trở lên. Pipeline và các kiểm thử dùng thư viện chuẩn, không cần tài khoản hoặc API key.

| Lệnh | Tác dụng |
| --- | --- |
| `python -m src.data_collection.macro_collector backfill` | Kiểm tra lại toàn bộ khoảng từ 2015 đến năm hiện tại, lưu các phản hồi API được phép và xuất dataset. |
| `python -m src.data_collection.macro_collector update` | Rà soát năm hiện tại và hai năm trước. Sau 30 ngày kể từ lần rà soát toàn bộ của từng chuỗi, lệnh tự kiểm tra lại lịch sử. Sổ đối chiếu trong repo được đọc lại toàn bộ mỗi lần chạy. |
| `python -m src.data_collection.macro_collector daily` | Chạy cập nhật ngay rồi lặp lúc **08:00 giờ Việt Nam** khi tiến trình và máy đang hoạt động. Dừng bằng Ctrl+C. Có thể dùng Windows Task Scheduler gọi riêng lệnh `update` nếu cần khởi động cùng máy. |
| `python -m unittest discover -s tests -v` | Kiểm thử bộ đọc nguồn, cập nhật, tính toàn vẹn, file platform và phương pháp benchmark. Backfill trước để chạy cả phép so sánh với bản raw trên máy. |

Nếu checkout không có `data/raw/macro/objects/`, test `test_published_world_bank_values_match_raw_observations` tự skip vì không thể đối chiếu raw. Chạy backfill sẽ tải lại phản hồi API hiện tại và cho phép chạy phép đối chiếu đó.

Dùng `--data-dir THU_MUC` sau tên chế độ để chạy vào kho riêng. Mã thoát 0 biểu thị các chuỗi hoạt động đã xử lý thành công. Nếu một lần lấy dữ liệu lỗi, log ghi mã chuỗi và lỗi, lệnh trả 1 sau khi xử lý các chuỗi còn lại. Chạy lại `update` để thử lại. Hai tiến trình cùng ghi một kho sẽ bị chặn bởi khóa hệ điều hành.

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

| Nhóm | File tạo hoặc chỉnh sửa |
| --- | --- |
| Dataset | [macro_observations.csv](../data/processed/macro_observations.csv), [macro_coverage.csv](../data/processed/macro_coverage.csv) |
| Thu thập và chuẩn hóa | [macro_collector.py](../src/data_collection/macro_collector.py), [macro_http.py](../src/data_collection/macro_http.py), [wdi.py](../src/data_collection/wdi.py), [nso.py](../src/data_collection/nso.py), [official.py](../src/data_collection/official.py), [sbv_assets.py](../src/data_collection/sbv_assets.py) |
| Danh mục và sổ đối chiếu | [wdi_series.json](../data/metadata/wdi_series.json), [nso_series.json](../data/metadata/nso_series.json), [nso_reviewed_facts.csv](../data/metadata/nso_reviewed_facts.csv), [official_sources.json](../data/metadata/official_sources.json), [sbv_assets.json](../data/metadata/sbv_assets.json) |
| Benchmark và kiểm thử | [bank_benchmarks.py](../src/preprocessing/bank_benchmarks.py), [test_bank_benchmarks.py](../tests/test_bank_benchmarks.py), [test_macro_pipeline.py](../tests/test_macro_pipeline.py) |
| Tài liệu | [data_dictionary.md](../data/metadata/data_dictionary.md), [bank_benchmarks.md](bank_benchmarks.md), [data_sources.md](data_sources.md) |
| Khởi tạo package Python | Ba file rỗng ban đầu chứa BOM UTF-16 gây lỗi import. Đã chuẩn hóa [src/__init__.py](../src/__init__.py), [data_collection/__init__.py](../src/data_collection/__init__.py) và [preprocessing/__init__.py](../src/preprocessing/__init__.py). |
