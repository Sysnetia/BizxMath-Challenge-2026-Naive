# BIZMATH · Bàn giao dữ liệu vĩ mô và ngành ngân hàng


Kho nghiên cứu nội bộ Azure đã nhận 404.273 giá trị tài chính, 170 benchmark, 42.694 quan sát NHNN và đủ 594 tham chiếu PDF/OCR. Số liệu công khai tiếp tục được quản lý theo phạm vi phát hành của từng nguồn. [Nghiệm thu migration, khôi phục và giao diện](docs/FINAL_ACCEPTANCE_REPORT.md) · [Mở Research Workspace](docs/design/WORKSPACE.md)

## Bản bàn giao hiện hành ngày 04/12/2026

Release `a3e765a3` phục vụ 5.230 quan sát thuộc 36 chuỗi, trong đó có 5.054 quan sát MVP và 176 supporting. Năm trang public đã sẵn sàng cho UI/UX. Phần bên dưới lưu kết quả nghiệm thu theo các mốc trước. Trạng thái writer PostgreSQL, Drive, quyền tài chính và bằng chứng mới nhất được duy trì ở một nơi. [Nghiệm thu V7](docs/FINAL_ACCEPTANCE_REPORT.md) · [Sổ nghiệm thu](docs/COMPLETION_LEDGER.json) · [Hướng dẫn UI/UX](docs/DESIGN_HANDOVER.md)

## Nghiệm thu pipeline ngày 03/12/2026

Platform đọc được **5.053 quan sát MVP thuộc 18 chuỗi** và **176 quan sát supporting thuộc 18 chuỗi** ở cả local và bản restore từ Azure. Tổng cộng 5.229 quan sát đã kiểm định, gồm 5.180 từ API hoặc phép tính có đầu vào API và 49 từ PDF. So với 30/11, chuỗi tỷ giá chéo Norges bổ sung ba ngày đến 02/12. Năm chuỗi niên giám với 18 quan sát chuyển sang supporting khi lịch thu thập ấn bản mới đã dừng. **7/17 P0** đạt tần suất trong MVP. Ba fallback năm về cho vay và tín dụng còn ở lớp lịch sử. Kho riêng NHNN giữ 59 chuỗi và 42.694 quan sát thuộc tám bộ đã chọn. Bộ 22 đã ngừng thu thập, có 11 giá trị lưu riêng ngoài tổng này.

| Nghiệm thu | Dữ liệu, cách chạy và kết quả |
|---|---|
| A · Từ input đến release | Entrypoint `src.pipeline rebuild` tái tạo 5.229 quan sát từ bản gốc local. Phát hiện và sửa lỗi ngày chốt khi replay fixing mới. Các giai đoạn độc lập dùng journal, manifest bất biến và checksum trước khi chuyển con trỏ đọc. |
| B · Chạy lại | Run `3724fb35e2d049a6a971bfbde737a16b` dùng 0/80 request. Macro và workbook giữ SHA, tái tính 0 bank-year và 0 phiên giá. Không phát sinh bản ghi trùng. |
| C/E · Kỳ mới và revision | Replay 6 ấn bản WDI thực từ 12/2024 đến 11/2026. Từ 04→07/2026 có 9 quan sát mới, 15 điều chỉnh. Từ 07→11/2026 có 12 điều chỉnh. Lặp ấn bản cuối có 0 thay đổi. Trên dữ liệu thị trường thật, giữ riêng một phiên VCB rồi bổ sung lại phiên và giá giao dịch đã xác minh. Chỉ nhánh định giá liên quan và đầu ra phụ thuộc được làm mới. |
| D · Khôi phục | Đã resume sau lỗi replay tỷ giá. Kiểm thử lỗi timeout, HTTP 429, hạn mức dùng chung, dữ liệu trùng và object hỏng bằng lỗi mô phỏng. Snapshot trước đó vẫn đọc được. |
| F · Chuyển và restore Azure | Đã gửi **11 object mới và 1 manifest, 5.162.211 byte**. Khôi phục vào thư mục trống bằng 11 object tải từ Azure (5.138.215 byte) và 106 object local đã kiểm. Đối chiếu **117/117 SHA-256**. Chạy lại plan/push với trần 0 byte có 0 byte cần chuyển. 206 bản gốc NHNN và kho tài chính riêng nằm ngoài snapshot. |
| G · Windows Scheduler | Tác vụ `BIZMATH-Macro-Update` giữ khung 22:15 ICT. Action mới được kích hoạt thật lúc **11:16:14 ngày 03/12**, exit 0, run `14cbc8b2e509402089bcec6ae2606482`. Để kiểm thử trên pin, lượt demand trigger này dùng cờ bỏ qua điều kiện nguồn điện một lần. Thiết lập định kỳ được giữ nguyên. Lượt 22:15 ngày 02/12 chạy action cũ. Tại thời điểm nghiệm thu buổi sáng, lượt theo đồng hồ đầu tiên của action mới còn ở phía trước. |

Bản local có manifest `48b98a0d23729b5b2cc46e1bb4594c725ba01a6f5ed914279bc61799a710820a`. Snapshot Azure `9ad4b472202b688c986d4d336a88f954dd20da7c635ed795f8e70f7ac6b75151` có tổng 99.402.347 byte gồm manifest. Azure for Students đang hoạt động, spending limit bật. [Biên nhận Azure](data/metadata/azure_publication.json)

Bộ kiểm thử đã chạy bằng `python -m unittest discover -s tests -v`. Với raw, các ledger riêng và gói bàn giao thật, **113 đạt, 0 lỗi, 0 bỏ qua**. Trên checkout chỉ có dữ liệu phân phối, **102 đạt, 0 lỗi, 11 bỏ qua** vì thiếu đầu vào riêng. Kiểm thử HTTP dùng phản hồi mô phỏng cho lỗi và quota; replay WDI và phiên VCB dùng dữ liệu nguồn thật. Đồng bộ Azure, restore và Windows trigger được chạy trực tiếp. [Các bài kiểm thử](tests)

### BCTC, ABB và định giá

Đã đọc đúng 10 file từ gói bàn giao `Demo-1` tại commit `e44696968bbcc27cca49f450819db4fc6d375708`. Pipeline kiểm 27 mã, 297 bank-year, 31 correction và truy nguyên được 371 phép tính từ thành phần có định vị nguồn, trong đó ABB có 14 phép tính thuộc 11 năm. Dùng cùng validator cho 26 ngân hàng còn lại. Hàng chờ toàn mẫu có 118 trường thiếu định vị tài liệu trực tiếp, 12 sai lệch quan hệ lợi nhuận trước dự phòng và 62 phiên có vấn đề OHLC. Những trường và phiên bị giữ lại có lý do theo mã và kỳ.

Kho tài chính local có **59.924 phiên**, trong đó 1.476 phiên ABB, và bảng screener 27 mã đến 01/12/2026. Hai trung vị P/E và P/B dùng 7 mã đủ điều kiện mỗi chỉ số. Đây là số liệu nghiên cứu thuộc mẫu cổ phiếu. Chín benchmark tài chính theo hợp đồng của nhóm vẫn chờ CSV có công thức, phạm vi, tử số/mẫu số, provenance và quyền dùng. [Hợp đồng bàn giao](docs/bank_benchmarks.md)

### Phạm vi tự động hóa còn chờ

- **Đã vận hành** cho cập nhật vĩ mô theo lịch, kiểm định, phát hành local, Excel có bộ lọc 165 × 93 và đồng bộ Azure theo manifest được duyệt. Gói bàn giao tài chính được kiểm theo commit; phiên bản bộ tính thay đổi cần review SHA trước khi thực thi.
- **Drive** đã có thư mục được chia sẻ. Danh tính chạy lịch còn thiếu OAuth ADC có scope đọc Drive. Lượt scheduler ghi `BLOCKED`, số binary Drive đã tải là 0. Khi có ADC, connector tiếp tục theo phân trang, phiên bản, hash và ngân sách. Receipt theo file cho phép nối bản PDF/OCR đã tải vào hàng chờ BCTC. [Thiết lập cho tài khoản chạy tác vụ](docs/drive_scheduler.md)
- **BCTC mới, corporate actions, giá thị trường và NHNN nghiên cứu** chờ quyền khai thác định kỳ và bằng chứng theo nguồn. Workbook và bảng giá bàn giao phục vụ cập nhật nghiên cứu local. Còn thiếu nguồn báo cáo chính thức có thể tự theo dõi đã được duyệt cho đủ 27 mã. Mức tự động hóa đầu cuối hiện là **PARTIAL**.
- Nhật ký kiểm thử, quota và trigger nằm trong `data/raw/pipeline/runs/` và `data/raw/pipeline/scheduler/` trên máy vận hành. Mã nguồn, bộ kiểm thử và CSV bàn giao thuộc working tree. [Hướng dẫn chạy và phục hồi](docs/pipeline.md) · [Source Registry](data/metadata/source_review.json)

## Phạm vi cuối cùng và 17 mục tiêu P0

Trong bảng, mỗi ô ghi kỳ đầu, kỳ cuối và số quan sát từ 01/01/2015. Dấu — nghĩa là chưa có quan sát ở lớp đó. Với lãi suất, một kỳ có thể có nhiều giá trị theo nhóm ngân hàng, kỳ hạn hoặc cận. Thống kê toàn bộ production ở đầu tài liệu giữ cả dữ liệu hợp lệ trước 2015.

| P0 | Tần suất mục tiêu | MVP từ 2015 | Nghiên cứu NHNN | Trạng thái và định nghĩa |
|---|---|---|---|---|
| 1. Tỷ giá USD/VND | D | 2021-01-04 → 2026-12-02 · 1.492 | 2020-01-02 → 2026-11-28 · 1.634 | ACTIVE. MVP là tỷ giá chéo Norges. JSON 1 là tỷ giá trung tâm. |
| 2. Lãi suất liên ngân hàng qua đêm | D | — | 2015-01-05 → 2026-11-26 · 2.943 | Nghiên cứu local. JSON 404. Trường lãi suất chưa ghi đồng tiền. |
| 3. Lãi suất tái cấp vốn | event | — | 2017-07-10 → 2023-06-19 · 10 | Nghiên cứu local. JSON 403. Ngày hiệu lực theo quyết định. |
| 4. Lãi suất huy động | M | — | 2024-10 → 2026-05 · 168 | Nghiên cứu local. PDF 23. Mức đơn và các cận theo kỳ hạn, nhóm ngân hàng. |
| 5. Lãi suất cho vay | M | — (supporting năm 2024–2025, 6) | 2024-10 → 2026-05 · 34 | Fallback năm. PDF 23. Các cận của khoản vay giữ riêng. |
| 6. Dư nợ tín dụng | M/Q | — (supporting năm 2020–2025, 6) | 2025-01 → 2026-08 · 14 | Fallback năm. JSON 382. Số dư khác nhau của cùng kỳ vào hàng chờ. |
| 7. Tăng trưởng tín dụng YoY | M/Q | — (supporting năm 2020–2025, 6) | 2026-03 → 2026-05 · 2 | Fallback năm. Python ghép số dư cùng định nghĩa cách đúng 12 tháng. |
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

**7/17** mục tiêu có chuỗi MVP đúng tần suất đã thống nhất, **3/17** có fallback năm lưu ở supporting. NPL được tính theo chuẩn P0 quý/năm. GDP và CPI trễ kỳ có nhãn DELAYED. [Inventory Excel](data/metadata/indicator_inventory.xlsx) · [Coverage theo từng định nghĩa](data/metadata/historical_coverage.csv) · [Freshness](data/metadata/series_freshness.csv)

## Checkpoint lịch sử ngày 30/11/2026

Số liệu, kết quả test, SHA Git và Azure trong các mục bên dưới ghi nhận đợt bàn giao 30/11. Mục ngày 03/12 ở đầu tài liệu có số liệu vận hành mới nhất. [Commit bàn giao 30/11](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/commit/79a2869dab46489ff572d608fb3d5cd72c73d461)

### Tám bộ NHNN và độ phủ quan sát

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
