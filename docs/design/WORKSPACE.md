# BIZMATH · Workspace public cho Designer

## Mở bản nghiên cứu nội bộ

Trên máy đã cấp quyền, mở [BIZMATH-Research.bat](../../BIZMATH-Research.bat). Phiên đăng nhập của thành viên quyết định quyền đọc. Ở chế độ PostgreSQL, năm màn hình dùng bộ dữ liệu kinh tế và tài chính đã phát hành trên Azure. Trong Thư viện báo cáo, chọn bản gốc PDF hoặc kết quả OCR để mở nội dung từ Blob private. Tệp và dữ liệu tài chính chỉ được trả qua API nội bộ có xác thực.

Máy ngoài nhóm có thể sử dụng bản public theo hướng dẫn dưới đây. Nếu máy nội bộ báo lỗi kết nối, operator kiểm tra IP, reader PostgreSQL và danh tính đọc Blob trên máy phục vụ. Designer chỉ cần quyền thành viên. [Hướng dẫn vận hành](../DATABASE_HANDOVER.md)


Trên Windows có Python 3.12, mở PowerShell tại thư mục chứa `BIZMATH.bat` và chạy:

```powershell
.\BIZMATH.bat --design
```

Lần đầu launcher có thể cài dependencies vào `.venv` qua kho package của Python. Trình duyệt mở ở địa chỉ loopback dành riêng cho workspace. Ghi lại cổng của phiên. Nạp lại trang sau khi chỉnh sửa [HTML](../../frontend/index.html), [CSS](../../frontend/theme.css) hoặc [JavaScript](../../frontend/app.js). Mở `/docs` và `/openapi.json` tại cùng địa chỉ để tra cứu API. Dùng `.\scripts\platform.ps1 status --design` để tra địa chỉ và `.\scripts\platform.ps1 stop --design` để dừng. Với PowerShell chặn script, sử dụng `powershell -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\platform.ps1 stop --design`.

## Năm màn hình

| Module | Dữ liệu và tương tác cần giữ | Ảnh public |
|---|---|---|
| Tổng quan kinh tế vĩ mô | Chọn chuỗi, kỳ và tần suất. Hiển thị đúng đơn vị, độ mới, bảng và nguồn cho từng quan sát. | [Vĩ mô](macro.png) |
| Tổng quan ngành ngân hàng | Phân biệt thống kê toàn hệ thống với benchmark có mẫu, phương pháp và quyền riêng. | [Ngành](industry.png) |
| Bộ lọc và so sánh cổ phiếu | Tìm mã, chọn các cột và tối đa số mã giao diện hỗ trợ. Xếp hạng cần dòng đủ định nghĩa và kỳ tương thích. | [Bộ lọc](screener.png) |
| Phân tích và định giá cổ phiếu | Chọn ngân hàng và khoảng kỳ. Ghi rõ trạng thái thiếu dữ liệu tài chính, giá, định giá và benchmark. | [Cổ phiếu](stock.png) |
| Thư viện báo cáo | Lọc theo ấn bản, quý, năm, đơn vị và mã. Giữ nguồn, điều khoản, trạng thái OCR và trạng thái thiếu tệp. | [Thư viện](reports.png) |

Bản này chứa release public của BIZMATH với dữ liệu kinh tế, danh mục mã và catalog báo cáo. API tài chính và benchmark trả tập rỗng khi chưa có dữ liệu đủ quyền phát hành. Tệp PDF gốc ở kho vận hành riêng. Phần nội bộ dành cho tài khoản thành viên đã xác thực trên máy đã cấp quyền.

Các trang dùng [router](../../frontend/app.js), [truy vấn API và SSE](../../frontend/api.js), [component và biểu đồ](../../frontend/components.js), [module Macro, Industry, Screener](../../frontend/pages.js) và [module Stock, Reports](../../frontend/stock-reports.js). Bộ lọc nằm trên URL; giữ thao tác quay lại, phân trang và focus. Kiểm tra giao diện ở 390 và 1280 px, các trạng thái nạp, rỗng, mất kết nối, thử lại và quyền xem. Bảng dữ liệu phải đọc được khi biểu đồ thiếu giá trị.

## Kiểm tra gói

Trước khi dùng, đối chiếu SHA-256 của `SHA256SUMS` với mã do người bàn giao cung cấp riêng. Danh sách này ghi hash của từng tệp tại thời điểm xuất. `python -B -m src.platform_data.manifest verify` đối chiếu từng tệp runtime công khai trong manifest sau khi dependencies đã được cài. Việc sửa frontend sẽ làm checksum của tệp đó thay đổi. Giữ bản giao đầu tiên riêng để có thể đối chiếu khi cần.

## Từ điển dùng trong giao diện

Năm trang cùng tra `/api/v1/indicator-dictionary`. Tại địa chỉ platform đang mở, truy cập `/docs` để thử tìm theo mã, tên tiếng Việt (có hoặc không dấu), phiên bản và phương pháp. Định nghĩa, công thức, đơn vị và giải thích các biến có sẵn trong [danh mục của gói](../../data/metadata/indicator_dictionary.json).


## Workspace nghiên cứu dành cho thành viên

Trên máy đã đăng ký tài khoản và biên nhận, mở PowerShell tại checkout của nhóm và chạy `./BIZMATH.bat --design --mode research`. Launcher mở giao diện trên loopback. Đăng nhập bằng tài khoản thành viên để xem dữ liệu đã được bàn giao. Năm màn hình dùng chung từ điển tiếng Việt và các định nghĩa theo phiên bản. Hai đường dẫn API nội bộ `/api/v1/team/drive-catalog` và `/api/v1/team/finance-coverage` hỗ trợ `limit` và `offset`. API đầu trả đường dẫn, phiên bản và checksum trong danh mục Drive. API sau trả số ô có và thiếu dữ liệu theo ngân hàng, kỳ và phạm vi báo cáo. Kết nối đọc metadata sử dụng cấu hình riêng của operator. Dừng phiên bằng `./scripts/platform.ps1 stop --design --mode research`.
