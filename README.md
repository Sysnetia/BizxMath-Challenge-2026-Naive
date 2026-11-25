# BIZMATH

**Nền tảng dữ liệu kinh tế và tài chính Việt Nam**

BIZMATH tập hợp dữ liệu kinh tế vĩ mô, dữ liệu ngành, báo cáo tài chính và dữ liệu thị trường chứng khoán để hỗ trợ nhà đầu tư cá nhân và nhà nghiên cứu tra cứu, so sánh và phân tích trên cùng một nền tảng.

Dự án được phát triển bởi Team Economics trong khuôn khổ BizxMath Challenge 2026, với định hướng mở rộng thành sản phẩm dữ liệu đa ngành. Giai đoạn đầu tập trung xây dựng MVP cho ngành ngân hàng, hướng đến 27 mã cổ phiếu và dữ liệu lịch sử từ năm 2015 đến nay, tùy theo độ phủ của từng nguồn.

> **Trạng thái:** Đang phát triển MVP. Các chức năng và kiến trúc dưới đây mô tả phạm vi dự kiến.

## Features

- **Macroeconomic Overview** — theo dõi GDP, CPI, lãi suất, tỷ giá và các chỉ tiêu tiền tệ, tín dụng.
- **Industry Overview** — tổng quan hệ thống ngân hàng và so sánh hiệu quả hoạt động qua NIM, CASA, NPL, ROA, ROE, CIR, CAR.
- **Stock Analysis & Valuation** — tra cứu BCTC, giá cổ phiếu, vốn hóa và lịch sử định giá P/E, P/B.
- **Stock Screener & Comparison** — lọc và so sánh các ngân hàng theo chỉ tiêu và khoảng thời gian do người dùng lựa chọn; hỗ trợ xuất dữ liệu khi được phép.
- **Reports Library** — tìm kiếm BCTC, báo cáo thường niên, báo cáo ngành và báo cáo vĩ mô.
- **Macro-to-Micro Analysis** *(mở rộng)* — đối chiếu các biến động kinh tế vĩ mô với hoạt động của ngành và từng ngân hàng.

<details>
<summary>Danh sách 27 mã cổ phiếu mục tiêu</summary>

VCB, CTG, BID, TCB, VPB, MBB, ACB, HDB, SHB, STB, VIB, TPB, MSB, LPB, SSB, OCB, NAB, EIB, NVB, ABB, BAB, VBB, VAB, KLB, PGB, BVB, SGB.

</details>

## Architecture

Pipeline được thiết kế để thu thập và cập nhật dữ liệu tự động. Kho báo cáo gốc được quản lý riêng với cơ sở dữ liệu phân tích, giúp người dùng tra cứu tài liệu và nhóm có thể kiểm tra hoặc trích xuất lại số liệu khi cần.

```mermaid
flowchart TD
    A["API / Excel / CSV / Web"] --> I["Data ingestion"]
    B["Báo cáo PDF / Dataset lịch sử"] --> I
    I --> R[(Raw data)]
    I --> D[(Document archive)]
    D --> P{"PDF classification"}
    P -->|Có lớp văn bản tốt| N["Native PDF parsing"]
    P -->|Scan / hỗn hợp| O["MinerU / OCR"]
    P -->|OCR có sẵn đã kiểm tra| H["Reuse OCR"]
    N --> E["Data extraction"]
    O --> E
    H --> E
    R --> V["Chuẩn hóa và kiểm định"]
    E --> V
    V -->|Đạt| S[(Database)]
    V -->|Lỗi| Q["Review / Retry"]
    Q -.-> V
    S --> G["Analytics & Valuation"]
    G --> L{"Publication gate"}
    D --> L
    L --> W["BIZMATH Platform"]
```

- **Data ingestion:** kiểm tra quyền truy cập trước khi thu thập; nạp dữ liệu lịch sử và phát hiện dữ liệu mới theo lịch công bố của từng nguồn.
- **Document processing:** phân loại PDF theo trang, OCR khi cần, nhận diện bảng và trích xuất chỉ tiêu bằng Python. Lưu kết quả OCR riêng để tái sử dụng.
- **Data storage:** lưu dài hạn các tài liệu được phép lưu giữ, không tự động xóa theo thời gian; quản lý bản điều chỉnh, chống trùng lặp và sao lưu. Database lưu số liệu chuẩn hóa cùng thông tin nguồn.
- **Automation:** scheduler và worker tự chạy các bước thu thập, OCR, kiểm định, tính toán lại chỉ số và cập nhật platform. Các job cần lưu trạng thái, hỗ trợ retry, tiếp tục sau gián đoạn và chuyển lỗi chưa xử lý được sang hàng đợi kiểm tra.

## Data sources

| Dữ liệu | Nguồn ưu tiên / đang khảo sát |
| --- | --- |
| Vĩ mô | [World Bank](https://data.worldbank.org/), [NSO](https://www.nso.gov.vn/), [NSDP](https://nsdp.nso.gov.vn/GSO-chung/), [IMF](https://data.imf.org/) |
| Ngành ngân hàng | [SBV](https://sbv.gov.vn/), thống kê chính thức, dữ liệu tổng hợp từ BCTC |
| Doanh nghiệp | Website IR của ngân hàng, công bố thông tin từ HOSE/HNX, [Vietstock](https://finance.vietstock.vn/) |
| Thị trường | API/DataFeed có cấp quyền; [Vnstock](https://www.vnstocks.com/) nếu điều khoản của thư viện và nguồn dữ liệu phù hợp |

Ưu tiên API chính thức và các file có cấu trúc trước khi sử dụng web crawling hoặc OCR. Danh sách trên là các nguồn cần khảo sát, chưa đồng nghĩa với quyền khai thác đã được xác nhận.

### Document processing resources

- [TiniX AI — OCR Annual Financials](https://huggingface.co/datasets/tinixai/ocr_annual_financials): khảo sát và nhập có chọn lọc PDF, kết quả OCR lịch sử cho các ngân hàng mục tiêu. Dataset mang giấy phép CC BY-NC 4.0; cần xác minh mục đích sử dụng và quyền đối với tài liệu gốc, tách riêng dữ liệu nghiên cứu khỏi dữ liệu thương mại.
- [MinerU](https://github.com/opendatalab/MinerU) ([Extractor](https://mineru.net/OpenSourceTools/Extractor)): công cụ dự kiến dùng để xử lý PDF scan và nhận diện bảng. Thử nghiệm CLI/API, chất lượng trích xuất, hạ tầng và giấy phép trước khi tích hợp.

## Development

Python và SQL là hướng triển khai chính. PostgreSQL, object storage và Prefect là các phương án đang cân nhắc cho lưu trữ và điều phối pipeline. Công nghệ giao diện và hạ tầng sẽ được lựa chọn dựa trên code hiện có, kết quả thử nghiệm, chi phí và khả năng bảo trì; không giới hạn dự án vào một stack cố định.

## Roadmap

- [ ] Khảo sát nguồn, quyền khai thác và độ phủ dữ liệu; thống nhất danh mục chỉ tiêu và quy chuẩn dữ liệu.
- [ ] Xây dựng kho báo cáo, database và pipeline thu thập – OCR – trích xuất trên một nhóm ngân hàng đại diện.
- [ ] Tự động hóa cập nhật vĩ mô, ngành, BCTC và dữ liệu thị trường; hoàn thiện kiểm định và tính toán chỉ số.
- [ ] Kết nối dashboard, bộ lọc, so sánh và thư viện báo cáo; kiểm thử end-to-end.
- [ ] Mở rộng dữ liệu lên 27 mã ngân hàng, đánh giá chất lượng và phát triển Macro-to-Micro Analysis.

## Data usage

Quyền thu thập, lưu trữ, xử lý và công bố được kiểm tra riêng theo từng nguồn. Nguồn chưa xác minh quyền sử dụng không được tự động khai thác; tài liệu không được phép đăng lại chỉ hiển thị thông tin và link gốc nếu được phép. Dữ liệu nghiên cứu và dữ liệu phục vụ thương mại phải được phân tách, kể cả các chỉ số phái sinh.

Mỗi số liệu cần truy xuất được về nguồn, kỳ báo cáo, ngày công bố, đơn vị, phiên bản và trang tài liệu nếu có. Không thay dữ liệu thiếu bằng 0; không trộn BCTC riêng lẻ với hợp nhất. Định giá lịch sử chỉ sử dụng thông tin đã công bố tại thời điểm định giá. Số liệu tổng hợp từ nhóm ngân hàng theo dõi cần phân biệt với thống kê toàn hệ thống.

BIZMATH phục vụ tra cứu và nghiên cứu, không đưa ra khuyến nghị mua bán chứng khoán.
