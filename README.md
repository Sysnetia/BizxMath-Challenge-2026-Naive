# BIZMATH

**Nền tảng dữ liệu kinh tế và tài chính Việt Nam**

BIZMATH tập hợp dữ liệu kinh tế vĩ mô, dữ liệu ngành, báo cáo tài chính và dữ liệu thị trường chứng khoán để hỗ trợ nhà đầu tư cá nhân và nhà nghiên cứu tra cứu, so sánh và phân tích trên cùng một nền tảng.

Dự án được phát triển bởi Team Economics trong khuôn khổ BizxMath Challenge 2026, với định hướng mở rộng thành sản phẩm dữ liệu đa ngành. Giai đoạn đầu tập trung xây dựng MVP cho ngành ngân hàng, hướng đến 27 mã cổ phiếu và dữ liệu lịch sử từ năm 2015 đến nay, tùy theo độ phủ của từng nguồn.

> **Trạng thái MVP.** Module dữ liệu vĩ mô và ngân hàng đã xuất bản CSV, danh mục báo cáo và kho PDF có kiểm định. Bộ đồng bộ Azure hỗ trợ bốn container private. Benchmark đang chờ snapshot từ nhóm phụ trách BCTC. Dashboard, database ứng dụng và định giá thuộc roadmap.

## Features

- **Macroeconomic Overview — pipeline dữ liệu đã triển khai:** Thu thập và chuẩn hóa các chuỗi GDP, CPI, tỷ giá, thương mại, nợ xấu theo phạm vi IMF FSI, cùng một số lãi suất và dữ liệu tiền tệ. Dataset có tần suất năm, quý, tháng và một số ngày sự kiện. Chưa có dashboard.
- **Industry Overview — dữ liệu một phần, benchmark đang chờ đầu vào:** Đã có số liệu tổng hợp hệ thống về tín dụng, tiền gửi và một số mốc tổng tài sản cùng tỷ lệ nợ xấu. Đã có hàm tổng hợp NIM, CASA, NPL, ROA, ROE, CIR, CAR, tăng trưởng tín dụng và tiền gửi cho mẫu ngân hàng BIZMATH. Benchmark thực tế cần snapshot chỉ tiêu đã kiểm định từ nhóm phụ trách BCTC.
- **Stock Analysis & Valuation — dự kiến:** BCTC, giá cổ phiếu, vốn hóa và định giá lịch sử chưa được triển khai.
- **Stock Screener & Comparison — dự kiến:** Giao diện lọc, so sánh và xuất dữ liệu chưa được triển khai.
- **Reports Library.** Có [catalog theo ấn bản](data/metadata/document_catalog.csv), bản gốc World Bank có giấy phép phù hợp và kết quả trích xuất theo trang. Giao diện tra cứu thuộc roadmap.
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
    B["Sổ số liệu đã đối chiếu"] --> I
    I --> R["Raw API cache cục bộ"]
    I --> V["Chuẩn hóa và kiểm định"]
    V -->|Đạt| S["CSV chuẩn hóa và metadata"]
    V -->|Lỗi| Q["Log lỗi, giữ dữ liệu trước đó"]
    S -. định hướng .-> DB["Database phân tích"]
    DB -. định hướng .-> P["Nền tảng BIZMATH"]
    PDF["Metadata báo cáo"] --> G{"Quyền của ấn bản"}
    G -->|Đủ quyền| O["PDF gốc theo SHA-256"]
    G -->|Chỉ tra cứu| C["Document Catalog"]
    O --> C
    O --> E["Số liệu trích xuất theo trang đã kiểm tra"]
    R --> SY["Kiểm tra quyền và dry-run"]
    S --> SY
    C --> SY
    O --> SY
    E --> SY
    SY --> AZ["Azure Blob Storage private"]
```

- **Data ingestion:** API World Bank Indicators có backfill và cập nhật; số liệu niên giám, quyết định và báo cáo NHNN đã kiểm tra thủ công được ghi trong các sổ cục bộ có version trong Git.
- **Tài liệu gốc.** Kho lưu PDF tại `data/raw/reports/objects/`. Pipeline dùng pypdf đọc các trang đã đối chiếu và giữ phiên bản theo SHA-256. OCR tài liệu scan thuộc roadmap.
- **Dữ liệu.** CSV nằm ở `data/processed/`, registry và catalog ở `data/metadata/`. Bản raw API ở `data/raw/macro/`. Mỗi container Azure dùng tiền tố `macro-industry/` và manifest ánh xạ các object về đúng đường dẫn local.
- **Automation:** Có chế độ backfill, update và tiến trình local daily. Lịch chạy tự động chỉ hoạt động khi tiến trình và máy đang chạy.

## Data sources

| Dữ liệu | Nguồn và trạng thái |
| --- | --- |
| Vĩ mô | [World Bank WDI/GEM](https://data.worldbank.org/), [NSO](https://www.nso.gov.vn/), [NSDP](https://nsdp.nso.gov.vn/GSO-chung/), [IMF](https://data.imf.org/). WDI/GEM có API được tích hợp. Một số số liệu NSO lấy thủ công từ niên giám có ghi bảng/trang. |
| Ngành ngân hàng | [SBV](https://sbv.gov.vn/), thống kê chính thức và số liệu từng ngân hàng. Dataset có một phần số liệu hệ thống và sổ thủ công. |
| Doanh nghiệp | Website IR ngân hàng, công bố HOSE/HNX, [Vietstock](https://finance.vietstock.vn/). Đang khảo sát, chưa tích hợp dữ liệu BCTC từng ngân hàng. |
| Thị trường | Nguồn API/DataFeed cần có quyền; [Vnstock](https://www.vnstocks.com/) cần xác minh điều khoản thư viện và nguồn gốc dữ liệu trước khi tích hợp. Chưa thu thập giá cổ phiếu. |

Ưu tiên API chính thức và file có cấu trúc. Danh sách nguồn trong README thể hiện định hướng khảo sát, không tự xác lập quyền khai thác. Trạng thái quyền, endpoint và độ phủ được ghi trong [tài liệu nguồn](docs/data_sources.md) và các registry dưới `data/metadata/`.

### Document processing resources

- [TiniX AI — OCR Annual Financials](https://huggingface.co/datasets/tinixai/ocr_annual_financials): đã tích hợp tải chọn lọc theo mã ngân hàng (27 mã trong [banks.json](data/metadata/banks.json)) và năm báo cáo vào `data/raw/financials/huggingface/`, giấy phép `CC BY-NC 4.0` (research-only, không chạy lại OCR, chưa nhập vào dữ liệu sản phẩm thương mại).
- [MinerU](https://github.com/opendatalab/MinerU) ([Extractor](https://mineru.net/OpenSourceTools/Extractor)): đã tích hợp OCR PDF local (MinerU 4.2.3, hỗ trợ nhận diện bảng biểu) qua giao diện `src/ingestion/`, lưu kết quả nguyên bản (`markdown.md`, `middle_json.json`, `structured_content.json`, assets và `metadata.json`) vào `data/raw/financials/pdf/`. Pipeline dừng tại Raw Data Storage.

## Development

Module đã chạy trên Python 3.12. Cài pypdf cho kho tài liệu và bộ kiểm thử. Cài thêm SDK Azure khi cần đồng bộ với tài khoản đã đăng nhập bằng Azure CLI.

Từ thư mục gốc repository, chạy backfill lịch sử và kiểm thử như sau:

```bash
python -m pip install -r requirements.txt
python -m pip install -r requirements-azure.txt
python -m src.data_collection.macro_collector backfill --reports
python -m unittest discover -s tests -v
```

Cập nhật dữ liệu mới:

```bash
python -m src.data_collection.macro_collector update --reports
python -m src.data_collection.azure_sync plan
```

Chạy tiến trình cập nhật local lúc 08:00 giờ Việt Nam:

```bash
python -m src.data_collection.macro_collector daily --reports
```

Thêm `--azure plan` để kiểm kê Azure sau mỗi lượt cập nhật. Lệnh `daily` cần máy và tiến trình đang hoạt động. Cấu hình, giới hạn dung lượng, điều kiện upload và cách khôi phục snapshot nằm trong [hướng dẫn vận hành](docs/data_sources.md). Xem thêm [data dictionary](data/metadata/data_dictionary.md) và [hợp đồng đầu vào benchmark](docs/bank_benchmarks.md).

### Raw Data Ingestion UI (BCTC ngân hàng)

Cài đặt dependencies cho luồng nhập liệu BCTC (Hugging Face + MinerU + FastAPI):

```bash
python -m pip install -r requirements-ingestion.txt
python -m src.ingestion.app --host 127.0.0.1 --port 8501
```

Mở `http://127.0.0.1:8501` để tải file OCR từ `tinixai/ocr_annual_financials` hoặc upload PDF chạy MinerU OCR. Kết quả được lưu nguyên bản dưới `data/raw/financials/` và lập chỉ mục tại `data/raw/financials/manifest.json` (dừng tại Raw Storage, không tự động phân tích chỉ tiêu tài chính).

## Roadmap

- [x] Khảo sát, ghi nhận quyền, định nghĩa và độ phủ cho một tập chỉ tiêu vĩ mô và ngân hàng.
- [x] Xây dựng pipeline vĩ mô với historical backfill, cập nhật, chuẩn hóa, kiểm định và CSV.
- [ ] Bổ sung nguồn tự động có quyền phù hợp cho các chỉ tiêu còn thiếu, gồm dữ liệu tháng/quý hệ thống ngân hàng và hoạt động kinh tế mở rộng.
- [ ] Tích hợp snapshot BCTC ngân hàng do nhóm phụ trách vào benchmark, sau đó kiểm thử kết nối với platform.
- [x] Lưu PDF có quyền sử dụng, lập catalog, xác minh file và hỗ trợ đồng bộ có giới hạn dung lượng.
- [ ] Xây dựng database, dashboard, giao diện thư viện báo cáo và các tính năng phân tích.
- [ ] Mở rộng dữ liệu lên 27 ngân hàng, đánh giá chất lượng và phát triển Macro-to-Micro Analysis.

## Data usage

Quyền truy cập tự động, lưu trữ, xử lý, thương mại, sử dụng dữ liệu phái sinh và tái phân phối được đánh giá riêng theo nguồn. Nguồn chưa xác minh quyền không được tự động thu thập. Dữ liệu nghiên cứu và dữ liệu phục vụ thương mại cần được phân biệt theo metadata.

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

Mã nguồn của dự án được phát hành theo giấy phép [MIT License](LICENSE). Giấy phép MIT chỉ áp dụng cho source code; các bộ dữ liệu, báo cáo tài chính và kết quả OCR thuộc thư mục `data/` vẫn tuân thủ giấy phép riêng của từng nguồn gốc (World Bank `CC BY 4.0`, `tinixai/ocr_annual_financials` `CC BY-NC 4.0` research-only, NSO/SBV theo điều khoản công bố).
