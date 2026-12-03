# BIZMATH

Thành viên đã được phân quyền mở [BIZMATH-Research.bat](BIZMATH-Research.bat) trên máy vận hành để truy vấn PostgreSQL và mở PDF/OCR từ Azure Blob private. [Hướng dẫn Designer](docs/design/WORKSPACE.md) · [Số liệu đối chiếu trên Azure](docs/database/private_migration.json)

## Mở BIZMATH V7

Trên Windows có Python 3.12, mở **BIZMATH.bat**. Trên máy mới, ứng dụng dựng SQLite từ dữ liệu công khai đã phát hành và mở trình duyệt. Nếu Python thiếu thư viện, lần đầu cần mạng hoặc kho gói Python đã cấu hình để cài `requirements-platform.txt` vào `.venv` trong checkout. Các lần mở sau dùng môi trường đã cài. Trên máy vận hành có reader đã cấu hình, cùng lệnh mở bản công khai từ Azure PostgreSQL.

Người vận hành xuất bản public bằng `python -m scripts.export_designer_workspace --revision origin/main --destination <thu-muc-moi-ngoai-Git>` để Designer chỉ nhận các tệp đủ quyền. Trong thư mục được giao trên máy riêng, Designer chạy `.\BIZMATH.bat --design` để mở năm trang với release public và mã frontend của checkout đang chỉnh sửa. Trên máy nghiên cứu đã cấp quyền, chạy `.\BIZMATH.bat --design --mode research` để xem gói tài chính nội bộ bằng tài khoản nhóm. Mỗi workspace có cổng loopback riêng. [Bàn giao cho Design](docs/DESIGN_HANDOVER.md)

Để chọn bản offline ngay cả trên máy có reader Azure, chạy `.\BIZMATH.bat --database offline`. Muốn dừng ứng dụng, chạy `.\scripts\platform.ps1 stop`. Với tài khoản nhóm đã đăng ký, dùng lệnh sau để mở dữ liệu nghiên cứu trên máy được phép lưu gói bàn giao.

```powershell
.\scripts\platform.ps1 start --mode research
```

Azure PostgreSQL lưu 5.230 quan sát kinh tế, 36 chuỗi, 27 mã ngân hàng và 118 tham chiếu báo cáo. Màn hình nội bộ đọc các bảng tài chính riêng sau đăng nhập. Lịch Windows 22:15 ICT vẫn phụ trách cập nhật trên máy vận hành. GitHub Actions đã kiểm tra snapshot Azure và ghi staging tỷ giá qua hai danh tính OIDC riêng. [Tiến độ và bằng chứng theo hạng mục](docs/COMPLETION_LEDGER.json). [Hướng dẫn vận hành](docs/HANDOVER.md) · [Ma trận dữ liệu](docs/DATA_INTEGRATION_MATRIX.md) · [Nghiệm thu và giới hạn](docs/FINAL_ACCEPTANCE_REPORT.md) · [Sơ đồ PostgreSQL](docs/DATABASE_ERD.md)


**Nền tảng dữ liệu kinh tế và tài chính Việt Nam**

BIZMATH tập hợp dữ liệu kinh tế vĩ mô, dữ liệu ngành, báo cáo tài chính và dữ liệu thị trường chứng khoán để hỗ trợ nhà đầu tư cá nhân và nhà nghiên cứu tra cứu, so sánh và phân tích trên cùng một nền tảng.

Dự án được phát triển bởi Team Economics trong khuôn khổ BizxMath Challenge 2026, với định hướng mở rộng thành sản phẩm dữ liệu đa ngành. MVP hướng đến 27 mã ngân hàng. Đợt thu thập mới bắt đầu từ 01/01/2015 hoặc kỳ công bố đầu tiên sau mốc này, đến kỳ mới nhất theo tần suất gốc. Dữ liệu trước 2015 đã kiểm định được bảo toàn. [Độ phủ từng chỉ tiêu](data/metadata/historical_coverage.csv)

> **Trạng thái MVP.** Module dữ liệu vĩ mô và ngân hàng đã xuất bản CSV, danh mục báo cáo và kho PDF có kiểm định. Bộ đồng bộ Azure hỗ trợ bốn container private. Giao diện nhập tài liệu BCTC có thể lưu file gốc và kết quả OCR. Đã nhận workbook của 27 ngân hàng cho phân tích riêng. Chín benchmark công khai chờ số liệu có truy xuất nguồn gốc và quyền phát hành. Pipeline đã chạy định giá và screener từ gói bàn giao của nhóm trong kho nghiên cứu local. Bản V7 dùng Azure PostgreSQL, FastAPI và năm trang tra cứu, kèm SQLite cho bản offline và kho nội bộ. API phát sự kiện SSE sau khi database ghi nhận bản phát hành mới.

## Features

- **Tổng quan kinh tế vĩ mô.** Pipeline xuất GDP, CPI, tỷ giá và thương mại ở tần suất nguồn. Các chuỗi GEM trong MVP mang nhãn DELAYED. Hai lãi suất năm, broad money và tỷ giá bình quân năm của WDI đã quá ngưỡng vận hành và được lưu trong bảng lịch sử.
- **Tổng quan ngành ngân hàng.** NPL của nhóm tổ chức nhận tiền gửi theo IMF FSI có đến 2024, mang nhãn DELAYED. Niên giám thống kê cung cấp dư nợ và tăng trưởng tín dụng năm 2020–2025, khoảng lãi suất cho vay VND và lãi suất ngắn hạn lĩnh vực ưu tiên năm 2024–2025. Với M2 và tiền gửi, mốc của niên giám năm được ghi riêng với thay đổi phương pháp tháng 10/2025 trong chuỗi NHNN. Bảy benchmark MVP gồm CASA, NPL, ROA, ROE, CIR, tăng trưởng tín dụng và tăng trưởng tiền gửi. Kết quả có trên máy nghiên cứu cho thành viên đã xác thực, kèm kỳ, phạm vi và số ngân hàng thực tế. NIM và CAR được hoãn theo phạm vi MVP.
- **Phân tích và định giá cổ phiếu.** Một lượt cập nhật đối chiếu phiên giá, ngày công bố BCTC và cơ sở cổ phiếu theo mã. Kết quả định giá nghiên cứu chờ xác minh nguồn và quyền phát hành.
- **Bộ lọc và so sánh cổ phiếu.** Pipeline tạo bảng nghiên cứu cho 27 mã và ghi độ phủ của từng trung vị định giá. Trang sàng lọc hỗ trợ chọn mã, lọc sàn và so sánh. Giá trị chưa đủ quyền phát hành có trạng thái thiếu.
- **Thư viện báo cáo.** Có [catalog theo ấn bản](data/metadata/document_catalog.csv), bản gốc World Bank và Niên giám thống kê có quyền sử dụng đã kiểm tra và kết quả trích xuất theo trang. Thư viện hỗ trợ tra cứu theo tiêu đề và nhà xuất bản, kèm đường dẫn về nguồn.
- **Macro-to-Micro Analysis — mở rộng dự kiến:** Đối chiếu biến động vĩ mô với hoạt động ngành và từng ngân hàng chưa được triển khai.

<details>
<summary>Danh sách 27 mã cổ phiếu mục tiêu</summary>

VCB, CTG, BID, TCB, VPB, MBB, ACB, HDB, SHB, STB, VIB, TPB, MSB, LPB, SSB, OCB, NAB, EIB, NVB, ABB, BAB, VBB, VAB, KLB, PGB, BVB, SGB.

</details>

## Architecture

Hai luồng thu thập dùng chung kho local. Sau bước kiểm tra quyền, các file đủ điều kiện có thể đồng bộ tới Azure Blob Storage bằng Azure CLI.

```mermaid
flowchart TD
    A["API / nguồn đã kiểm định"] --> I["Ingestion"]
    I --> R["Raw API cache cục bộ"]
    I --> V["Chuẩn hóa và kiểm định"]
    V -->|Đạt| S["CSV chuẩn hóa và metadata"]
    V -->|Lỗi| Q["Log lỗi, giữ dữ liệu trước đó"]
    S -->|Replay và kiểm định| L["SQLite staging"]
    L -->|Giao dịch phát hành| DB["Azure PostgreSQL"]
    L -->|Bản offline| API
    F["Bàn giao tài chính có biên nhận"] --> T["SQLite nghiên cứu"]
    T -->|Đăng nhập nhóm| IAPI["FastAPI nội bộ"]
    DB --> API["FastAPI / SSE"] --> P["Năm trang BIZMATH"]
    PDF["Metadata báo cáo"] --> G{"Quyền của ấn bản"}
    G -->|Đủ quyền| O["PDF gốc theo SHA-256"]
    G -->|Chỉ tra cứu| C["Document Catalog"]
    O --> C
    O --> J["JSON theo trang"]
    J --> E["Parser → số liệu đủ bằng chứng"]
    J --> H["Ứng viên cần kiểm định"]
    R --> SY["Kiểm tra quyền và dry-run"]
    S --> SY
    C --> SY
    O --> SY
    E --> SY
    SY --> AZ["Azure Blob Storage private"]
```

- **Data ingestion:** Python chạy backfill và update từ World Bank Indicators API và API SDMX của Norges Bank. Chuỗi tính từ CPI và GDP tham chiếu hai kỳ gốc và giữ nguyên trạng thái điều chỉnh mùa vụ.
- **Tài liệu gốc.** Kho lưu PDF tại `data/raw/reports/objects/`. Pipeline dùng pypdf đọc từng trang, kiểm tra ngữ cảnh, đơn vị và kỳ tham chiếu. PDF gốc và bản chuyển đổi có SHA-256. Luồng BCTC đọc bảng PDF cục bộ, dùng OCR cho trang scan và giữ đầu ra MinerU cũ để phát lại.
- **Dữ liệu.** CSV nằm ở `data/processed/`, registry và catalog ở `data/metadata/`. Bản raw API ở `data/raw/macro/`. Mỗi container Azure dùng tiền tố `macro-industry/` và manifest ánh xạ các object về đúng đường dẫn local.
- **Automation:** Có chế độ backfill, update và tiến trình local daily. Lịch chạy tự động chỉ hoạt động khi tiến trình và máy đang chạy.

## Data sources

| Dữ liệu | Nguồn và trạng thái |
| --- | --- |
| Vĩ mô | [World Bank WDI/GEM](https://data.worldbank.org/), [NSO](https://www.nso.gov.vn/), [NSDP](https://nsdp.nso.gov.vn/GSO-chung/), [IMF](https://data.imf.org/). WDI/GEM và Norges Bank có API được tích hợp. Các chuỗi NSO trong snapshot cũ có tham chiếu bảng/trang. |
| Ngành ngân hàng | [SBV](https://sbv.gov.vn/), thống kê chính thức và số liệu từng ngân hàng. Bảy bộ JSON và bộ PDF lãi suất tháng 23 đã được tải cho nghiên cứu local. Quyền phát hành và tải định kỳ được đánh giá riêng. |
| Doanh nghiệp | Website IR ngân hàng, công bố HOSE/HNX, [Vietstock](https://finance.vietstock.vn/). Demo-1 có giao diện tiếp nhận BCTC thô. Pipeline đã đọc workbook và bằng chứng hiệu chỉnh từ gói bàn giao. Chín benchmark theo hợp đồng gia quyền vẫn chờ đầu vào. |
| Thị trường | Nguồn API/DataFeed cần có quyền; [Vnstock](https://www.vnstocks.com/) cần xác minh điều khoản thư viện và nguồn gốc dữ liệu trước khi tích hợp. Pipeline đọc các phiên giá nhóm đã bàn giao để kiểm định local. Feed định kỳ từ nhà cung cấp đang chờ điều kiện truy cập. |

Ưu tiên API chính thức và file có cấu trúc. Danh sách nguồn trong README thể hiện định hướng khảo sát, không tự xác lập quyền khai thác. Trạng thái quyền, endpoint và độ phủ được ghi trong [tài liệu nguồn](docs/data_sources.md) và các registry dưới `data/metadata/`.

Bản local ngày 03/12/2026 có 5.230 quan sát đã kiểm định thuộc 36 chuỗi. MVP có 5.054 quan sát thuộc 18 chuỗi, gồm 8 ACTIVE và 10 DELAYED. Supporting giữ 176 quan sát thuộc 18 chuỗi, kể cả các niên giám đã dừng thu thập. Platform đọc `read_mvp_observations()` và tra tuổi dữ liệu theo mã. [MVP](data/processed/mvp_observations.csv) · [Supporting](data/processed/supporting_observations.csv) · [Bảng độ mới](data/metadata/series_freshness.csv)

Phạm vi gồm **17 mục tiêu P0**. NHNN cung cấp bảy bộ JSON cho tỷ giá, liên ngân hàng, lãi suất điều hành, tín dụng, tiền gửi, M2 và NPL. Bộ PDF 23 bổ sung lãi suất huy động và cho vay theo tháng. Chủ dự án đã duyệt tải lịch sử vào kho nghiên cứu local. Việc tải định kỳ và phát hành lên platform phụ thuộc quyền từng nguồn và kết quả kiểm định từng trường. Trong 17 mục tiêu, 7 đạt tần suất trong MVP. Ba phương án thay thế bằng dữ liệu năm được lưu ở supporting để tra cứu lịch sử. [Bảng nghiệm thu 17 P0](BIZMATH_FULL_REVIEW.md)

Catalog có 94 tài liệu riêng biệt, gồm 19 PDF gốc đã lưu và 75 tài liệu chỉ có metadata. Ba PDF Macro Monitoring có giấy phép CC BY ghi nguồn NHNN riêng cho số liệu tài chính. Hệ thống giữ bản gốc và ghi trang dẫn nguồn. [Inventory CSV](data/metadata/indicator_inventory.csv), [Excel có bộ lọc](data/metadata/indicator_inventory.xlsx) và [báo cáo nghiệm thu](BIZMATH_FULL_REVIEW.md) ghi độ phủ, quyền và kết quả kiểm thử.

### Document processing resources

- OCR tài chính tiếp nhận PDF có quyền và các bản bàn giao kèm biên nhận theo phiên bản.
- Giao diện nhập PDF dùng pdfplumber cho văn bản và bảng, Windows OCR hoặc Tesseract cục bộ trên Linux cho trang scan. Lưu checksum, số trang và kết quả cần rà soát. Thư viện đọc tiếp kho MinerU đã lưu. [Phạm vi và cách kiểm tra runtime](docs/ZERO_AI_RUNTIME.md)

## Development

Từ thư mục gốc, dùng Python 3.12. Có thể đọc trực tiếp CSV đã phát hành. Lệnh dưới đây kiểm tra kết nối dữ liệu qua interface của platform.

```bash
python -m pip install -r requirements.txt
python -c "from src.data_collection.sustainability import read_mvp_observations; print(sum(1 for _ in read_mvp_observations()))"
```

Máy vận hành dùng kho raw và manifest tương ứng với snapshot. Chạy cập nhật các nguồn đến hạn và kiểm định bằng các lệnh sau.

```bash
python -m src.pipeline daily --data-dir data
python -m src.pipeline validate --data-dir data
python -m src.pipeline status --data-dir data
```

Windows Task Scheduler gọi cùng entrypoint lúc 22:15 ICT trên máy vận hành. Dùng `resume` sau gián đoạn và `rebuild --request-budget 0` để tái tạo từ kho gốc. Xem hướng dẫn về nguồn đến hạn, quota, bàn giao nghiên cứu và Azure. [Vận hành pipeline](docs/pipeline.md) · [Nguồn và restore](docs/data_sources.md) · [Data dictionary](data/metadata/data_dictionary.md)

Cài gói kiểm thử cho các thành phần tùy chọn trong môi trường phát triển.

```bash
python -m pip install -r requirements-azure.txt -r requirements-sbv.txt -r requirements-ingestion.txt -r requirements-drive.txt -r requirements-financial.txt
python -m unittest discover -s tests -v
```

Phiên bản đã phát hành trên Azure private có manifest và SHA-256 để platform có thể đọc đúng snapshot sau khi restore. [Biên nhận xuất bản](data/metadata/azure_publication.json) · [Ví dụ truy vấn](docs/data_sources.md#đọc-dữ-liệu-trên-platform)

### Raw Data Ingestion UI (BCTC ngân hàng)

Cài đặt dependencies cho luồng nhập PDF cục bộ bằng FastAPI.

```bash
python -m pip install -r requirements-ingestion.txt
python -m src.ingestion.app --host 127.0.0.1 --port 8501
```

Mở http://127.0.0.1:8501 để xử lý PDF có quyền trên máy local. Biên nhận nằm tại data/raw/financials/manifest.json.

## Roadmap

- [x] Khảo sát, ghi nhận quyền, định nghĩa và độ phủ cho một tập chỉ tiêu vĩ mô và ngân hàng.
- [x] Xây dựng pipeline vĩ mô với historical backfill, cập nhật, chuẩn hóa, kiểm định và CSV.
- [ ] Bổ sung nguồn tự động có quyền phù hợp cho các chỉ tiêu còn thiếu, gồm dữ liệu tháng/quý hệ thống ngân hàng và hoạt động kinh tế mở rộng.
- [ ] Tích hợp snapshot BCTC ngân hàng do nhóm phụ trách vào benchmark, sau đó kiểm thử kết nối với platform.
- [x] Lưu PDF có quyền sử dụng, lập catalog, xác minh file và hỗ trợ đồng bộ có giới hạn dung lượng.
- [x] Database local, API, năm trang chức năng và sự kiện phát hành. Quyền phân phối báo giá, BCTC và dữ liệu dẫn xuất được nghiệm thu riêng.
- [ ] Mở rộng dữ liệu lên 27 ngân hàng, đánh giá chất lượng và phát triển Macro-to-Micro Analysis.

## Data usage

Quyền truy cập tự động, lưu trữ, xử lý, thương mại, sử dụng dữ liệu phái sinh và tái phân phối được đánh giá riêng theo nguồn. Chủ dự án đã duyệt tải lịch sử tám bộ NHNN bằng chức năng công khai để nghiên cứu local, trong phạm vi điều kiện nguồn cho phép. Bản gốc và kết quả nghiên cứu NHNN chỉ giữ trên máy thu thập. Tải định kỳ, xuất bản và lưu trữ cloud cần căn cứ riêng. Dữ liệu nghiên cứu và dữ liệu phục vụ thương mại cần được phân biệt theo metadata.

Mỗi số liệu cần truy xuất được về nguồn, kỳ báo cáo, ngày công bố nếu có, đơn vị, phiên bản và trang tài liệu nếu áp dụng. Không thay thiếu bằng 0, không gộp chuỗi khác định nghĩa và không trộn BCTC riêng lẻ với hợp nhất. Benchmark nhóm ngân hàng cần phân biệt với thống kê chính thức toàn hệ thống, kèm cỡ mẫu và phương pháp tính.

BIZMATH phục vụ tra cứu và nghiên cứu, không đưa ra khuyến nghị mua bán chứng khoán.

## Contributors

<table>
  <tr>
    <td align="center" width="165px">
      <a href="https://github.com/tohonghawork-wq">
        <img src="https://wsrv.nl/?url=avatars.githubusercontent.com/u/315422426?v=4&w=100&h=100&fit=cover&mask=circle&bg=white" width="90px" alt="tohonghawork-wq"/><br />
      </a>
      <sub><code>@tohonghawork-wq</code></sub>
    </td>
    <td align="center" width="165px">
      <a href="https://github.com/NamDevUEL">
        <img src="https://wsrv.nl/?url=avatars.githubusercontent.com/u/207364163?v=4&w=100&h=100&fit=cover&mask=circle&bg=white" width="90px" alt="NamDevUEL"/><br />
      </a>
      <sub><code>@NamDevUEL</code></sub>
    </td>
    <td align="center" width="165px">
      <a href="https://github.com/tiwie-analytics">
        <img src="https://wsrv.nl/?url=avatars.githubusercontent.com/u/325950061?v=4&w=100&h=100&fit=cover&mask=circle&bg=white" width="90px" alt="tiwie-analytics"/><br />
      </a>
      <sub><code>@tiwie-analytics</code></sub>
    </td>
    <td align="center" width="165px">
      <a href="https://github.com/ThatsntSunday">
        <img src="https://wsrv.nl/?url=avatars.githubusercontent.com/u/187052347?v=4&w=100&h=100&fit=cover&mask=circle&bg=white" width="90px" alt="ThatsntSunday"/><br />
      </a>
      <sub><code>@ThatsntSunday</code></sub>
    </td>
    <td align="center" width="165px">
      <a href="https://github.com/Sysnetia">
        <img src="https://wsrv.nl/?url=avatars.githubusercontent.com/u/183995389?v=4&w=100&h=100&fit=cover&mask=circle&bg=white" width="90px" alt="Sysnetia"/><br />
      </a>
      <sub><code>@Sysnetia</code></sub>
    </td>
  </tr>
</table>

## License

Mã nguồn của dự án dùng [MIT License](LICENSE). Với dữ liệu, PDF và kết quả OCR, áp dụng giấy phép của từng nguồn, điều kiện của từng ấn bản và yêu cầu ghi nguồn. Bộ OCR TiniX mang giấy phép CC BY-NC 4.0. Phạm vi sử dụng của dữ liệu vĩ mô và ngân hàng được ghi trong [sổ rà soát nguồn](data/metadata/source_review.json).
