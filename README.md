# NaiveLab - MARKET & MACRO TERMINAL (BIZMATH)

**Vietnam Quantitative Market & Macroeconomic Intelligence**

**NaiveLab - MARKET & MACRO TERMINAL** là nền tảng dữ liệu và phân tích định lượng kết hợp **thị trường chứng khoán**, **kinh tế vĩ mô** và **tài chính ngành ngân hàng Việt Nam** trên một giao diện terminal thống nhất, được phát triển bởi **NAÏVE Team** (Khoa Toán Kinh tế — Trường Đại học Kinh tế – Luật, ĐHQG-HCM) trong khuôn khổ **BizxMath Challenge 2026**.

## Giới thiệu sản phẩm

### Bối cảnh & Bài toán giải quyết
Dữ liệu tài chính – vĩ mô Việt Nam thường phân mảnh qua nhiều nguồn độc lập (World Bank, Cục/Tổng cục Thống kê NSO/GSO, Ngân hàng Nhà nước, sở giao dịch và BCTC từng ngân hàng), khác nhau về đơn vị đo, tần suất công bố và thiếu khả năng truy xuất nguồn gốc. Việc tổng hợp thủ công dễ dẫn đến sai lệch đơn vị, đứt gãy chuỗi thời gian hoặc nhầm lẫn giữa số liệu thực tế và số liệu ước tính.

**NaiveLab - MARKET & MACRO TERMINAL** giải quyết bài toán này bằng cách xây dựng một pipeline chuẩn hóa khép kín từ thu thập, kiểm định, lưu trữ đến trực quan hóa — hợp nhất **5.229 quan sát vĩ mô**, **297 bản ghi BCTC kiểm định của 27 ngân hàng (2015–2025)**, **dữ liệu thị trường theo phiên** và **118 tài liệu tham chiếu** trong cùng một không gian làm việc phân tích.

### Điểm nổi bật của sản phẩm
- **Thiết kế chuẩn Institutional Financial Terminal:** Chia không gian làm việc theo tỷ lệ `72%` phân tích chuyên sâu và `28%` dòng tin tức tài chính thời gian thực; sử dụng hệ chữ `Plus Jakarta Sans` kết hợp `JetBrains Mono` (tabular numerals) cho độ chính xác thị giác cao và hỗ trợ **Light Mode / Dark Mode**.
- **Minh bạch tuyệt đối về trạng thái dữ liệu:** Mọi chỉ số, KPI và chuỗi thời gian đều gắn nhãn rõ ràng `LIVE` (dữ liệu sàn qua `vnstock` 6.x / VNDirect Public API), `HISTORICAL` (chuỗi lịch sử đã kiểm định trong SQLite/PostgreSQL) hoặc `UNAVAILABLE` (chỉ tiêu chưa mở công khai / cần API key) — tuyệt đối không điền `0` hay mô phỏng dữ liệu giả.
- **Phân tích liên kết Macro-to-Micro:** Kết nối trực tiếp biến động vĩ mô (GDP thực, CPI, cung tiền M2, tỷ giá USD/VND, tăng trưởng tín dụng, cán cân thương mại) với diễn biến chỉ số **Banking-27** (ma trận tương quan & scatter plots) và chi tiết hoạt động từng ngân hàng (P/B, P/E, ROE, ROA, CASA, CIR, NPL, tỷ lệ bao phủ nợ xấu).
- **Kiểm định chất lượng & Tái lập dữ liệu (Data Lineage):** Toàn bộ BCTC 27 ngân hàng được chuẩn hóa về `14` chỉ tiêu cốt lõi theo đơn vị triệu VND, tự động phát hiện/hiệu chỉnh lỗi lệch hệ số `10^6`, bảo toàn phân loại nợ nhóm 3–5 và kiểm tra toàn vẹn phát hành bằng SHA-256 manifest.
- **Kiến trúc linh hoạt Online / Offline / Research:** Vận hành độc lập trên máy cá nhân bằng SQLite cục bộ không cần API key, hoặc kết nối Azure PostgreSQL / Azure Blob Storage cho nhóm nghiên cứu có xác thực.

### Đối tượng hướng tới
- **Nhà nghiên cứu & Phân tích định lượng:** Cần chuỗi dữ liệu vĩ mô – ngân hàng sạch, có từ điển chỉ tiêu, truy xuất nguồn gốc và khả năng đối chiếu Macro-to-Micro.
- **Nhà đầu tư cá nhân & Sinh viên Kinh tế – Tài chính:** Theo dõi diễn biến thị trường (VN-INDEX, VN30, HNX, UPCoM), so sánh xếp hạng 27 ngân hàng và tra cứu BCTC 11 năm trực quan.
- **Đội ngũ phát triển dữ liệu học thuật:** Cần nền tảng ingestion PDF/OCR, kiểm thử tự động và quy trình phát hành dữ liệu có kiểm soát phiên bản.

---

## Mục lục

- [Giới thiệu sản phẩm](#giới-thiệu-sản-phẩm)
- [Tổng quan & Tính năng chính](#tổng-quan--tính-năng-chính)
- [Kiến trúc & Cấu trúc thư mục](#kiến-trúc--cấu-trúc-thư-mục)
- [Cài đặt & Chạy Localhost](#cài-đặt--chạy-localhost)
- [Chế độ vận hành BIZMATH V7 (Windows / Azure)](#chế-độ-vận-hành-bizmath-v7-windows--azure)
- [Pipeline dữ liệu & Nhập liệu PDF/OCR](#pipeline-dữ-liệu--nhập-liệu-pdfocr)
- [API Endpoints](#api-endpoints)
- [Dữ liệu & Quy ước minh bạch](#dữ-liệu--quy-ước-minh-bạch)
- [Kiểm thử & CI/CD](#kiểm-thử--cicd)
- [Tài liệu tham khảo](#tài-liệu-tham-khảo)
- [Contributors & License](#contributors--license)

---

## Tổng quan & Tính năng chính

**NaiveLab - MARKET & MACRO TERMINAL** kết hợp backend **FastAPI + SQLite/PostgreSQL** và giao diện web **Vanilla ES Modules** theo bố cục terminal phân tích (`72%` không gian phân tích chính / `28%` thanh tin tức tài chính cố định), hỗ trợ **Light Mode / Dark Mode** (nút chuyển ở góc dưới bên trái) và ghi nhãn trạng thái dữ liệu rõ ràng (`LIVE`, `HISTORICAL`, `UNAVAILABLE`).

### 1. Dải chỉ số thị trường trực tiếp (Market Ticker)
- Theo dõi **VN-INDEX**, **VN30**, **HNX-INDEX**, **UPCOM-INDEX**, **USD/VND**, **Interbank O/N**, **SJC Gold**.
- Ưu tiên lấy dữ liệu qua **vnstock 6.x SDK** khi cấu hình API key trong `.env`; tự động fallback sang **VNDirect Public API** (`api-finfo.vndirect.com.vn/v4/vnmarket_prices`) khi không có key, và giữ trạng thái `UNAVAILABLE` cho các chỉ tiêu chưa mở công khai.

### 2. Bốn phân hệ chính + Kho báo cáo
- **Introduction (`#/introduction`):** Thống kê tổng quan bộ dữ liệu đang phục vụ trong hệ thống (`5.229` quan sát vĩ mô / `36` chỉ tiêu chuẩn hóa, `297` bản ghi BCTC của `27` ngân hàng `2015–2025`, `118` tài liệu tham chiếu) và 4 khối phạm vi phân tích.
- **Overview (`#/overview`):** 6 thẻ KPI thị trường, biểu đồ diễn biến đa chỉ số (`1D`, `1W`, `1M`, `3M`, `6M`, `1Y`, `YTD`, `All`, hỗ trợ quy chuẩn `Base = 100`), độ rộng thị trường theo sàn (**HOSE**, **HNX**, **UPCoM**, **27 Ngân hàng**), thanh khoản khớp lệnh / thỏa thuận và bảng Top Tăng / Top Giảm / 27 Ngân hàng.
- **Macro (`#/macro`):** 8 thẻ KPI vĩ mô, GDP thực & cơ cấu tăng trưởng ngành, lạm phát CPI & cung tiền M2, tỷ giá USD/VND & cán cân thương mại, phân tích liên hệ Macro-to-Micro (ma trận tương quan 5 biến + biểu đồ phân tán Banking-27 vs GDP / CPI / USD) và tăng trưởng tín dụng toàn hệ thống `2020–2025`.
- **Industries (`#/industries`):**
  - Lưới **14 nhóm ngành ICB** (trong đó nhóm **Ngân hàng** đã đầy đủ dữ liệu lịch sử 27 mã).
  - Biểu đồ xu hướng ngành giai đoạn `2015–2025` (Quy mô tài sản – cho vay – tiền gửi, LNST & Nợ xấu, các tỷ số ROE / CASA / CIR / NPL).
  - Bảng xếp hạng và so sánh **27 ngân hàng** hỗ trợ lọc theo năm tài chính (`2015–2025`), phân nhóm (`Big-4`, `TMCP Lớn / Trung bình / Nhỏ`), tìm kiếm và sắp xếp theo cột.
  - Hồ sơ phân tích sâu từng ngân hàng: giá đóng cửa EOD, vốn hóa, P/B, P/E, biểu đồ giá lịch sử, bảng BCTC 11 năm (chuyển đổi **Nghìn tỷ VND** / **Triệu VND**) và 11 tỷ số tài chính.
- **Thư viện Báo cáo (`#/reports`):** Tra cứu `118` báo cáo tham chiếu kèm từ điển chỉ tiêu ([`/api/v1/reports`](docs/data_sources.md), [`/api/v1/indicator-dictionary`](data/metadata/data_dictionary.md)).

### 3. Thanh Tin tức Tài chính (Financial News Sidebar)
- Tổng hợp RSS thời gian thực từ **CafeF**, **VnExpress** và **Vietstock** qua backend proxy `/api/v1/terminal/news`, có bộ lọc theo nguồn và nút làm mới.

<details>
<summary>Danh sách 27 mã ngân hàng mục tiêu</summary>

`VCB`, `CTG`, `BID`, `TCB`, `VPB`, `MBB`, `ACB`, `HDB`, `SHB`, `STB`, `VIB`, `TPB`, `MSB`, `LPB`, `SSB`, `OCB`, `NAB`, `EIB`, `NVB`, `ABB`, `BAB`, `VBB`, `VAB`, `KLB`, `PGB`, `BVB`, `SGB`.

</details>

---

## Kiến trúc & Cấu trúc thư mục

```text
BizxMath-Challenge-2026-Naive/
├── frontend/                  # Giao diện NaiveLab Terminal (index.html, app.js, theme.css, naive-pages.js, naive-charts.js, naive-news.js...)
├── src/
│   ├── platform_data/         # FastAPI server, terminal_service, market_indices, news_proxy, SQLite/PostgreSQL & manifest
│   ├── data_collection/       # Thu thập & đồng bộ dữ liệu vĩ mô (World Bank WDI/GEM, Norges Bank FX, NSO, SBV, Azure Blob)
│   ├── preprocessing/         # Chuẩn hóa, kiểm định BCTC 27 ngân hàng, tỷ số tài chính & benchmarks
│   ├── ingestion/             # Ứng dụng FastAPI tiếp nhận PDF BCTC & OCR cục bộ (pdfplumber / Windows OCR / Tesseract / MinerU)
│   ├── analysis/              # Tính toán tương quan phân tích
│   └── pipeline.py            # Entrypoint CLI cho ETL (daily, validate, status, resume, rebuild, cloud-check)
├── data/
│   ├── processed/             # CSV đã chuẩn hóa (mvp_observations, supporting_observations, financial_report_27...)
│   ├── metadata/              # Catalog 118 tài liệu, từ điển chỉ tiêu, audit BCTC, manifest phát hành
│   └── raw/platform/          # SQLite snapshot công khai (bizmath.sqlite3, corporate_financials.sqlite3)
├── market-data/               # Dữ liệu vốn hóa & giá EOD 27 ngân hàng (27_banks_daily_market_cap.csv)
├── banking_financials/        # Workbook BCTC đã hiệu chỉnh 2015–2025, bộ công thức & script xử lý
├── banking_valuation/         # Phương pháp định giá, từ điển dữ liệu & đối chiếu kiểm định
├── requirements/              # Toàn bộ file dependencies được gom gọn (base, platform, postgres, azure, ingestion, financial...)
├── scripts/                   # Script vận hành PowerShell / PostgreSQL / Azure / kiểm tra runtime độc lập
├── docs/                      # Tài liệu kiến trúc, ERD, ma trận dữ liệu, bàn giao & phục hồi
├── tests/                     # 43 bộ unit test & integration test
├── BIZMATH.bat                # Trình khởi chạy nhanh trên Windows (Public / Offline / Design mode)
├── BIZMATH-Research.bat       # Trình khởi chạy chế độ Research có xác thực cho thành viên nhóm
└── Dockerfile                 # Container image chạy cloud-check / pipeline (python:3.12-slim)
```

---

## Cài đặt & Chạy Localhost

Yêu cầu: **Python 3.12+** (tương thích từ Python 3.10 trở lên).

### 1. Tạo môi trường ảo và cài dependencies

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements/platform.txt
```

> Nếu cần chạy thêm các tác vụ PostgreSQL, Azure, thu thập SBV hoặc ingestion PDF/OCR, cài bổ sung từ thư mục [`requirements/`](requirements/):
> - `requirements/base.txt`: lõi xử lý dữ liệu & nền tảng
> - `requirements/platform.txt`: FastAPI, Uvicorn, httpx, pypdf (chạy web terminal local)
> - `requirements/postgres.txt`: kết nối Azure PostgreSQL (`psycopg`)
> - `requirements/azure.txt`: đồng bộ Azure Blob Storage (`azure-identity`, `azure-storage-blob`)
> - `requirements/ingestion.txt`, `requirements/financial.txt`, `requirements/sbv.txt`, `requirements/drive.txt`, `requirements/db-tools.txt`, `requirements/db-artifacts.txt`

### 2. Cấu hình tùy chọn (`.env`)

Sao chép [`.env.example`](.env.example) thành `.env` nếu muốn cấu hình cổng khác hoặc thêm OpenAPI key của `vnstock` (`TCBS_API_KEY`, `SSI_API_KEY`, `DNSE_API_KEY`, `FHSC_API_KEY` cho giá vàng SJC). Mặc định hệ thống chạy hoàn toàn không cần API key.

### 3. Khởi động máy chủ Localhost

```powershell
.\.venv\Scripts\python.exe -m src.platform_data serve --port 8776
```

Sau khi khởi động, truy cập:
- Giao diện Web Terminal: **http://127.0.0.1:8776/**
- Tài liệu Swagger API: **http://127.0.0.1:8776/docs**

Các lệnh CLI khác của `src.platform_data`:
```powershell
python -m src.platform_data status   # Kiểm tra schema, integrity và số dòng trong SQLite
python -m src.platform_data sync     # Đồng bộ lại SQLite snapshot từ CSV trong data/
python -m src.platform_data backup --dest backup.sqlite3
```

---

## Chế độ vận hành BIZMATH V7 (Windows / Azure)

Trên Windows, có thể khởi chạy qua launcher tích hợp:

- **Chế độ công khai / mặc định:** Mở [`BIZMATH.bat`](BIZMATH.bat) (tự tạo `.venv` nếu thiếu và cài `requirements/platform.txt`).
- **Chế độ offline (ép dùng SQLite cục bộ):**
  ```powershell
  .\BIZMATH.bat --database offline
  ```
- **Chế độ Design (xem giao diện frontend trên checkout hiện tại với release public):**
  ```powershell
  .\BIZMATH.bat --design
  ```
- **Chế độ Research (chỉ dành cho máy thành viên nhóm đã cấp quyền PostgreSQL & Azure private):**
  Mở [`BIZMATH-Research.bat`](BIZMATH-Research.bat) hoặc chạy:
  ```powershell
  .\scripts\platform.ps1 start --mode research
  ```
- **Dừng ứng dụng:**
  ```powershell
  .\scripts\platform.ps1 stop
  ```

---

## Pipeline dữ liệu & Nhập liệu PDF/OCR

### Pipeline thu thập & chuẩn hóa vĩ mô

```powershell
python -m src.pipeline daily --data-dir data
python -m src.pipeline validate --data-dir data
python -m src.pipeline status --data-dir data
```

Hỗ trợ `resume` sau gián đoạn và `rebuild --request-budget 0` để tái dựng từ raw cache cục bộ. Trên máy vận hành có thể cấu hình lịch Windows Task Scheduler lúc `22:15 ICT`. Chi tiết xem tại [`docs/pipeline.md`](docs/pipeline.md).

### Raw Data Ingestion UI (BCTC ngân hàng PDF/OCR)

```powershell
python -m pip install -r requirements/ingestion.txt
python -m src.ingestion.app --host 127.0.0.1 --port 8501
```

Truy cập `http://127.0.0.1:8501` để xử lý PDF có quyền trên máy local (`pdfplumber`, Windows OCR / Tesseract, MinerU). Biên nhận lưu tại `data/raw/financials/manifest.json`.

---

## API Endpoints

| Nhóm | Endpoint | Mô tả |
| --- | --- | --- |
| **Terminal UI** | `GET /api/v1/terminal/bootstrap` | Dữ liệu khởi tạo header, ticker strip, telemetry hệ thống |
| **Terminal UI** | `GET /api/v1/terminal/overview?timeframe=1Y` | KPI tổng quan, chuỗi chỉ số, độ rộng sàn, thanh khoản, top movers |
| **Terminal UI** | `GET /api/v1/terminal/macro` | KPI vĩ mô, GDP, CPI/M2, tỷ giá/thương mại, tương quan, tăng trưởng tín dụng |
| **Terminal UI** | `GET /api/v1/terminal/industries?fiscal_year=2025` | 14 nhóm ngành ICB, xu hướng ngành & bảng so sánh 27 ngân hàng |
| **Terminal UI** | `GET /api/v1/terminal/bank/{symbol}?years=5` | Hồ sơ chi tiết, giá EOD, BCTC 2015–2025 và tỷ số của từng ngân hàng |
| **Terminal UI** | `GET /api/v1/terminal/news?source=all` | Tin tức tài chính RSS (CafeF, VnExpress, Vietstock) |
| **Platform Core** | `GET /api/v1/health`, `/api/v1/release`, `/api/v1/events` | Trạng thái hệ thống, thông tin release, luồng SSE cập nhật dữ liệu |
| **Platform Core** | `GET /api/v1/observations`, `/api/v1/indicators`, `/api/v1/indicator-dictionary` | Truy vấn chuỗi quan sát và từ điển chỉ tiêu chuẩn hóa |
| **Platform Core** | `GET /api/v1/reports`, `/api/v1/freshness`, `/api/v1/banks/{symbol}` | Danh mục 118 báo cáo, độ mới dữ liệu và hồ sơ ngân hàng |

---

## Dữ liệu & Quy ước minh bạch

| Nhóm dữ liệu | Quy mô hiện tại | Nguồn chính |
| --- | --- | --- |
| **Kinh tế vĩ mô** | `5.229` quan sát, `36` chỉ tiêu (`mvp_observations.csv` + `supporting_observations.csv`) | World Bank WDI/GEM, Norges Bank SDMX FX, NSO/GSO, SBV |
| **BCTC 27 Ngân hàng** | `297` bản ghi (`2015–2025`, `14` chỉ tiêu chuẩn hóa, đơn vị triệu VND) | `data/processed/financial_report_27.csv`, `banking_financials/` |
| **Dữ liệu thị trường** | Chuỗi VN-INDEX, VN30, HNX, UPCOM + EOD & vốn hóa 27 ngân hàng | `vnstock` 6.x / VNDirect Public API, `market-data/27_banks_daily_market_cap.csv` |
| **Thư viện tài liệu** | `118` bản ghi catalog (`data/metadata/document_catalog.csv`) | World Bank, Niên giám Thống kê (NSO), SBV, BCTC công khai |

**Nguyên tắc dữ liệu:**
- Mọi giá trị đều truy xuất được về nguồn, kỳ báo cáo, đơn vị và trạng thái (`LIVE`, `HISTORICAL`, `UNAVAILABLE`).
- Không điền giá trị thiếu bằng `0`, không trộn số liệu chưa kiểm định hoặc dữ liệu giả lập vào chỉ số `LIVE`.
- Dữ liệu phục vụ mục đích nghiên cứu học thuật phi lợi nhuận trong khuôn khổ **BizxMath Challenge 2026**, không đưa ra khuyến nghị đầu tư hay phục vụ mục đích thương mại.

---

## Kiểm thử & CI/CD

Chạy nhóm kiểm thử trọng tâm cho Terminal UI, Platform Data, Financial Release và Indicator Dictionary:

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_terminal_and_report27 tests.test_platform_data tests.test_financial_release tests.test_indicator_dictionary -v
```

Hoặc chạy toàn bộ `43` bộ kiểm thử trong [`tests/`](tests/):

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Kiểm tra tính toàn vẹn manifest phát hành:

```powershell
.\.venv\Scripts\python.exe -m src.platform_data.manifest verify
```

---

## Tài liệu tham khảo

- [Ma trận tích hợp dữ liệu](docs/DATA_INTEGRATION_MATRIX.md) · [Nguồn dữ liệu & khôi phục](docs/data_sources.md) · [Từ điển dữ liệu](data/metadata/data_dictionary.md)
- [Vận hành pipeline](docs/pipeline.md) · [Hướng dẫn vận hành & bàn giao](docs/HANDOVER.md) · [Phục hồi sự cố](docs/RECOVERY_GUIDE.md)
- [Kiến trúc Cloud](docs/CLOUD_ARCHITECTURE.md) · [Sơ đồ ERD PostgreSQL](docs/DATABASE_ERD.md) · [Bàn giao Design](docs/DESIGN_HANDOVER.md)
- [Nghiệm thu tổng thể](BIZMATH_FULL_REVIEW.md) · [Báo cáo nghiệm thu cuối](docs/FINAL_ACCEPTANCE_REPORT.md)

---

## Contributors & License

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

Mã nguồn của dự án phát hành theo [MIT License](LICENSE), kèm tuyên bố sử dụng dữ liệu nghiên cứu trong phạm vi **đồ án sinh viên phi lợi nhuận (BizxMath Challenge 2026)**. Với dữ liệu, tài liệu PDF và kết quả OCR, tuân thủ giấy phép gốc của từng nguồn và quy định ghi nhận nguồn trong [`data/metadata/source_review.json`](data/metadata/source_review.json).
