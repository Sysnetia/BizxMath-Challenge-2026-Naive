# Bàn giao giao diện BIZMATH

Badge trên đầu trang cho biết bản công khai hoặc nội bộ, kiểu database và ngày snapshot khi chạy offline. Bảng trống trên bản công khai phản ánh quyền của bản phát hành. Đối chiếu độ phủ thực tế trước khi thiết kế trạng thái thiếu. [Ma trận dữ liệu](DATA_INTEGRATION_MATRIX.md)

Trang cổ phiếu nạp danh mục chuỗi từ API, lọc theo mã, phạm vi và phiên bản định nghĩa rồi lấy lịch sử của riêng chuỗi đã chọn. Giá cuối ngày hiển thị ngày quan sát. Screener hỗ trợ xếp hạng, cận dưới/cận trên, cột tùy chọn và so sánh các mã theo cùng định nghĩa. Thư viện hiện nút tải cho PDF có bằng chứng quyền và bản gốc trên máy phục vụ. API kiểm SHA trước khi trả tệp.


Mở ứng dụng local tại [trang vĩ mô](http://127.0.0.1:8775/#/macro). Backend phục vụ HTML và ES modules cùng origin. API đọc PostgreSQL cho bản phát hành công khai và đọc SQLite khi người vận hành chọn snapshot offline. Thư mục `frontend/` chạy trực tiếp, không cần bước biên dịch, npm hoặc CDN.

## Các trang

| Đường dẫn | Quyết định người dùng có thể thực hiện | Dữ liệu API dưới /api/v1 |
|---|---|---|
| `/#/macro` | Chọn chỉ tiêu, tần suất và kỳ. Đọc quan sát mới nhất trong khoảng lọc, đơn vị, nguồn, độ mới và biểu đồ. Di chuyển qua từng nhóm 100 kỳ. | indicators, observations |
| `/#/industry` | Tra thống kê toàn hệ thống. Xem benchmark riêng theo chỉ tiêu, phương pháp và phạm vi mẫu nếu có số liệu được duyệt. | indicators, industry, benchmarks |
| `/#/screener` | Tìm trong 27 mã, chọn chỉ số xếp hạng, sắp xếp, đặt ngưỡng tối thiểu và đánh dấu mã so sánh. Nhấn mã để mở trang phân tích. | banks, screener, compare |
| `/#/stock?symbol=ABB` | Chọn ngân hàng và cửa sổ 1/3/5/10 năm. Tra giá, khối lượng, chỉ số tài chính, định giá, sự kiện và tài liệu. | banks, prices, quotes, ratios, financials, valuations, actions, reports |
| `/#/reports` | Tìm tiêu đề hoặc nhà phát hành, lọc mã, năm, quý, loại báo cáo. Mở trang công bố của tài liệu. | reports, banks |

Các trường bắt đầu và kết thúc sử dụng định dạng kỳ gốc của chuỗi, ví dụ `2023`, `2023-Q1`, `2023-01` hoặc `2023-01-31`. Mã, tần suất và giới hạn kỳ được gửi tới backend. Trạng thái lọc nằm sau dấu `#` trong URL và có thể sao chép để chia sẻ. Các thao tác tìm kiếm và sắp xếp trong danh mục chỉ thay đổi kết quả khi người dùng chọn **Áp dụng**. Báo cáo dùng kỳ tham chiếu nguồn để lọc năm và quý. Mục có kỳ năm không được tự gán quý.

## Thành phần và dữ liệu

| Thành phần | Tham số chính | Hiển thị |
|---|---|---|
| `select`, `input`, `form` | Nhãn, tên trường, giá trị, danh sách cặp giá trị–tên, callback | Selector ngân hàng/chỉ tiêu, tần suất và khoảng kỳ. Đầu kỳ sau cuối kỳ có lỗi tại form. |
| `fact` | Nhãn và giá trị | Giá trị, đơn vị, nguồn, kỳ hoặc freshness do API cung cấp. |
| `chart` | Rows, trường x/y, unit, frequency, label, bar | SVG theo trục thời gian thực hoặc cột so sánh. Số 0 là giá trị hợp lệ. Các giá trị thiếu không vẽ thành 0. |
| `table`, `paged` | Rows, danh sách cột có nhãn và field/formatter, nội dung rỗng | Bảng HTML có tiêu đề, cuộn ngang và phân trang bằng phím. |
| `sourceLink` | Đường dẫn nguồn, nhãn | Link HTTP(S) tới nhà phát hành. Trình duyệt không nhận đường dẫn tệp local hoặc token Azure. |
| `state` | Thông báo và loại trạng thái | Đang tải, dữ liệu chưa được duyệt, không có kết quả hoặc lỗi kết nối với nút thử lại. |

Bảng vĩ mô hiển thị kỳ, giá trị, đơn vị, nguồn, tần suất và trạng thái kiểm định. Benchmark dùng chỉ tiêu, kỳ, phương pháp, giá trị, đơn vị, cỡ mẫu và phạm vi. Sàng lọc xếp hạng các số đo có trong dữ liệu. Các giá trị cùng hạng có thể bằng nhau. So sánh các quan sát tài chính dạng long phải cùng kỳ, phạm vi, đơn vị và phiên bản định nghĩa. Ô trống dùng dấu gạch ngang. Bảng báo cáo trình bày tiêu đề, kỳ tham chiếu, ngày công bố, loại, đơn vị phát hành, quyền và liên kết nguồn. Khi API chưa có giá, số liệu tài chính hoặc benchmark được phép công bố, trang vẫn cho chọn mã và mô tả tập dữ liệu đang thiếu.

## Phần dành cho thiết kế

- [index.html](../frontend/index.html) chứa thanh điều hướng, thứ tự tab và bố cục khung. Mọi liên kết trang phải tiếp tục sử dụng hash router.
- [theme.css](../frontend/theme.css) định nghĩa màu, font, khoảng cách, cỡ chữ, độ rộng, màu đường biểu đồ và viền. Chỉnh `:root` để đổi theme. Breakpoint ở 650 px. Thanh điều hướng và bảng cuộn theo chiều ngang ở màn hình hẹp.
- [components.js](../frontend/components.js) chứa markup của metric, bảng, phân trang và biểu đồ. `chartStyle` quy định vùng vẽ, lề và chiều cao. CSS điều khiển nhãn, điểm và màu đường. Bảng đi cùng biểu đồ cung cấp các giá trị ở dạng văn bản.
- [pages.js](../frontend/pages.js) chứa layout trang vĩ mô, ngành, sàng lọc. [stock-reports.js](../frontend/stock-reports.js) chứa layout phân tích cổ phiếu và thư viện báo cáo. Đổi thứ tự các panel tại hai file này.
- [app.js](../frontend/app.js) quản lý điều hướng, bộ lọc từng trang, request đang chạy và thông báo SSE. [api.js](../frontend/api.js) quản lý fetch, TTL, phân trang và kết nối SSE. Khi chỉ đổi thiết kế, giữ giao thức tại hai file này.

Trạng thái freshness lấy từ bản phát hành. Trạng thái kết nối SSE chỉ cho biết trình duyệt có kết nối tới backend. Nhãn báo giá sử dụng trạng thái do API cung cấp như LIVE, DELAYED, END_OF_DAY, STALE hoặc MARKET_CLOSED khi có bằng chứng. SOURCE_UNAVAILABLE hiển thị khi chưa có báo giá phát hành. Sự kiện release làm mất hiệu lực cache cho tài nguyên tương ứng và cập nhật phần kết quả đang xem. Bộ lọc hiện tại và mã đang chọn được giữ. EventSource tự nối lại khi mạng phục hồi. Tab ẩn đóng kết nối. Trình duyệt không gọi nhà cung cấp thị trường.

## Kiểm tra trong trình duyệt

Khởi chạy backend với cơ sở dữ liệu đã nạp. Với Python Playwright và Chromium đã cài, chạy từ gốc repository.

```powershell
python frontend/tests/smoke.py --url http://127.0.0.1:8775
```

Bài kiểm tra sử dụng giá trị do API thật trả về cho trang vĩ mô. Nó truy cập năm trang, thử chọn và so sánh mã, bộ lọc rỗng, viewport 390 px, mất kết nối và phục hồi. Kết quả chạy in JSON ra stdout.


Để kiểm tra cập nhật qua SSE từ hai bộ dữ liệu Git đã công bố, chạy lệnh sau. Script tạo SQLite và API riêng trong thư mục tạm, đối chiếu hai client Chromium rồi dừng tiến trình thử nghiệm.

```powershell
python -B frontend/tests/release_replay.py --old-ref 79a2869
```

Ngày 03/12/2026, smoke test chạy trên API local mở đủ năm trang và so sánh được lựa chọn ABB/ACB. Giá trị tài chính chưa phát hành hiển thị trạng thái thiếu. Quan sát Broad Money kỳ 2022 khớp API, bộ lọc rỗng và phục hồi lỗi kết nối hoạt động, viewport 390 px vừa chiều ngang, 0 lỗi JavaScript. Replay từ hai bộ dữ liệu thật cho kết quả 21 dòng quan sát thay đổi trong ETL. Hai client cùng nhận kỳ mới của USD/VND Norges từ 27/11 lên 02/12/2026. Sau khi dừng tiến trình HTTP, ghi release trong DB tạm và khởi động lại, cả hai client nối lại, giữ chỉ tiêu và bộ lọc kỳ. Không tải lại trang, lần ETL kế tiếp trả NO_CHANGE. Bài thử không gọi nhà cung cấp và không xác nhận có dữ liệu giao dịch thời gian thực.
