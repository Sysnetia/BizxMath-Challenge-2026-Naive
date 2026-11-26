# BIZMATH

**Nền tảng dữ liệu kinh tế và tài chính Việt Nam**

BIZMATH tập hợp dữ liệu kinh tế vĩ mô, dữ liệu ngành, báo cáo tài chính và dữ liệu thị trường chứng khoán để hỗ trợ nhà đầu tư cá nhân và nhà nghiên cứu tra cứu, so sánh và phân tích trên cùng một nền tảng.

Dự án được phát triển bởi Team Economics trong khuôn khổ BizxMath Challenge 2026, với định hướng mở rộng thành sản phẩm dữ liệu đa ngành. Giai đoạn đầu tập trung xây dựng MVP cho ngành ngân hàng, hướng đến 27 mã cổ phiếu và dữ liệu lịch sử từ năm 2015 đến nay, tùy theo độ phủ của từng nguồn.

> **Trạng thái dự án:** Đang phát triển MVP. Hiện đã có pipeline dữ liệu vĩ mô, CSV chuẩn hóa, metadata và hợp đồng tổng hợp benchmark ngân hàng. Dashboard, database ứng dụng và các tính năng nghiên cứu cổ phiếu chưa được triển khai trong repository.

## Features

- **Macroeconomic Overview — pipeline dữ liệu đã triển khai:** Thu thập và chuẩn hóa các chuỗi GDP, CPI, tỷ giá, thương mại, nợ xấu theo phạm vi IMF FSI, cùng một số lãi suất và dữ liệu tiền tệ. Dataset có tần suất năm, quý, tháng và một số ngày sự kiện. Chưa có dashboard.
- **Industry Overview — dữ liệu một phần, benchmark đang chờ đầu vào:** Đã có số liệu tổng hợp hệ thống về tín dụng, tiền gửi và một số mốc tổng tài sản cùng tỷ lệ nợ xấu. Đã có hàm tổng hợp NIM, CASA, NPL, ROA, ROE, CIR, CAR, tăng trưởng tín dụng và tiền gửi cho mẫu ngân hàng BIZMATH. Benchmark thực tế cần snapshot chỉ tiêu đã kiểm định từ nhóm phụ trách BCTC.
- **Stock Analysis & Valuation — dự kiến:** BCTC, giá cổ phiếu, vốn hóa và định giá lịch sử chưa được triển khai.
- **Stock Screener & Comparison — dự kiến:** Giao diện lọc, so sánh và xuất dữ liệu chưa được triển khai.
- **Reports Library — dự kiến:** Kho tài liệu và chức năng tra cứu chưa được triển khai.
- **Macro-to-Micro Analysis — mở rộng dự kiến:** Đối chiếu biến động vĩ mô với hoạt động ngành và từng ngân hàng chưa được triển khai.

<details>
<summary>Danh sách 27 mã cổ phiếu mục tiêu</summary>

VCB, CTG, BID, TCB, VPB, MBB, ACB, HDB, SHB, STB, VIB, TPB, MSB, LPB, SSB, OCB, NAB, EIB, NVB, ABB, BAB, VBB, VAB, KLB, PGB, BVB, SGB.

</details>

## Architecture

Kiến trúc tổng thể dưới đây mô tả định hướng dự án. Hiện module dữ liệu vĩ mô đã triển khai phần API/sổ nguồn → lưu phản hồi API được phép → chuẩn hóa và kiểm định → CSV. Việc xử lý PDF/OCR, database nền tảng và publication gate tổng thể vẫn là định hướng, chưa được triển khai.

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
    PDF["Báo cáo / tài liệu"] -. cần đánh giá quyền và xử lý .-> E["Trích xuất tài liệu / OCR"]
    E -. định hướng .-> V
```

- **Data ingestion:** API World Bank Indicators có backfill và cập nhật; số liệu niên giám, quyết định và báo cáo NHNN đã kiểm tra thủ công được ghi trong các sổ cục bộ có version trong Git.
- **Document processing:** MinerU/OCR được khảo sát trong định hướng dự án. Chưa có OCR pipeline tích hợp.
- **Data storage:** Dataset chuẩn hóa lưu dạng CSV dài tại `data/processed/`. Cache phản hồi API lưu cục bộ tại `data/raw/macro/` và bị loại khỏi Git. Chưa có database ứng dụng hoặc kho tài liệu PDF.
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

- [TiniX AI — OCR Annual Financials](https://huggingface.co/datasets/tinixai/ocr_annual_financials): tài nguyên khảo sát, giấy phép CC BY-NC 4.0. Chưa nhập vào dữ liệu sản phẩm.
- [MinerU](https://github.com/opendatalab/MinerU) ([Extractor](https://mineru.net/OpenSourceTools/Extractor)): công cụ dự kiến đánh giá cho PDF scan và nhận diện bảng. Chưa tích hợp vào pipeline.

## Development

Python là ngôn ngữ triển khai module hiện có. Repository hiện chưa khai báo dependency ngoài trong `requirements.txt`. Pipeline dùng API World Bank và các registry đi cùng repository. Kết nối dashboard, database hoặc hạ tầng cloud chưa được cấu hình.

Từ thư mục gốc repository, chạy backfill lịch sử và kiểm thử như sau:

```bash
python -m src.data_collection.macro_collector backfill
python -m unittest discover -s tests -v
```

Cập nhật dữ liệu mới:

```bash
python -m src.data_collection.macro_collector update
```

Chạy tiến trình cập nhật local lúc 08:00 giờ Việt Nam:

```bash
python -m src.data_collection.macro_collector daily
```

Lệnh `daily` cần chạy liên tục trên máy. Hướng dẫn chi tiết, ý nghĩa test raw cache và cách tích hợp nằm trong [docs/data_sources.md](docs/data_sources.md). Định nghĩa, phạm vi và quyền sử dụng của từng chuỗi nằm trong [data dictionary](data/metadata/data_dictionary.md). Hợp đồng dữ liệu đầu vào và phương pháp benchmark nằm trong [docs/bank_benchmarks.md](docs/bank_benchmarks.md).

## Roadmap

- [x] Khảo sát, ghi nhận quyền, định nghĩa và độ phủ cho một tập chỉ tiêu vĩ mô và ngân hàng.
- [x] Xây dựng pipeline vĩ mô với historical backfill, cập nhật, chuẩn hóa, kiểm định và CSV.
- [ ] Bổ sung nguồn tự động có quyền phù hợp cho các chỉ tiêu còn thiếu, gồm dữ liệu tháng/quý hệ thống ngân hàng và hoạt động kinh tế mở rộng.
- [ ] Tích hợp snapshot BCTC ngân hàng do nhóm phụ trách vào benchmark, sau đó kiểm thử kết nối với platform.
- [ ] Xây dựng database, dashboard, thư viện báo cáo và các tính năng phân tích khi các module tương ứng được triển khai.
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
