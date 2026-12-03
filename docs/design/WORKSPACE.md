# BIZMATH · Workspace public cho Designer

Trên Windows có Python 3.12, mở PowerShell tại thư mục chứa `BIZMATH.bat` và chạy:

```powershell
.\BIZMATH.bat --design
```

Lần đầu launcher có thể cài dependencies vào `.venv` qua kho package của Python. Trình duyệt mở ở địa chỉ loopback dành riêng cho workspace. Ghi lại cổng của phiên. Nạp lại trang sau khi chỉnh sửa [HTML](../../frontend/index.html), [CSS](../../frontend/theme.css) hoặc [JavaScript](../../frontend/app.js). Mở `/docs` và `/openapi.json` tại cùng địa chỉ để tra cứu API. Dùng `.\scripts\platform.ps1 status --design` để tra địa chỉ và `.\scripts\platform.ps1 stop --design` để dừng. Với PowerShell chặn script, sử dụng `powershell -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\platform.ps1 stop --design`.

## Năm màn hình

| Module | Dữ liệu và tương tác cần giữ | Ảnh public |
|---|---|---|
| Macro Overview | Chọn chuỗi, kỳ và tần suất. Hiển thị đúng đơn vị, độ mới, bảng và nguồn cho từng quan sát. | [Vĩ mô](macro.png) |
| Banking Industry | Phân biệt thống kê toàn hệ thống với benchmark có mẫu, phương pháp và quyền riêng. | [Ngành](industry.png) |
| Stock Screener & Comparison | Tìm mã, chọn các cột và tối đa số mã giao diện hỗ trợ. Xếp hạng cần dòng đủ định nghĩa và kỳ tương thích. | [Screener](screener.png) |
| Stock Analysis & Valuation | Chọn ngân hàng và khoảng kỳ. Ghi rõ trạng thái thiếu dữ liệu tài chính, giá, định giá và benchmark. | [Cổ phiếu](stock.png) |
| Reports Library | Lọc theo ấn bản, quý, năm, đơn vị và mã. Giữ nguồn, điều khoản, trạng thái OCR và trạng thái thiếu tệp. | [Thư viện](reports.png) |

Bản này chứa release public của BIZMATH với dữ liệu kinh tế, danh mục mã và catalog báo cáo. API tài chính và benchmark trả tập rỗng khi chưa có dữ liệu đủ quyền phát hành. Tệp PDF gốc ở kho vận hành riêng. Phần nội bộ dành cho tài khoản thành viên đã xác thực trên máy đã cấp quyền.

Các trang dùng [router](../../frontend/app.js), [truy vấn API và SSE](../../frontend/api.js), [component và biểu đồ](../../frontend/components.js), [module Macro, Industry, Screener](../../frontend/pages.js) và [module Stock, Reports](../../frontend/stock-reports.js). Bộ lọc nằm trên URL; giữ thao tác quay lại, phân trang và focus. Kiểm tra giao diện ở 390 và 1280 px, các trạng thái nạp, rỗng, mất kết nối, thử lại và quyền xem. Bảng dữ liệu phải đọc được khi biểu đồ thiếu giá trị.

## Kiểm tra gói

Trước khi dùng, đối chiếu SHA-256 của `SHA256SUMS` với mã do người bàn giao cung cấp riêng. Danh sách này ghi hash của từng tệp tại thời điểm xuất. `python -B -m src.platform_data.manifest verify` kiểm 46 tệp runtime public sau khi dependencies đã được cài. Việc sửa frontend sẽ làm checksum của tệp đó thay đổi. Giữ bản giao đầu tiên riêng để có thể đối chiếu khi cần.
