# BIZMATH V7 · Bàn giao giao diện

## A. Sản phẩm và người dùng

BIZMATH giúp thành viên nghiên cứu kinh tế, nhóm phân tích ngân hàng và nhà đầu tư tra cứu chỉ tiêu Việt Nam, đối chiếu các ngân hàng và quay lại bằng chứng nguồn. Phạm vi MVP là 27 mã ngân hàng. Người xem công khai dùng được năm trang. Thành viên đã đăng ký có thể mở thêm các bảng tài chính được phép hiển thị trên máy nghiên cứu của nhóm.

### Bàn giao cho thiết bị Designer

Gói bàn giao hiện hành dùng commit `8bad4e7`, gồm 62 tệp, 3.652.902 byte. Đã đối chiếu SHA-256, khởi chạy bản độc lập và kiểm tra đủ năm màn hình bằng Chromium trên Windows. Với kho đã clone, dùng `python -m scripts.export_designer_workspace --revision 8bad4e7 --destination <thu-muc-moi>`, rồi chạy `BIZMATH.bat --design` trong thư mục đích. Trên máy nghiên cứu đã đăng ký, chạy `BIZMATH.bat --design --mode research` tại checkout của nhóm. [Hướng dẫn Designer](design/WORKSPACE.md)


Repository nội bộ có chứa workbook tài chính của nhóm trong lịch sử. Trên máy vận hành, chọn commit đã duyệt ở main và xuất **thư mục public riêng** vào một thư mục đích mới, ngoài mọi checkout. Chỉ giao thư mục đã xuất qua kênh và người nhận đã được chấp thuận. Gửi digest `sha256sums_sha256` theo kênh bàn giao để đối chiếu. Người nhận chạy `.\BIZMATH.bat --design` từ thư mục đó. Các bước thiết kế, kiểm tra và liên kết ảnh nằm trong [hướng dẫn đi cùng workspace](design/WORKSPACE.md).

```powershell
python -m scripts.export_designer_workspace --revision origin/main --destination $freshPublicDirectory
```

Công cụ chỉ xuất 46 tệp runtime được duyệt, manifest, hướng dẫn, năm ảnh public và SHA256SUMS từ đúng một commit. Trước khi đổi tên thư mục tạm thành bản giao, công cụ kiểm từng SHA, data contract public và danh sách đường dẫn. Profile thực thi, lịch sử Git, tài liệu gốc, credential và workbook nghiên cứu đều nằm ngoài gói.

### Mở workspace đang sửa

| Nơi làm việc | Lệnh từ thư mục gốc trên Windows | Dữ liệu và quyền |
|---|---|---|
| Máy riêng của Designer | `.\BIZMATH.bat --design` | Hệ thống dựng SQLite từ release công khai của checkout. Có dữ liệu kinh tế, danh mục 27 mã và 118 tham chiếu báo cáo. Lần đầu cần Python 3.12, quyền ghi và kết nối kho package. |
| Máy được cấp reader PostgreSQL | `.\BIZMATH.bat --design --database postgres` | Cùng API public, dùng PostgreSQL qua kết nối reader được cấp riêng và mạng đã cho phép. Cần `requirements/postgres.txt` cho môi trường Python. Chế độ này chỉ phục vụ dữ liệu đã phát hành. |
| Máy nghiên cứu đã pin đúng gói và có thành viên đăng ký | `.\BIZMATH.bat --design --mode research` | SQLite public của checkout cùng database nghiên cứu tại thư mục vận hành đã cấu hình. Phiên đăng nhập xác thực thành viên được xem các bảng cho phép. Hệ thống kiểm quyền theo từng request. |

Chế độ `--design` mở FastAPI ở địa chỉ loopback mà launcher in ra, chọn cổng còn trống và dùng lại instance của đúng **checkout và chế độ**. Thay đổi `frontend/` trong checkout này rồi nạp lại trang để thấy kết quả. Giữ trang tài liệu OpenAPI ở `/docs`. Thanh đầu trang ghi chế độ, database và định danh release. Bản công khai và bản nghiên cứu có định danh release riêng. Kiểm tra `.\scripts\platform.ps1 status --design` hoặc thêm `--mode research`. Dừng đúng workspace bằng `.\scripts\platform.ps1 stop --design` hoặc `.\scripts\platform.ps1 stop --design --mode research`.

Trên máy mới, dùng bản public và các trạng thái trống đã ghi ở mục D. Để đối chiếu số liệu tài chính thật, chủ nhóm có thể đăng ký **tài khoản riêng cho Designer** trên máy nghiên cứu đã được phép, theo biên nhận của gói. Quản trị viên trên máy đó dùng `enroll-member --member <tên>` trong launcher PowerShell và kiểm tra phạm vi quyền trước khi cho truy cập. Chuyển dataset sang thiết bị khác, kết nối từ xa và trình chiếu cho giám khảo còn cần bằng chứng quyền theo gói và đối tượng. FastAPI chỉ lắng nghe trên loopback. Desktop riêng phục vụ dữ liệu public ngay cả khi chưa có kết nối riêng vào kho nội bộ. [Bàn giao truy cập và thu hồi](SECURITY_HANDOVER.md) · [Trạng thái quyền theo nhóm dữ liệu](DATA_INTEGRATION_MATRIX.md)

**Khắc phục sự cố.** Nếu đầu trang ghi “Công khai” và bảng tài chính rỗng, xem lại chế độ trong lệnh khởi động. Nếu bản nghiên cứu báo thiếu release hoặc trả 403/503, người vận hành đối chiếu `data_dir`, database nội bộ và biên nhận hiện hành của profile. Khi session hết hạn, đăng nhập lại trên đúng hostname của workspace. Khi checkout mới chưa có cấu hình, giữ đường dẫn kho nghiên cứu trên máy đang giữ dữ liệu. Với lỗi thực thi PowerShell, mở qua `BIZMATH.bat`. [Hướng dẫn vận hành](HANDOVER.md)

Bản tham chiếu công khai có 5.230 quan sát, 36 chuỗi, 27 mã và 118 ấn bản báo cáo. Hai API `financials` và `benchmarks` trả danh sách rỗng. Bảy benchmark MVP được trình bày khi có dữ liệu đủ quyền. NIM và CAR thuộc phạm vi mở rộng. Quyền tải PDF được xét riêng cho từng ấn bản. [Ma trận dữ liệu](DATA_INTEGRATION_MATRIX.md) · [Quyền truy cập](SECURITY_HANDOVER.md)

## B. Sơ đồ điều hướng

| Trang trong thanh điều hướng | Đường dẫn | Các phần bên trong |
|---|---|---|
| Kinh tế vĩ mô | `/#/macro` | Bộ lọc, giá trị và kỳ quan sát, độ mới, diễn biến, bảng quan sát |
| Ngành ngân hàng | `/#/industry` | Thống kê toàn hệ thống, bảng quan sát, benchmark mẫu 27 mã |
| Sàng lọc và so sánh | `/#/screener` | Tìm và lọc danh mục, cột hiển thị, mã so sánh, xếp hạng và đối chiếu |
| Phân tích cổ phiếu | `/#/stock?symbol=ABB` | Báo giá, lịch sử giá, tỷ lệ, BCTC, định giá, sự kiện, benchmark, thiếu dữ liệu và tài liệu theo mã |
| Thư viện báo cáo | `/#/reports` | Tìm ấn bản, lọc kỳ và nhà phát hành, trang nguồn, ghi nguồn, điều khoản và tệp đủ quyền |

Thanh đầu trang hiển thị phạm vi dữ liệu, loại database và release rút gọn. Nhãn bản local dùng ngày tạo snapshot. Hash mang các bộ lọc đã áp dụng và có thể sao chép. Khi chuyển trang rồi quay lại trong cùng tab, router nhớ bộ lọc gần nhất cho trang đó.

## C. Luồng sử dụng

1. **Theo dõi kinh tế.** Mở Vĩ mô, chọn tần suất để thu hẹp danh mục. Chọn chỉ tiêu, nhập kỳ, nhấn **Áp dụng**. Đối chiếu giá trị với đơn vị, kỳ, độ mới và liên kết nguồn trong bảng.
2. **So sánh và tìm mã.** Trên Sàng lọc, nhập mã hoặc tên, chọn chỉ số, ngưỡng, thứ tự và các mã để so sánh. Áp dụng rồi chọn liên kết mã trong bảng để chuyển sang Phân tích với đúng ngân hàng.
3. **Đọc tài chính.** Trên Phân tích, chọn cửa sổ lịch sử. Nếu có dữ liệu, chọn đúng chuỗi theo mã chỉ tiêu, đơn vị, phạm vi và phiên bản định nghĩa. Xem ngày phiên giá, kỳ tài chính, ngày công bố và lý do thiếu nếu có.
4. **Tra cứu báo cáo.** Tìm theo tiêu đề hoặc nhà phát hành, lọc năm/quý tham chiếu, loại hoặc mã. Mở trang nguồn để đối chiếu ấn bản. Cột **OCR / văn bản** cho biết ấn bản đã có văn bản gốc, cần kiểm tra OCR hoặc chưa có OCR xác minh. **Xem PDF** mở bản gốc trong tab mới. **Tải PDF** lưu cùng tệp. Hai thao tác xuất hiện khi máy có bản gốc đủ quyền.
5. **Đăng nhập nghiên cứu.** Chạy `.\scripts\platform.ps1 start --mode research` trên máy được phép. Vé OS dùng một lần trong 90 giây hoặc tài khoản thành viên tại `/login` tạo phiên một giờ. Nhãn **Nội bộ nhóm** và nút **Đăng xuất** cho biết phiên đang dùng. Phiên hết hạn đưa trình duyệt về trang đăng nhập. [Bàn giao bảo mật](SECURITY_HANDOVER.md)
6. **Xử lý kết quả thiếu.** Bỏ bộ lọc để kiểm tra phạm vi. Nếu phần tài chính thông báo đang chờ quyền hoặc chưa đủ thành phần, đọc lý do ở panel tương ứng. Với lỗi API, dùng **Thử lại**. Form báo riêng khi đầu kỳ lớn hơn cuối kỳ.
7. **Nhận bản công bố mới.** Khi tab đang mở, trình duyệt nhận sự kiện release qua SSE, truy vấn lại phần bị ảnh hưởng và giữ bộ lọc. Tab ẩn đóng kết nối. Khi mở lại hoặc sau mất mạng, client đọc release mới nhất. Nhãn **Đã kết nối thông báo** mô tả kênh kết nối với backend.

## D. Đặc tả từng trang

Các endpoint dưới đây là GET với tiền tố `/api/v1/`. Cả năm trang có trạng thái đang nạp và lỗi tải kèm nút thử lại. Ở độ rộng 650 px trở xuống, form xếp lại, thanh điều hướng và bảng có vùng cuộn ngang. Năm ảnh ở mục I dùng chế độ công khai.

| Trang và mục tiêu | Điều khiển và tương tác | Dữ liệu, bảng và biểu đồ | Quyền, trạng thái và nghiệm thu |
|---|---|---|---|
| Vĩ mô · xác định quan sát mới nhất trong khoảng đã chọn | `frequency, code, start, end, offset`. Chọn tần suất cập nhật ngay. Áp dụng chỉ tiêu và kỳ. Phân đoạn 100 quan sát từ mới tới cũ. | `indicators, observations`. Ba thẻ cho giá trị kèm đơn vị, kỳ, độ mới. Biểu đồ theo thời gian và bảng kỳ, giá trị, đơn vị, nguồn, tần suất, kiểm định. | Lớp công khai. Trang đầu khớp kỳ và giá trị đầu tiên của API. Trang lịch sử đổi tên thẻ thành **Giá trị đầu trang**. Khoảng trống hiện thông báo, vẫn giữ điều khiển ở mobile. |
| Ngành · phân biệt hệ thống ngân hàng với mẫu công ty | Các bộ lọc kỳ và tần suất như trang Vĩ mô. Selector `benchmark` theo chỉ tiêu, phương pháp, phạm vi và đơn vị chỉ xuất hiện khi có kết quả. | `indicators, industry, benchmarks`. Chuỗi hệ thống dùng đồ thị và bảng riêng. Benchmark có đồ thị lịch sử và bảng kỳ, phương pháp, giá trị, đơn vị, số ngân hàng hợp lệ, phạm vi. | Giữ hai tiêu đề phần ở mọi kích thước. Bản công khai hiển thị thông báo thiếu benchmark. Nội bộ hiển thị kết quả theo grant. Nghiệm thu bằng một mục hệ thống có dữ liệu và trạng thái mẫu tương ứng. |
| Sàng lọc · tìm ngân hàng đủ điều kiện và đối chiếu | `search, metric, min, max, order, definition, columns, symbols`. Đánh dấu mã, chọn cột, áp dụng. Nhấn mã mở Phân tích. | `banks, screener, compare`. Bảng xếp hạng, biểu đồ cột và bảng so sánh sau khi chọn mã. Kỳ, đơn vị, phạm vi, định nghĩa và ngày công bố là cột tùy chọn. | Trong bản công khai, danh mục 27 mã vẫn dùng được. Mã thiếu giá trị hiện gạch ngang. Phạm vi chưa xác minh ngăn xếp hạng và so sánh. Kiểm tra ABB/ACB qua bàn phím, bảng cuộn và trạng thái không khớp ngưỡng. |
| Phân tích · đọc đúng chuỗi và kỳ của một mã | `symbol, years` (1/3/5/10), `priceCode, ratioCode, statementCode, valuationCode`. Cửa sổ năm tính từ kỳ mới nhất của lịch sử giá hoặc định giá. | `banks, quotes, prices, financials, ratios, valuations, actions, benchmarks, financial-series, financial-quality, reports`. Thẻ báo giá, bảng và biểu đồ theo chuỗi, sự kiện, lý do thiếu, tài liệu. BCTC và tỷ lệ dùng lịch sử của chuỗi đã chọn. | Từng panel có mô tả dữ liệu đang chờ duyệt. Báo giá thiếu hiện `SOURCE_UNAVAILABLE`. Giá EOD phải có phiên. Kiểm tra mã sau khi đi từ screener, thứ tự các panel trên mobile và thông báo khi lịch sử vượt giới hạn 3.000 bản ghi. |
| Báo cáo · tìm đúng ấn bản, kỳ và điều khoản | `search, symbol, year, quarter, type, publisher`. Nhấn Áp dụng cho danh mục đang nạp. Năm và quý theo kỳ tham chiếu. Ấn bản năm không được tự gán quý. | `reports, banks` và đường dẫn `documents/{document_id}/{version}/pdf` do API trả nếu được phép. Bảng tiêu đề, kỳ, ngày công bố, loại, nhà phát hành, quyền, trạng thái OCR/văn bản, trang nguồn, xem/tải PDF, ghi nguồn và điều khoản. | Kết quả hiển thị số ấn bản. Thiếu bản gốc đủ quyền thì hàng vẫn có trạng thái văn bản, còn cột tệp hiện dấu gạch ngang. Nghiệm thu tìm một ấn bản thật, một bộ lọc cho 0 hàng và truy cập các cột bên phải trên mobile. |

### Tra cứu chỉ tiêu, định nghĩa và công thức

Mọi trang dùng cùng danh mục qua `GET /api/v1/indicator-dictionary`. Dữ liệu phương pháp đi cùng phiên bản phần mềm. Tệp JSON UTF-8 nằm trong gói bàn giao ở [data/metadata/indicator_dictionary.json](../data/metadata/indicator_dictionary.json). Danh mục không chứa giá trị của từng ngân hàng.

| Nhu cầu | Tham số hoặc trường |
|---|---|
| Chọn đúng định nghĩa | Tra `indicator_id` hoặc lọc kết hợp `resource`, `indicator_code`, `definition_id` và `method`. Mỗi phương pháp trung bình, trung vị hoặc gia quyền của benchmark có một ID riêng. |
| Hiển thị | Dùng `name_vi`, `definition_vi`, `formula_text` và `formula_inputs`. Hai trường `name_en` và `definition_en` phục vụ tra cứu. Đơn vị và tần suất lấy từ cùng bản ghi. |
| Công thức | `indicator_type=published` có `formula_text=null`. Trường `calculation_method` mô tả cách đọc hoặc chuẩn hóa số công bố. Với chỉ tiêu tính toán, mỗi biến được giải thích trong `formula_inputs`. Nguồn phương pháp ở `source_url`. |
| Tìm và phân trang | `search` nhận từ khóa tiếng Việt có dấu hoặc không dấu. `limit` từ 1 đến 500, mặc định 50. `offset` bắt đầu từ 0. Phản hồi có `items`, `total`, `limit` và `offset`. |
| Đối chiếu dữ liệu | Bản ghi vĩ mô/ngành dùng `resource=indicators`. Bản ghi tài chính dùng `resource`, `code` và `definition_version` của quan sát. Với báo giá, dùng định nghĩa ở `prices`. Với benchmark, đối chiếu thêm `method`. Phạm vi kế toán thực tế nằm trên từng quan sát. |

Ví dụ tra cứu mẫu số của CASA gia quyền bằng `/api/v1/indicator-dictionary?resource=benchmarks&indicator_code=CASA&method=denominator_weighted_mean`. Các định nghĩa NIM được bảo tồn với trạng thái `DEFERRED_BY_MVP_SCOPE`. Quyền đọc dữ liệu chi tiết do API dữ liệu kiểm tra cho từng phiên và gói bàn giao.

## E. Thư viện thành phần

| Thành phần hiện tại | Dữ liệu và hành vi phải giữ |
|---|---|
| Masthead, thanh điều hướng và main | Brand dẫn về Vĩ mô, năm liên kết, tên trang, badge chế độ/release, trạng thái SSE và nút đăng xuất nội bộ. Bố cục hiện tại dùng thanh ngang. |
| Thẻ chỉ tiêu và KPI (`fact`) | Nhãn có thể đọc độc lập, giá trị, đơn vị hoặc ngày. Giữ phân biệt giá trị 0 với thiếu. |
| Form, tìm kiếm và bộ chọn | Nhãn cho input/select, khoảng kỳ, tần suất, mã ngân hàng, phiên bản chuỗi/định nghĩa, số, checkbox nhóm, nút Áp dụng, vùng lỗi tại form. |
| Biểu đồ chuỗi thời gian và so sánh (`chart`) | SVG có tiêu đề và nhãn, gốc thời gian thực hoặc danh mục mã, chú thích đơn vị và số quan sát, bảng số liệu đi kèm. |
| Bảng, danh mục báo cáo, phân trang | Tiêu đề cột, bảng cuộn có thể focus, trang 12 dòng mặc định và nút trước/sau có trạng thái disabled. Đơn vị trình bày của thư viện là một hàng cho mỗi ấn bản. |
| Nguồn và độ mới | Liên kết HTTP(S) an toàn, ghi nguồn/điều khoản tải PDF, kỳ quan sát, tình trạng freshness và kiểm định. |
| Tải, rỗng, lỗi, phiên đăng nhập | Vùng kết quả `aria-busy`, thông báo `status` hoặc `alert`, nút thử lại, form đăng nhập và nút đăng xuất. |

## F. Hợp đồng API

Bản tham chiếu dùng **API v1**, FastAPI **7.0**, schema SQLite công khai **3**, release **a3e765a3**. Mốc bàn giao đã merge trước thay đổi launcher là `f88dc9be65921caafc57f925c7e5bc6d7ba9fe27`. Các ảnh ở mục I dùng bản sửa CSS cho nhãn bộ lọc, với track lưới `minmax(0,1fr)` để tên chỉ tiêu dài nằm vừa viewport. Khi server local chạy, mở [Swagger UI](http://127.0.0.1:8775/docs) hoặc tải [OpenAPI JSON đang phục vụ](http://127.0.0.1:8775/openapi.json).

| Nhóm | Endpoint và hình dạng phản hồi |
|---|---|
| Phiên bản và vận hành | `health` trả `status, audience, storage, snapshot_created_at, release_id, schema_version`. `release` trả `seq, release_id, created_at, changed_rows, changed_resources`. `events` trả `text/event-stream` và hỗ trợ Last-Event-ID. `ops/status` dành riêng cho vận hành có xác thực. |
| Kinh tế, danh mục, ngành | `indicators, observations, industry, periods, freshness, source-health, banks, reports, benchmarks` dùng dạng danh sách. `banks/{symbol}` trả một object hoặc HTTP 404. |
| Tài chính và so sánh | `prices, quotes, financials, ratios, valuations, actions, shares, valuation-windows, screener, compare, financial-quality` dùng dạng danh sách. `financial-series?symbol=ABB&resource=prices` trả riêng `{items:[…]}`. |
| Ấn bản và truy cập | `documents/{document_id}/{version}/pdf` kiểm quyền đúng cặp mã/phiên bản, đầu tệp PDF, kích thước và SHA-256 trước khi gửi. Mặc định tải xuống, `?preview=true` để xem trong tab mới. `reports.items[].ocr_status` dùng `native_text` khi có bằng chứng văn bản gốc, `review_required` khi cần kiểm tra OCR, `unverified` khi chưa có bằng chứng. Chế độ nghiên cứu dùng `POST /auth/session`, `POST /auth/logout` và cookie HttpOnly, SameSite=Strict. |

Có thể thử trên máy local với [một quan sát broad money](http://127.0.0.1:8775/api/v1/observations?code=broad_money_vnd_a&limit=1), [hai mã theo ROE](http://127.0.0.1:8775/api/v1/compare?symbols=ABB%2CACB&code=roe&limit=10). Dạng phản hồi danh sách công khai khi chưa có dữ liệu được cấp quyền là `{"items":[],"total":0,"limit":10,"offset":0}` (ví dụ cấu trúc). `total` đếm kết quả trước phân trang. `limit` mặc định 50, chấp nhận 1–500. `offset` là số nguyên từ 0. `financial-series` có danh mục riêng, không có `total`.

Mỗi quan sát có mã và kỳ dạng chuỗi, giá trị số, đơn vị, tần suất, nguồn và metadata kiểm định. Bộ lọc hỗ trợ `YYYY`, `YYYY-Qn`, `YYYY-MM`, `YYYY-MM-DD`. Lấy đơn vị và phạm vi từ hàng hoặc định nghĩa. Các trường tùy chọn có thể là `null`. Danh sách tài chính trống ở HTTP 200 là trạng thái dữ liệu hợp lệ. HTTP 304 dùng cache với ETag, 401 yêu cầu đăng nhập, 403 từ chối do quyền, 404 không có mã/tệp phù hợp, 422 là tham số sai, 429 là giới hạn thử đăng nhập và 503 là database/bản phát hành/tệp tạm chưa dùng được. Client bỏ cache với `no-store`. Các phản hồi đủ điều kiện được cache 25 giây. [API và kiểm tra quyền](../src/platform_data/api.py)

## G. Hướng dẫn biểu diễn dữ liệu

- Dùng trục thời gian theo kỳ quan sát. Phân biệt kỳ báo cáo, ngày công bố và ngày tạo release. Chuỗi năm, quý, tháng, tuần có ngưỡng gián đoạn riêng. Chuỗi ngày hoặc chưa xác định tần suất vẽ các điểm riêng. Cửa sổ không có quan sát hiện thông báo. Mọi số 0 hợp lệ vẫn được vẽ.
- Một đường chỉ chứa một định nghĩa, đơn vị và phạm vi. Tỷ lệ, giá, số dư và dòng tiền phải giữ đúng đơn vị gốc. So sánh bằng cột khi các mã cùng kỳ, cùng đơn vị, phạm vi BCTC và phiên bản định nghĩa. Với benchmark, trình bày kỳ, phương pháp, cỡ mẫu thực tế và tập ngân hàng áp dụng.
- Đặt nguồn và đơn vị cạnh giá trị hoặc trong bảng kèm biểu đồ. Dùng kỳ, `LIVE`, `DELAYED`, `END_OF_DAY`, `STALE`, `MARKET_CLOSED` hay `SOURCE_UNAVAILABLE` theo bằng chứng của API. Ở trang vĩ mô, độ mới của chuỗi vẫn có thể là trạng thái của cả chuỗi khi đang xem một kỳ cũ. [Định nghĩa benchmark](bank_benchmarks.md)

## H. Bản đồ mã nguồn

| Vị trí | Phạm vi |
|---|---|
| [index.html](../frontend/index.html), [theme.css](../frontend/theme.css) | Khung trang, liên kết skip, navigation, màu, chữ, khoảng cách, breakpoint, focus. Designer có thể điều chỉnh cách trình bày. |
| [components.js](../frontend/components.js), [pages.js](../frontend/pages.js), [stock-reports.js](../frontend/stock-reports.js) | Thành phần dùng chung, bố cục trang và thứ tự panel. Đổi hình thức trong phạm vi props hiện có. Thay quy tắc kỳ, xếp hạng hay tính tương thích cần trao đổi với developer. |
| [app.js](../frontend/app.js), [api.js](../frontend/api.js) | Hash router, bộ lọc, hủy request cũ, cache, ETag, SSE, nối lại và chuyển về login. Giữ tương thích URL, hành vi tab và phiên. |
| [api.py](../src/platform_data/api.py), [access.py](../src/platform_data/access.py) | Routes, OpenAPI, quyền theo phiên, kiểm tra bản phát hành, ấn bản PDF và stream. Thay hợp đồng cần kế hoạch tương thích và ngày chuyển đổi. |
| [platform.ps1](../scripts/platform.ps1), [requirements/platform.txt](../requirements/platform.txt) | Khởi chạy, cấu hình mode/port/database và runtime. Backend sở hữu việc áp quyền, provenance và chọn dữ liệu theo release. |

## I. Ảnh giao diện công khai và kiểm chứng

Ảnh chụp toàn chiều dài từ Chromium, viewport 1280 × 900, ngày 04/12/2026 ICT. API cục bộ phục vụ SQLite tạm dựng từ các đầu vào **public** của checkout. Ảnh thể hiện chức năng đang chạy. Hai mã ở trang so sánh đều nằm trong danh mục công khai. Ảnh Thư viện lọc Niên giám thống kê. Các ảnh chỉ hiển thị dữ liệu công khai. Bản kiểm thử chạy cạnh phiên nghiên cứu và có hostname riêng.

| Vĩ mô | Ngành ngân hàng | Sàng lọc và so sánh | Phân tích cổ phiếu | Thư viện |
|---|---|---|---|---|
| [CPI so với cùng kỳ](design/macro.png) | [Mở ảnh](design/industry.png) | [Mở ảnh ABB/ACB](design/screener.png) | [Mở ảnh ABB](design/stock.png) | [Mở ảnh](design/reports.png) |

Smoke trên cùng snapshot xác nhận quan sát `broad_money_vnd_a` kỳ 2022 khớp API, chọn và so sánh được ABB/ACB, có trạng thái lọc rỗng và phục hồi qua **Thử lại**. Sau khi áp dụng bản sửa CSS, Chromium đo chiều rộng tài liệu của từng trang đúng 1280 px tại viewport 1280 × 900 và 390 px tại viewport 390 × 844. Cả năm ảnh được chụp lại ở chiều rộng 1280 px. Không có lỗi JavaScript trong smoke và không có request trình duyệt ra ngoài loopback trong lượt chụp. Kiểm chứng trước đó với hai client và hai release thật đã quan sát SSE nối lại, giữ bộ lọc và cập nhật kỳ tỷ giá mà không reload. [Smoke](../frontend/tests/smoke.py) · [Replay SSE](../frontend/tests/release_replay.py)

Đối chiếu riêng Thư viện với 118 ấn bản. Có 19 ấn bản ghi nhận văn bản gốc và 99 ấn bản chưa có OCR xác minh. Khi có kho gốc, phản hồi xem và tải của cả 19 ấn bản đủ quyền khớp SHA-256. Gói offline chỉ gồm 46 tệp manifest hiển thị đủ 118 ấn bản và giữ trạng thái văn bản. Khi thiếu tệp gốc thì endpoint PDF trả 404. Bộ lọc quý I năm 2025 trả ba hàng trong lượt kiểm thử.

Chạy lại với server công khai local đã khởi động.

```powershell
python -B frontend/tests/smoke.py --url http://127.0.0.1:8775
python -B frontend/tests/release_replay.py --old-ref 79a2869
```

## J. Phạm vi thiết kế và checklist bàn giao

Designer chủ động về layout, thứ bậc thị giác, chữ, màu, branding, hệ thống component, breakpoint và cách thể hiện tương tác. Phối hợp với developer khi đề xuất thay API/schema, công thức, quyền, tần suất, cách ghi nguồn, release, nghĩa của giá trị thiếu hoặc hành vi xác thực.

| Việc Design còn cần thực hiện | Điều kiện bàn giao |
|---|---|
| Tinh chỉnh kiến trúc thông tin, wireframe và layout dashboard | Có năm thiết kế desktop/mobile, giữ các đường dẫn, mục tiêu và trạng thái trong mục D. |
| Xây design system và thư viện component | Đủ filter, controller, bảng, chart, badge và trạng thái loading/rỗng/lỗi/hết phiên. Có ánh xạ từ thiết kế đến component trong mục H. |
| Kiểm tra khả năng tiếp cận | Duyệt năm trang bằng Tab/Shift+Tab, liên kết bỏ qua và focus rõ. Kiểm nhãn control, fieldset/legend, active nav, alert và live region bằng trình đọc màn hình. Đo tương phản theo WCAG AA và thử zoom 200%. Kiểm focus sau lọc, điều khiển phân trang, cuộn bảng trên thiết bị hẹp và bảng thay thế biểu đồ. Đã kiểm tra reflow ở 1280 và 390 px trên cả năm trang. Nhóm Design còn nghiệm thu độ tương phản và trải nghiệm bằng trình đọc màn hình. |
| Triển khai và bàn giao cho developer | So sánh các màn hình mới với ảnh công khai, chạy lại smoke/SSE, ghi lại thay đổi tương tác hoặc trường dữ liệu và kế hoạch tương thích. Database, ETL và hạ tầng có đầu mối kỹ thuật riêng. |

### Nghiệm thu workspace riêng ngày 04/12/2026 ICT

Trong profile Windows độc lập với 46 tệp runtime công khai và Python đã có phụ thuộc, `BIZMATH.bat --design` dựng snapshot 5.230 quan sát. Lượt mở tiếp theo dùng lại đúng instance. Chế độ public PostgreSQL trên máy có reader đã hiển thị đúng nhãn PostgreSQL và bảng quan sát của release `a3e765a3` qua kết nối thực. Trên máy vận hành, hai workspace Design công khai và nghiên cứu mở đồng thời ở hai cổng loopback. Chromium mở được năm trang mỗi chế độ và không gặp lỗi JavaScript. Bản nghiên cứu hiển thị BCTC, tỷ lệ, giá cuối ngày, định giá, benchmark cùng tham chiếu nguồn. Truy cập ẩn danh, dùng lại vé và yêu cầu sau đăng xuất đều trả 401. Khi gửi hostname Research của checkout khác tới cùng cổng Design, server trả 400. Bằng chứng session, giá trị tài chính và màn hình nghiên cứu thuộc phạm vi làm việc nội bộ của nhóm. Bộ ảnh trên GitHub gồm năm ảnh public. Bài thử sử dụng máy kiểm chứng của dự án. Máy riêng và danh tính cụ thể của Designer còn chờ tiếp nhận.

### Nhật ký cho nhóm Design

| Ngày ICT | Thay đổi có ảnh hưởng giao diện |
|---|---|
| 03/12/2026 | V7 có năm trang, nhãn chế độ, phiên nghiên cứu, nguồn PDF có kiểm tra, hash router, chỉ báo quote và thông báo release qua SSE. Smoke và replay hai client đã kiểm chứng các luồng chính. |
| 04/12/2026 | Chốt mốc API/schema/release và ghi rõ các trạng thái giới hạn quyền theo trang. Sửa hiện tượng tràn ngang ở bộ lọc Vĩ mô và Ngành. Chụp lại đủ năm trang công khai sau bản sửa và xác nhận reflow ở 1280/390 px. Bổ sung checklist nghiệm thu tiếp cận. Thư viện có trạng thái OCR/văn bản cho từng ấn bản và hai thao tác xem/tải PDF. |
