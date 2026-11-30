# BIZMATH · Bàn giao dữ liệu vĩ mô và ngành ngân hàng

Nghiệm thu ngày 30/11/2026. Production có **36 chuỗi, 5.226 quan sát**. MVP có **23 chuỗi, 5.068 quan sát**. Supporting có **13 chuỗi, 158 quan sát**. Hai tập rời nhau theo khóa mã–kỳ. Kho nghiên cứu riêng có **59 chuỗi, 42.694 quan sát** thuộc tám bộ NHNN.

Bản phát hành code, datasets, biên nhận Azure và kết quả nghiệm thu trên nhánh `Demo-1`. [Commit 79a2869dab46489ff572d608fb3d5cd72c73d461](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/commit/79a2869dab46489ff572d608fb3d5cd72c73d461)

## Phạm vi cuối cùng và 17 mục tiêu P0

Trong bảng, mỗi ô ghi kỳ đầu, kỳ cuối và số quan sát từ 01/01/2015. Dấu — nghĩa là chưa có quan sát ở lớp đó. Với lãi suất, một kỳ có thể có nhiều giá trị theo nhóm ngân hàng, kỳ hạn hoặc cận. Thống kê toàn bộ production ở đầu tài liệu giữ cả dữ liệu hợp lệ trước 2015.

| P0 | Tần suất mục tiêu | MVP từ 2015 | Nghiên cứu NHNN | Trạng thái và định nghĩa |
|---|---|---|---|---|
| 1. Tỷ giá USD/VND | D | 2021-01-04 → 2026-11-27 · 1.489 | 2020-01-02 → 2026-11-28 · 1.634 | ACTIVE. MVP là tỷ giá chéo Norges. JSON 1 là tỷ giá trung tâm. |
| 2. Lãi suất liên ngân hàng qua đêm | D | — | 2015-01-05 → 2026-11-26 · 2.943 | Nghiên cứu local. JSON 404. Trường lãi suất chưa ghi đồng tiền. |
| 3. Lãi suất tái cấp vốn | event | — | 2017-07-10 → 2023-06-19 · 10 | Nghiên cứu local. JSON 403. Ngày hiệu lực theo quyết định. |
| 4. Lãi suất huy động | M | — | 2024-10 → 2026-05 · 168 | Nghiên cứu local. PDF 23. Mức đơn và các cận theo kỳ hạn, nhóm ngân hàng. |
| 5. Lãi suất cho vay | M | 2024 → 2025 · 6 | 2024-10 → 2026-05 · 34 | Fallback năm. PDF 23. Các cận của khoản vay giữ riêng. |
| 6. Dư nợ tín dụng | M/Q | 2020 → 2025 · 6 | 2025-01 → 2026-08 · 14 | Fallback năm. JSON 382. Số dư khác nhau của cùng kỳ vào hàng chờ. |
| 7. Tăng trưởng tín dụng YoY | M/Q | 2020 → 2025 · 6 | 2026-03 → 2026-05 · 2 | Fallback năm. Python ghép số dư cùng định nghĩa cách đúng 12 tháng. |
| 8. Tăng trưởng tín dụng YTD | M/Q | — | 2025-01 → 2026-08 · 18 | Nghiên cứu local. JSON 382. Trường YTD so với cuối năm trước. |
| 9. Tiền gửi dân cư | M/Q | — | 2025-01 → 2026-08 · 18 | Nghiên cứu local. JSON 354. Tách phương pháp tại 10/2025. |
| 10. Tiền gửi tổ chức kinh tế | M/Q | — | 2025-01 → 2026-08 · 18 | Nghiên cứu local. JSON 354. Tách dân cư và tổ chức. |
| 11. Tổng phương tiện thanh toán M2 | M | — | 2025-01 → 2026-08 · 18 | Nghiên cứu local. JSON 353. Tách phương pháp tại 10/2025. |
| 12. CPI | M | 2015-01 → 2026-07 · 139 | — | DELAYED. GEM. Chỉ số chưa điều chỉnh mùa vụ. |
| 13. CPI MoM | M | 2015-01 → 2026-07 · 139 | — | DELAYED. Python tính từ hai kỳ CPI GEM liền nhau. |
| 14. CPI YoY | M | 2015-01 → 2026-07 · 139 | — | DELAYED. Python tính từ CPI GEM cùng tháng năm trước. |
| 15. GDP thực | Q | 2015-Q1 → 2026-Q2 · 46 | — | DELAYED. GEM. Giá cố định, điều chỉnh mùa vụ. |
| 16. Tăng trưởng GDP thực | Q | 2015-Q1 → 2026-Q2 · 46 | — | DELAYED. Python tính từ GDP thực GEM cùng quý năm trước. |
| 17. NPL | Q/A | 2015 → 2024 · 10 | 2025-Q2 → 2026-Q2 · 5 | DELAYED. MVP theo IMF FSI/WDI năm. JSON 363 theo quý, mẫu số và thang đo chờ xác minh. |

**7/17** mục tiêu có chuỗi MVP đúng tần suất đã thống nhất, thêm **3/17** có fallback năm. NPL được tính theo chuẩn P0 quý/năm. GDP và CPI trễ kỳ có nhãn DELAYED. [Inventory Excel](data/metadata/indicator_inventory.xlsx) · [Coverage theo từng định nghĩa](data/metadata/historical_coverage.csv) · [Freshness](data/metadata/series_freshness.csv)

## Tám bộ NHNN và độ phủ quan sát

Trong đợt backfill trước release, so với checkpoint 8.836 quan sát và 58 bản gốc đã ghi nhận **148 lượt tải**, thêm **147 bản gốc phân biệt SHA-256** và tăng ròng **33.858 quan sát** sau kiểm định. Số quan sát đếm theo mã chuỗi và kỳ, gồm cả những trường còn chờ xác minh ngữ nghĩa tại lớp nghiên cứu.

| Bộ | Tần suất | Lượt tải mới | Bản gốc SHA hiện có | Quan sát, kỳ đầu → cuối | Số kỳ phân biệt | Kiểm định |
|---|---|---:|---:|---|---:|---|
| 1 · Tỷ giá trung tâm | ngày | 0 | 10 | 2020-01-02 → 2026-11-28 · 1.634 | 1.634 | Hai phiên bản có thể cho giá trị khác nhau. 2 khóa xung đột. |
| 404 · Liên ngân hàng | ngày | 148 | 156 | 2015-01-05 → 2026-11-26 · 40.696 | 2.951 | Đã chia các file đạt 1.000 dòng bằng bộ lọc ngày công khai. 9 khóa xung đột. |
| 403 · Lãi suất điều hành | sự kiện | 0 | 6 | 2017-07-10 → 2023-06-19 · 21 | 11 | Thiếu lịch sự kiện đầy đủ để tính số ngày vắng. |
| 382 · Tín dụng | tháng | 0 | 7 | 2025-01 → 2026-08 · 34 | 18 | Kỳ dữ liệu trong tiêu đề có thể khác ngày ghi. 7 khóa xung đột. |
| 354 · Tiền gửi | tháng | 0 | 3 | 2025-01 → 2026-08 · 68 | 18 | Thiếu giá trị tại nguồn và có mốc thay đổi phân tổ. |
| 353 · M2 | tháng | 0 | 3 | 2025-01 → 2026-08 · 34 | 18 | Thiếu giá trị tại nguồn và có mốc thay đổi phương pháp. |
| 363 · Nợ xấu | quý | 0 | 3 | 2025-Q2 → 2026-Q2 · 5 | 5 | Một số trường có thể để trống trong bản gốc. |
| 23 · Lãi suất khách hàng | tháng | 0 | 17 | 2024-10 → 2026-05 · 202 | 17 | 21 mục PDF tháng khớp trên 74 mục hiển thị. |

**Bộ 404.** 55.396 dòng cộng trên các biên nhận, gồm các cửa sổ chồng lấn. 11 biên nhận đạt 1.000 dòng. File năm 2019 bắt đầu từ 20/09, trong khi khoảng tháng 08/2019 trả 308 dòng qua cùng bộ lọc. Trạng thái cuối `QUERY_WINDOWS_COMPLETED` cho khoảng 2015-01-01 → 2026-11-30. Số ngày đơn còn chạm trần: 0. Số kỳ thiếu của chuỗi ngày và sự kiện còn chưa xác định do chưa có lịch quan sát đầy đủ. [Độ phủ và các cửa sổ truy vấn](data/metadata/sbv_research_coverage.csv)

Cổng trả thông báo không có file cho cửa sổ riêng ngày 30/11 của sáu bộ JSON còn lại. Với bộ 23, cả 21 mục PDF phù hợp đều đã có bản gốc khớp SHA-256. 53 mục còn lại gồm 50 TXT, 2 DOC và 1 DOCX.

**Quyền và chất lượng.** Chủ dự án duyệt tải lịch sử để nghiên cứu local. Quyền của nhà cung cấp đối với tải định kỳ, cloud và sử dụng thương mại vẫn cần được xác lập theo bộ. Không có chuỗi NHNN mới được phát hành trong lượt này. CSV riêng có 245 dòng tái lập và 42.449 dòng gắn cờ ngữ nghĩa. Khóa có hai giá trị xung đột đã được cách ly. Ô nguồn để trống được giữ là thiếu. Phép tính YoY giữ bằng chứng hai kỳ. Tệp PDF lưu vị trí trang, nhóm, kỳ hạn và cận lãi suất. Kho đã lưu riêng xác nhận của cổng khi một cửa sổ không có tệp. [Registry và quyền](data/metadata/source_review.json) · [Độ phủ NHNN](data/metadata/sbv_research_coverage.csv)

### Nguyên nhân rà soát dữ liệu nghiên cứu

| Phạm vi | Số quan sát | Điều kiện cần làm rõ |
|---|---:|---|
| Lãi suất liên ngân hàng | 20.350 | Bộ 404 ghi bảy kỳ hạn. Trường lãi suất thiếu đồng tiền và quy tắc ưu tiên phiên bản. |
| Doanh số liên ngân hàng | 20.346 | Đơn vị tỷ đồng đã xác định. Chưa có quy tắc ưu tiên phiên bản. |
| Tỷ giá trung tâm | 1.634 | Ý nghĩa trạng thái và phiên bản. |
| Tiền gửi | 68 | Trạng thái và mốc thay đổi phân tổ 10/2025. |
| M2 | 34 | Trạng thái và thay đổi phương pháp 10/2025. |
| Tín dụng | 12 | Ghi chú có thể thay đổi phạm vi. Bảy khóa có giá trị xung đột được cách ly riêng. |
| NPL | 5 | Mẫu số và thang đo của NHNN còn thiếu bằng chứng. |

Tổng 42.449 dòng mang cờ ngữ nghĩa và 245 dòng đã kiểm tái lập. CSV nghiên cứu local có cột `review_reasons` ghi tất cả nguyên nhân áp dụng. Giá trị kinh tế và provenance giữ nguyên sau tối ưu.

## Benchmark ngành và tự động cập nhật

Engine nhận dữ liệu 27 ngân hàng, tính trung bình, trung vị và số liệu gia quyền khi có mẫu số tương thích. Các kết quả mang cỡ mẫu, kỳ, phạm vi báo cáo và nguồn gốc. **DEFERRED — WAITING FOR INPUT.** Cả **9/9** chỉ tiêu NIM, CASA, NPL, ROA, ROE, CIR, CAR, tăng trưởng tín dụng và tăng trưởng tiền gửi đều đang chờ đầu vào thật. Số benchmark công bố là **0**. Tấn và Quỳnh cần bàn giao CSV có mã ngân hàng, mã chỉ tiêu, kỳ, định nghĩa, phạm vi hợp nhất/riêng lẻ, giá trị %, nguồn và quyền. Muốn tính gia quyền cần thêm đúng loại mẫu số và số tiền. [Hợp đồng và lệnh chạy](docs/bank_benchmarks.md)

Windows Task Scheduler đã tự kích hoạt lịch thử lúc 03:36:32 ngày 30/11/2026, trả mã 0. Hiện chỉ còn lịch hằng ngày 22:15 ICT. Trong lượt không đến hạn, 22 chuỗi API và 15 dòng theo dõi PDF ghi NOT_DUE. Lịch sử kết quả tải gần nhất được lưu riêng. Nhật ký Operational đang tắt nên chưa xác nhận một lượt tự chạy đúng 22:15. Máy local phải hoạt động. NHNN chưa bật thu thập định kỳ.

## Dung lượng và tính toàn vẹn

Số đo trên working tree vận hành lúc bắt đầu và kết thúc cleanup ngày 30/11, trước khi xuất tài liệu phát hành. Thư mục Git được loại khỏi phép đo. Số byte cấp phát tính theo ổ đĩa thực tế.

| Phép đo | Trước | Sau |
|---|---:|---:|
| Đường dẫn tệp | 1.088 | 1.056 |
| Tổng byte theo đường dẫn | 448.169.640 | 447.776.473 |
| Số tệp vật lý phân biệt | 911 | 843 |
| Byte của các tệp vật lý phân biệt | 257.971.466 | 252.867.029 |
| Nội dung SHA-256 phân biệt | 846 | 814 |
| Tổng byte theo SHA-256 phân biệt | 253.051.508 | 252.658.341 |

Đã giải phóng **5.243.384 byte cấp phát**. Trong đó 459.256 byte đến từ 32 tệp bytecode đã xóa và 4.784.128 byte từ việc hợp nhất 36 bản cache chuyển đổi trùng nội dung. Đối chiếu 991/991 đường dẫn dữ liệu cho cùng SHA-256. Kho riêng vẫn giữ bản gốc, các phiên bản và bằng chứng replay. Git lưu byte của các bảng phát hành với quy tắc giữ nguyên SHA khi checkout trên Windows hoặc Linux.

Bản tích hợp đọc được dữ liệu khi thiếu kho lưu trữ riêng. Kiểm thử lỗi Azure chạy trong thư mục tạm để bảo toàn các bảng bàn giao. Windows restore đặt tệp đã kiểm định vào đích bằng đổi tên nguyên tử. Các dependency phục vụ vận hành đều được giữ lại.

## Azure và bàn giao platform

Snapshot **`0fedcf8a4617536ec491b585d3ec8acd009a1196263d932395e9ee06089edbaa`** có 114 object và manifest, tổng **99.363.077 byte**. Đã chuyển 6 object metadata mới, 373.176 byte, cùng manifest 23.366 byte. Tổng upload **396.542 byte** trong hạn mức 64 MiB. Bốn container private, Azure for Students, spending limit đang bật. Danh sách đủ quyền đã loại 206 bản gốc NHNN nghiên cứu, kể cả PDF 22 lưu lịch sử. [Biên nhận Azure](data/metadata/azure_publication.json)

Restore vào thư mục trống đã tải 6 object thay đổi từ Azure, tái sử dụng 108 object có SHA khớp từ bản restore trước, kiểm **114/114 SHA-256** và đọc đủ **5.068** dòng MVP cùng **158** dòng supporting bằng interface platform. Lập lại kế hoạch sau khi ghi biên nhận cho cùng snapshot và **0 byte** cần chuyển. [Hướng dẫn restore và truy vấn](docs/data_sources.md#đọc-dữ-liệu-trên-platform)

Với đơn giá đã dùng để duyệt delta, 396.542 byte bổ sung ước tính dưới 0,00001 USD/tháng tiền lưu trữ. Lượt kiểm tra billing thấy 25 dòng của storage account, tổng 0,00014724 USD đến ngày sử dụng 29/11. Chi phí thực tế riêng cho lượt đồng bộ 30/11 đang chờ Azure hạch toán.

## Kiểm thử và tái lập

| Môi trường và phép kiểm | Kết quả |
|---|---|
| Worktree Demo-1 với dữ liệu được phép đưa lên Git | 89 đạt, 0 lỗi, 9 bỏ qua. Tám kiểm thử cần kho lưu trữ riêng và một kiểm thử cần raw World Bank. |
| Cùng bộ kiểm thử với bản gốc và kho lưu trữ trên máy vận hành | 98 đạt, 0 lỗi, 0 bỏ qua. |
| Replay offline từ bằng chứng API và PDF | 5.177 quan sát API và dẫn xuất, 49 quan sát PDF. Tổng 5.226 ở 36 chuỗi. |
| Inventory CSV và Excel | 165 dòng dữ liệu, 93 cột, đối chiếu từng ô, có bộ lọc. |
| Giao diện tích hợp Demo-1 | Trang chính, cấu hình 27 mã, bốn tài nguyên tĩnh và nhật ký trả HTTP 200. |

Bảng nghiên cứu hiện tại có SHA-256 `a0b2edf181a68e30495e40be1089e1d7c3d97175a7011d1a980279e636b5da55`. Bản phát hành cung cấp số lượng, độ phủ và nguyên nhân giữ lại theo bộ. Các giá trị NHNN nghiên cứu và bản gốc nằm trong kho riêng. [Inventory CSV](data/metadata/indicator_inventory.csv) · [Data dictionary](data/metadata/data_dictionary.md) · [Bằng chứng về nguồn](data/metadata/source_review.json)

Lệnh sau tái lập từ bằng chứng local và kiểm phần bàn giao. Hướng dẫn xuất Excel và khôi phục theo mã snapshot có trong [tài liệu vận hành](docs/data_sources.md).

```powershell
python -m src.data_collection.sbv_ledger
python -m src.data_collection.sbv_coverage
python -m src.data_collection.indicator_inventory
python -m src.data_collection.verify_production
python -m unittest discover -s tests -v
```

| Hạng mục | Trạng thái | Điều kiện tiếp theo |
|---|---|---|
| Vĩ mô và xử lý NHNN local | Đã chạy và bàn giao ở tần suất gốc trong phạm vi nguồn trả | Kiểm tra thêm các kỳ phát hành tương lai khi có quyền vận hành định kỳ. |
| Phát hành NHNN | Chờ quyền và một số định nghĩa | Làm rõ quyền tải định kỳ/hiển thị/cloud, mã trạng thái, tiền tệ 404 và thang đo NPL theo từng trường. |
| Benchmark mẫu 27 ngân hàng | Engine và hợp đồng sẵn sàng | Nhận tệp dữ liệu chuẩn hóa thực tế từ Tấn, Quỳnh. |
| Scheduler local | Đã chạy qua Windows Task Scheduler | Máy và môi trường Python phải hoạt động vào giờ chạy. |
| Azure và platform | Snapshot production đã nghiệm thu | Đợt incremental đã restore và đối chiếu 114 SHA. Dùng biên nhận để chọn đúng snapshot. |
