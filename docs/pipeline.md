# Vận hành pipeline BIZMATH

Chạy từ gốc repository với Python 3.12. `--data-dir` trỏ tới thư mục `data` của máy vận hành. Bản checkout công khai có thể đọc và kiểm tra hai bảng platform. Đối chiếu số liệu với bản gốc cần kho raw hoặc snapshot Azure đã restore. [Định nghĩa bảng và khóa](../data/metadata/data_dictionary.md) · [Restore và truy vấn](data_sources.md)

| Lệnh sau `python -m src.pipeline` | Khi sử dụng |
|---|---|
| `status --data-dir data` | Xem nguồn đến hạn, lịch kiểm tra tiếp theo, quota, lần chạy gần nhất và hàng chờ. Ngày dự kiến nhà cung cấp công bố có thể để trống. |
| `daily --data-dir data` hoặc `update --data-dir data` | Kiểm tra nguồn đến hạn một lượt, phát hành phần vĩ mô đủ điều kiện và xử lý đầu vào tài chính thay đổi. |
| `backfill --data-dir data` | Khởi tạo lịch sử từ nguồn production đã duyệt. Dành cho lần khởi tạo có chủ đích và có ngân sách request. |
| `resume --data-dir data` | Tiếp tục run bị gián đoạn hoặc chưa xong do quota. Kiểm tra `retry_at` nếu nhà cung cấp yêu cầu đợi. |
| `reconcile --data-dir data` | Xử lý hàng chờ điều chỉnh lịch sử theo mã và chỉ tiêu dẫn xuất. Mặc định một mã gốc mỗi lượt, giới hạn bằng `reconcile_batch`. |
| `rebuild --data-dir data --request-budget 0` | Tạo lại các bảng vĩ mô từ raw API/PDF và chạy kiểm định trước khi chuyển snapshot. |
| `validate --data-dir data` | Kiểm định dữ liệu và provenance. Checkout chỉ có CSV trả `PARTIAL` kèm số dòng đối chiếu được. |
| `sync-azure --data-dir data` | Lập kế hoạch delta, kiểm tra quyền từng file và so với bốn container private. `--offline` chỉ cho giới hạn trên tính ở local. |

## Cấu hình trên máy vận hành

Đặt các lựa chọn dưới đây trong `data/raw/pipeline/config.json`. Máy chỉ đọc CSV có thể bỏ qua cấu hình. Lịch Windows gọi `daily` một lần lúc 22:15 ICT và tuân theo điều kiện nguồn điện, phiên người dùng và mạng của máy. [Google Drive và Windows Task Scheduler](drive_scheduler.md)

| Tùy chọn | Tác dụng |
|---|---|
| `request_budget` | Trần request theo lần thử. `--request-budget` ghi đè cho một lệnh. Số lần thử lại, cache hit/miss và byte phản hồi được ghi theo host. SDK Azure dùng giới hạn file/byte và biên nhận riêng. |
| `watch_team_branch`, `financial_root` | Kiểm tra gói bàn giao trên `Demo-1` sau 24 giờ hoặc dùng thư mục bàn giao local. Chỉ lấy các file có trong danh mục, kiểm Git object ID, SHA-256 và phiên bản bộ tính. Cài `requirements-financial.txt` cho nhánh này. |
| `drive_folder_ids`, `drive_max_bytes` | Hai thư mục bàn giao được duyệt và ngân sách byte cho thay đổi. Mặc định 0 byte chỉ kiểm kê. Cài `requirements-drive.txt`, thiết lập OAuth cho tài khoản chạy lịch. |
| `inventory_node`, `inventory_node_path` | Tùy chọn đường dẫn Node và thư viện cho bản Excel. Dùng exporter hiện có với `@oai/artifact-tool` và `openpyxl`. CSV là bản chuẩn. Python kiểm từng ô, bộ lọc và checksum trước khi thay Excel. |
| `azure_approved_snapshot`, `azure_max_bytes` | SHA-256 chính xác của manifest được duyệt cho lượt chuyển đã rà soát chi phí. Để trống khi chưa duyệt. Trần cho tác vụ định kỳ là 64 MiB. Cài `requirements-azure.txt` và đăng nhập Azure CLI theo cấu hình hiện có. |

## Đầu vào, thay đổi và phục hồi

| Nhánh | Đầu vào và kết quả | Điều kiện phát hành |
|---|---|---|
| Vĩ mô | API → object gốc → bảng theo mã/kỳ → kiểm định → MVP và supporting. Năm chuỗi niên giám đã dừng lấy ấn bản mới được giữ trong supporting. | Đối chiếu schema, nguồn, SHA-256, phương pháp, tần suất, partition và số quan sát. |
| BCTC/OCR | Tiếp nhận file có receipt trong `raw/financials` hoặc bản Drive có quyền xử lý gắn đúng phiên bản. Dùng bản OCR đã có hoặc đọc văn bản PDF. Dòng ứng viên lưu tên bảng/trang/dòng khi có. | Ứng viên và sai lệch vào hàng chờ. Feed công bố chính thức của các sở/ngân hàng và nguồn thị trường định kỳ cần quyền riêng. |
| Tài chính | Workbook và correction ledger → dữ liệu bank-year và tỷ số. Phiên giá, cơ sở cổ phiếu hoặc ngày công bố thay đổi → tính lại phiên/mã bị ảnh hưởng → screener và trung vị có độ phủ. | Manifest nghiên cứu và input SHA ở `raw/pipeline/financial`. Bộ tính mới của nhóm cần review digest trước khi chạy. Chín benchmark cần CSV riêng đúng hợp đồng. [Data contract](bank_benchmarks.md) |
| Azure | Chỉ xét các đường dẫn và quyền trong allowlist. Manifest tham chiếu blob theo SHA-256. | Kiểm plan, quyền và chi phí trước `--apply --cost-reviewed`. Biên nhận snapshot đã restore là căn cứ cho platform. |

Mỗi lần chạy có `run_id`, attempt, checkpoint, thời gian, kết quả từng nhánh và quota tại `raw/pipeline/runs/`. `review_queue.json` trong cùng thư mục cha chỉ tới phát hiện chi tiết. Khi nguồn lỗi, xem stage, lỗi và `retry_at`, sau đó dùng `resume` cho run có thể chạy tiếp. Khi phát hiện khoảng trống trước cửa sổ hoặc ấn bản thay đổi cần đối chiếu sâu, dùng `reconcile`. Mỗi lượt dùng lại raw hợp lệ và chỉ xử lý các chuỗi được đánh dấu trước khi qua cùng cổng kiểm định. `resume` tiếp tục hàng chờ khi còn mã.

Platform đọc `read_published_observations` để lọc mã, kỳ, nguồn, đơn vị, tần suất, nhóm và trạng thái. Hàm đọc manifest cố định cho mỗi truy vấn. Lệnh phát hành kiểm hết object trước khi đổi con trỏ. Nếu dừng giữa lúc xuất các CSV tương thích, lần tiếp theo dùng journal để hoàn tất cùng một phiên bản.

Lệnh Azure đã duyệt có thể nhận `--reuse-dir <bản-restore-trước>` để tải lại từ cloud chỉ những object thay đổi. Sau khi restore và so sánh lại remote, entrypoint ghi `metadata/azure_publication.json`. Dùng SHA của hai bảng trong biên nhận hoặc `status` để biết bản local có trùng bản cloud. Inventory ghi nhận bằng chứng tại thời điểm dựng bảng. Riêng thay đổi biên nhận cloud không tạo một lượt phát hành inventory mới.

Kiểm thử bằng `python -m unittest discover -s tests -v`. Đặt `BIZMATH_REPLAY_DATA` tới kho có các ấn bản WDI và `BIZMATH_TEST_FINANCIAL_HANDOFF` tới gói bàn giao thật để chạy replay tương ứng. Dữ liệu NHNN nghiên cứu, tài liệu Drive, correction ledger và giá cổ phiếu nội bộ nằm ngoài phạm vi đồng bộ Azure của module vĩ mô.
