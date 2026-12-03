# BIZMATH V7 · Nghiệm thu phiên bản bàn giao

**READY WITH DOCUMENTED EXTERNAL LIMITATIONS.** Bản phân phối phục vụ dữ liệu kinh tế qua PostgreSQL và FastAPI. Bộ tài chính của nhóm chạy trên máy vận hành qua API xác thực. Các số đếm dữ liệu thuộc release ngày 03/12/2026. Nghiệm thu bổ sung ngày 04/12/2026 dùng cùng release.

| Hạng mục | Bằng chứng nghiệm thu |
|---|---|
| Dữ liệu kinh tế | 5.230 quan sát thuộc 36 chuỗi. MVP có 5.054 quan sát, supporting có 176. Trong tổng số có 66 quan sát ngành. 7/17 P0 đạt tần suất production, thêm 3 mục có fallback năm. |
| PostgreSQL | Writer trên Windows đã phát hành release a3e765a3 sau khi kiểm quyền và provenance của cả 5.230 quan sát. Giao dịch ghi ba hàng thay đổi. API đọc lại 5.054 quan sát MVP, 176 supporting và đúng một tỷ giá Norges ngày 03/12/2026. |
| Azure Blob và khôi phục | Snapshot 1f4612a2 có 118 mục, thêm 7 object và một manifest với tổng 5.013.782 byte. Phục hồi đã kiểm SHA-256 của 7 object tải mới và 111 object dùng lại, kế hoạch sau restore còn 0 byte. Backup PostgreSQL a3e765a3 đã lên Azure với 8 object mới, 8 object dùng lại. SHA-256 của dump tải từ Azure khớp bản đã phục hồi đủ 12 bảng. [Biên nhận backup PostgreSQL](database/blob_publication.json) · [Biên nhận snapshot macro](../data/metadata/azure_publication.json) |
| Giao diện | Đã mở năm trang bằng trình duyệt trên bản public và bản nội bộ. Đã thử lại một kỳ phát hành cũ bằng hai client SSE. Có 21 quan sát thay đổi và bộ lọc được giữ qua lần cập nhật. |
| Xác thực | Trang nghiên cứu kiểm thành viên, gói bàn giao và thời hạn phiên. Kiểm thử có truy cập ẩn danh, vé dùng một lần, đăng xuất và từ chối dùng lại. Dữ liệu nghiên cứu NHNN và tài chính nội bộ được giữ ngoài Azure và GitHub. |
| Lịch local | Windows kích hoạt lúc 22:15:01 ICT ngày 03/12. Run 385e44817324470e8da560a049d7a6a7 kết thúc PARTIAL, mã tác vụ 0. Một kỳ FX mới vào SQLite, nâng MVP local từ 5.053 lên 5.054. Bước tự động giữ bản cũ đến khi chủ dự án duyệt đúng snapshot mới và writer phát hành từ Windows. Supporting vẫn đủ 176 dòng và khớp checksum. |
| Drive | OAuth chỉ đọc đã refresh và kiểm cả hai thư mục. Thử tiếp tục một PDF sau mốc 8 MiB, đối chiếu checksum và chạy lại với 0 byte nội dung cần tải. Credential và receipt nội bộ nằm trên máy vận hành. |
| Cloud | Azure reader trên GitHub-hosted Linux đã kiểm manifest và hai object public. Danh tính staging riêng đã tải 10 kỳ Norges, ghi original cùng checkpoint và tái chạy cùng ngày với ALREADY_STAGED. [Kiểm snapshot](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/actions/runs/47136461452) · [Ghi staging](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/actions/runs/47137952780) · [Chạy lại](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/actions/runs/47138163684) |

## Mốc bàn giao trên máy riêng

| Hạng mục | Kết quả ngày 04/12/2026 và điều kiện còn lại |
|---|---|
| Designer | Gói theo commit `96ec424` có 54 tệp, 3.579.352 byte. SHA-256 của `SHA256SUMS` là `922184a0a95e2a39e626a942f528c79a16e5d3b39d79b59de463a0812121eb24`. Bản sao trên profile Windows sạch mở đủ năm trang, lần mở tiếp theo dùng lại instance. Designer mở bằng `.\BIZMATH.bat --design`. Máy vận hành có tài khoản nhóm dùng `.\BIZMATH.bat --design --mode research`. Máy thực tế của Designer chưa được thử. [Gói bàn giao và quy trình xuất](DESIGN_HANDOVER.md) |
| Drive | Google xác nhận Viewer trực tiếp trên hai thư mục. GitHub Actions chạy trên main, đổi OIDC lấy token chỉ đọc 300 giây và xác minh hai thư mục với hai request. Gate đã tắt. Chủ thư mục quản lý riêng quyền chia sẻ qua link; kiểm kê/tải nội dung con và chuyển lên Azure chờ quyền theo nguồn. [Biên nhận sau khi cấp Viewer](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/actions/runs/47179784298) |
| Tài chính và độ phủ | 10/10 tệp bàn giao khớp manifest. Trong 27 ngân hàng có 22.996 nhóm đối chiếu, với 404.273 ô có dữ liệu và 443.364 ô thiếu. Không có nhóm nào trong tám nhóm đủ quyền chuyển cloud. Catalog tài chính local có 594 tham chiếu. Đã kiểm checksum 3 PDF và 3 tệp OCR, 588 mục còn thiếu binary đã xác minh. Giá OHLC từ DNSE; một tệp giá giao dịch dùng cho định giá ghi nguồn CafeF. Checklist xin quyền cho tám nhóm ở thư mục team riêng. Gói public dùng để thiết kế. Trình diễn dữ liệu tài chính nội bộ cho ban giám khảo cần căn cứ riêng. [Ma trận nguồn, kỳ và quyền](DATA_INTEGRATION_MATRIX.md) |
| Lịch và PostgreSQL | Lúc 01:26 ICT, chưa ghi nhận run do lịch cloud tự kích hoạt, kỳ tỷ giá mới nhất vẫn là 03/12. Ngày 04/12, hai mốc dự kiến là 22:15 ICT (staging) và 22:53 ICT (kiểm tra snapshot). Chỉ chuyển writer khi lần phát hành có kỳ mới được nghiệm thu. [Trạng thái scheduler](CLOUD_ARCHITECTURE.md) |
| Azure | Chủ tài khoản xác nhận 100 USD tín dụng và ưu đãi 750 giờ B1ms, 32 GB storage, 32 GB backup mỗi tháng. Resource đang dùng B1ms, 32 GiB, spending limit bật. Giá trị CPU 7,09%, RAM 57,12%, 58 CPU credits tại mẫu kiểm tra. Truy vấn Cost Management theo meter trả HTTP 429, chưa đối chiếu được khoản thực thu hoặc ưu đãi đã áp dụng. [Đo hiệu năng và chi phí](COST_PERFORMANCE.md) |

Ba PR triển khai đã vào `main`. CI Linux chạy riêng từng PR. Các lượt đều có 0 lỗi.

| PR | Đạt | Bỏ qua | Bằng chứng |
|---|---:|---:|---|
| #35 · Mẫu đo Azure cho writer | 147 | 14 | [CI](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/actions/runs/47179353971) |
| #36 · Gói chạy độc lập cho Designer | 146 | 14 | [CI](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/actions/runs/47180321397) · [Kiểm tra runtime](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/actions/runs/47180321547) |
| #37 · Đối chiếu nguồn và độ phủ tài chính local | 147 | 14 | [CI](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/actions/runs/47180391019) |

## Bản giao cho UI/UX ngày 04/12/2026

| Phần bàn giao | Trạng thái và bằng chứng |
|---|---|
| Main và quyền vận hành | Khởi động sạch và biên nhận xoay mật khẩu PostgreSQL đã merge. Server từ chối mật khẩu cũ, ba phiên quản trị, đọc và ghi đã xác nhận kết nối sau khi đổi. [PR 29](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/pull/29) |
| Năm trang và API | Macro, ngành, screener, cổ phiếu và thư viện báo cáo đã mở từ release public trên máy local. Không có lỗi JavaScript hoặc request ngoài loopback. 10 phép đo ở 390 và 1280 px đều khớp viewport. Designer chạy `BIZMATH.bat` trên Windows với Python 3.12 và mở cả năm trang. Lần cài đầu cần quyền ghi checkout và truy cập kho package. [Hướng dẫn A–J và năm ảnh](DESIGN_HANDOVER.md) · [PR 30](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/pull/30) |
| Thư viện báo cáo | 118 ấn bản có trạng thái văn bản. 19 bản có văn bản gốc và tệp đủ quyền trên máy vận hành, 99 bản chưa có OCR được xác minh. Cả 38 phản hồi cho hai thao tác xem/tải khớp checksum. Checkout sạch chỉ hiện nút khi có bản gốc và đủ bằng chứng theo phiên bản. |
| PostgreSQL và dữ liệu | Public có 5.230 quan sát, 118 tham chiếu báo cáo và 27 mã ngân hàng. Backup cho release này đã có biên nhận. Schema dữ liệu public và ERD giữ nguyên. SQL worker là phần triển khai cho kỳ mới khi đủ điều kiện. [Bàn giao database](DATABASE_HANDOVER.md) · [Backup](database/blob_publication.json) |
| Writer tỷ giá | Replay cặp release 02–03/12 trên PostgreSQL 16 thêm một quan sát, kiểm được revision, tranh khóa, rollback và chạy lặp. Đối chiếu Azure bằng HEAD cho release hiện hành thấy 5/8 object đầu vào đã có, 3 object còn thiếu tổng 63.382 byte, envelope NO_CHANGE là 2.049 byte. Không chuyển lại release cũ. [PR 31](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/pull/31) |
| Staging → kiểm định | Entrypoint đã đọc receipt và CSV thật từ staging ngày 03/12. Parser xác nhận 10 fixing, 5.181 quan sát API khớp provenance. Chạy lại trả `NO_NEW_DATA`, không có khóa mới, không tính lại bảng downstream. Replay từ bảng đã khôi phục ngày 02/12 với state dựng lại từ archive đã thêm đúng ngày 03/12, rồi xác minh 5.181 quan sát API và 49 quan sát PDF ở hai phân vùng. Revision được kiểm riêng bằng fixture. [Lệnh vận hành](HANDOVER.md#đưa-checkpoint-tỷ-giá-cloud-qua-kiểm-định) |
| Cấp quyền và lịch | Chủ dự án đã duyệt một kỳ tỷ giá mới với tối đa 8 MiB/gói, hai lần đọc và 0,10 USD giao dịch. Việc cấp quyền được gắn với chín tên Blob cụ thể của candidate mới. Tại 01:26 ICT ngày 04/12, GitHub trả 0 run `event=schedule` trên main. Windows tiếp tục làm writer lúc 22:15 ICT. |
| Kiểm thử tại máy vận hành | Worker và trình tạo lịch đã qua kiểm thử trên PostgreSQL 16 local. Ba bài kiểm thử cho lịch một lần, gồm trường hợp giao dịch lỗi sau khi đã dùng quyền đọc, đều đạt. Bảy suite staging có 30 đạt và 4 bỏ qua. CI Linux khi tích hợp staging có 145 đạt, 14 bỏ qua, 0 lỗi. [CI PR 32](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/actions/runs/47166033652) Mốc nghiệm thu cloud cần release `UPDATED`, API/SSE trả đúng kỳ và tài nguyên nằm trong giới hạn. |
| Tài chính, Drive và Design | 10 tệp nguồn tài chính đã khớp biên nhận. Tám nhóm vẫn chờ quyền xử lý/lưu trữ cloud của chủ nguồn. Dữ liệu có quyền xem nội bộ phục vụ trong chế độ có xác thực. Google WIF đã hoạt động; ACL ghi nhận service account có Viewer trên cả hai thư mục. Đồng bộ tệp con chờ quyền nguồn. Nhóm Design còn nghiệm thu tương phản và trình đọc màn hình. [Ma trận quyền](DATA_INTEGRATION_MATRIX.md) · [Hướng dẫn quản trị Drive](drive_scheduler.md) |
| Chi phí, runtime và khôi phục | Dùng lại kiểm định Zero OpenAI, backup và restore của cùng release. Chi phí thực thu của PostgreSQL vẫn chờ billing. [Ledger](COMPLETION_LEDGER.json) · [Biên nhận vận hành](RECOVERY_GUIDE.md) |

## Kiểm thử và phạm vi triển khai

| Môi trường | Đạt | Lỗi | Bỏ qua | Bằng chứng |
|---|---:|---:|---:|---|
| Windows, PostgreSQL và kho bàn giao riêng trên máy vận hành | 137 | 0 | 0 | Suite đầy đủ chạy trong 97,06 giây. Trình duyệt mở năm trang nội bộ, xác nhận 401 khi truy cập ẩn danh, dùng lại vé hoặc dùng phiên đã đăng xuất. |
| Ubuntu, PostgreSQL 16, checkout phân phối | 126 | 0 | 11 | 11 test cần chứng từ hoặc đầu vào riêng. Trình duyệt mở năm trang và kiểm tra viewport 390 px, bộ lọc, khôi phục kết nối. [Nhật ký CI](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/actions/runs/47130734418) |

Cùng job Linux đã build Docker và kiểm toàn bộ danh sách tệp trong image dưới cấu hình read-only và không có mạng. Workflow độc lập đã đối chiếu checksum của hai CSV phát hành. PR #13 đã merge vào Demo-1, sau đó PR #14 đã merge cùng cây Git vào main. PR #12 đã đóng vì main chứa workflow có cùng checksum. [PR V7 vào Demo-1](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/pull/13) · [Kiểm tra snapshot](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/actions/runs/47130734421) · [PR workflow vào main](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/pull/12)

Máy vận hành đã kiểm tra phát hành từ nguồn đã duyệt đến Azure PostgreSQL và truy vấn lại qua FastAPI. Thư viện public có 118 tham chiếu theo phiên bản, bản nghiên cứu có thêm tham chiếu tài chính theo biên nhận của nhóm. Mã chứng khoán và metadata kinh tế đủ quyền có thể chuyển cho đội thiết kế. Chi tiết kiểm định theo mã ngân hàng nằm trong ma trận riêng của nhóm.

## Runtime và tài chính nội bộ

GitHub-hosted Ubuntu đã kiểm 56 gói phụ thuộc, dựng lại release với 5.229 quan sát trong network namespace cô lập, gọi API và đọc các trang giao diện. Lượt ETL thứ hai trả NO_CHANGE. Kiểm thử qua API nhập PDF trên Windows đọc được năm trang, sáu bảng từ bản gốc đã lưu và nhận dạng được trang scan bằng Windows OCR. [Nghiệm thu runtime Linux](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/actions/runs/47141330339)

Công cụ độ phủ trên máy nghiên cứu trả 22.996 nhóm mã, chỉ tiêu và kỳ. BCTC năm trải từ 2015 đến 2025. Có kết quả cho 7/9 định nghĩa benchmark. NIM và CAR chờ mẫu số tương thích. Chủ hạ tầng đã cho phép dùng cloud có điều kiện theo từng nguồn. Tám nhóm dữ liệu của gói hiện tại tiếp tục phục vụ thành viên được xác thực trên máy nghiên cứu. [Công cụ kiểm độ phủ](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/pull/18)

## Phần còn chờ

| Hạng mục | Điều kiện để nghiệm thu |
|---|---|
| Phát hành mới trên PostgreSQL từ cloud | Hai job Blob đã chạy qua workflow_dispatch. Chờ lần chạy do cron kích hoạt. Writer Windows tiếp tục chạy lúc 22:15 ICT. PostgreSQL đã tự đọc và kiểm định gói qua Blob. Công cụ đã tạo và kiểm đủ tám đầu vào. Lần chạy production chờ một kỳ Norges mới trong phạm vi đã duyệt. [Canary PostgreSQL](DATABASE_HANDOVER.md#canary-postgresql-đọc-trực-tiếp-azure-blob) [Chi phí và điều kiện](COST_PERFORMANCE.md) |
| Tài chính và Drive | Biên nhận hiện có cho phép thành viên xác thực xem gói trên máy nghiên cứu. Chủ dự án phê duyệt hạ tầng có điều kiện. Tám nhóm tài chính còn thiếu quyền của chủ nguồn theo phiên bản cho Azure. Chủ dự án đã xác nhận thu hồi OAuth Desktop Client cũ tại Google. Client thay thế đã đọc được hai thư mục. GitHub Actions đã kiểm tra hai bản ghi thư mục bằng danh tính Google liên kết. Cờ thử nghiệm đã tắt. Kiểm kê tệp con, đồng bộ nội dung và sao lưu cần căn cứ theo từng nguồn. [Bàn giao cho quản trị viên](drive_scheduler.md) [Phạm vi theo gói](DATA_INTEGRATION_MATRIX.md) |
| Dữ liệu và chi phí | NIM và CAR thiếu thành phần tương thích. Giá thị trường có tần suất cuối ngày. Kiểm tra meter ưu đãi và số tiền thực thu khi Azure cập nhật hóa đơn. |

## Bàn giao

- [Hướng dẫn khởi động](../README.md), [hướng dẫn vận hành](HANDOVER.md), [quyền truy cập](SECURITY_HANDOVER.md) và [khôi phục](RECOVERY_GUIDE.md).
- [Ma trận dữ liệu](DATA_INTEGRATION_MATRIX.md), [schema PostgreSQL](DATABASE_SCHEMA.sql), [ERD](DATABASE_ERD.md), [từ điển](DATA_DICTIONARY.md) và [biên nhận backup](database/blob_publication.json).
- [Tài nguyên cloud](CLOUD_ARCHITECTURE.md), [chi phí đo được và hiệu năng PostgreSQL](COST_PERFORMANCE.md). Chủ tài khoản báo số dư 100 USD. Spending limit đang bật. Dự toán B1ms cùng storage trước ưu đãi là 21,0564 USD cho tháng 730 giờ. Chi phí PostgreSQL thực thu và meter miễn phí còn chờ billing.
- Quyền đưa dữ liệu tài chính của nhóm lên cloud hoặc công bố ra ngoài vẫn cần xác nhận theo gói. NIM, CAR và các chỉ tiêu thiếu thành phần đúng định nghĩa giữ trạng thái thiếu dữ liệu.

[Checkpoint phát hành và điều kiện còn thiếu](COMPLETION_LEDGER.json) · [Bản ổn định trên main](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/pull/14)

Trên commit runtime, CI sạch Ubuntu chạy 141 test, 130 đạt, 11 bỏ qua do thiếu đầu vào riêng. 14 test Windows liên quan đến nhập PDF và replay đạt. Windows Task Scheduler hiện trỏ checkout cố định 26015f6. Lần kích hoạt kiểm bàn giao lúc 22:44 ICT có mã thoát 0, stderr rỗng và trạng thái PARTIAL. Các nguồn chưa đến hạn được bỏ qua, workbook được cập nhật, SQLite trả NO_CHANGE và PostgreSQL chờ biên nhận mới. Lịch Windows vẫn là 22:15 ICT.

Runtime đã phát hành trong [PR #20](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/pull/20). [CI PostgreSQL, trình duyệt và Docker](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/actions/runs/47141330395)

## Phát hành đã xác minh trên main

PR #22 đưa đúng snapshot 1f4612a2 vào main. Reader PostgreSQL trả release a3e765a3 với 5.230 quan sát. Chạy lại cùng release trả NO_CHANGE, 0 hàng ghi. Bản sao lưu mới được phục hồi trên máy vận hành vào PostgreSQL 16 trống và khớp cả 12 bảng. CI trên checkout phát hành chạy 141 test, 130 đạt, 0 lỗi, 11 bỏ qua do cần dữ liệu hoặc biên nhận nội bộ. [Commit phát hành](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/commit/99795dfb35cb37311f4c6578fc91da40b3d0485c) · [Kết quả CI](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/actions/runs/47144621643) · [Khôi phục](RECOVERY_GUIDE.md)

Trên máy vận hành, tác vụ Windows được kích hoạt kiểm tra lúc 23:02 ICT từ commit phát hành. Bước PostgreSQL và SQLite đều trả NO_CHANGE, collector chưa đến hạn, mã thoát 0. Run b89e8d10d41f41c6aa254cd9dd92062d còn PARTIAL do nhánh bảng BCTC chờ đầu vào. Từ GitHub-hosted Linux, OIDC đọc đúng manifest 1f4612a2 và kiểm properties của hai bảng public trên Azure. [Nhật ký kiểm chứng snapshot mới](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/actions/runs/47145608350)

Ngày 03/12, máy chạy lịch Windows đã được cập nhật lên commit 1f311bf khi tác vụ ở trạng thái Ready. Bước Drive trên đúng checkout này trả NOT_DUE với ngân sách 0 request. CI trên Linux của bản cập nhật chạy 151 test, 140 đạt, 11 bỏ qua, 0 lỗi. Lúc 23:35 ICT, truy vấn GitHub Actions của main chưa trả lượt nào có sự kiện schedule. [CI Drive](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/actions/runs/47150483548) · [Kiểm tra backup](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/pull/24)

Canary PostgreSQL chạy trực tiếp lúc 23:58 ICT ngày 03/12, mất 2,31 giây và kiểm đúng hai bảng của release a3e765a3. API public trả HTTP 200 sau bảo trì. CI cho PR #27 chạy 152 test, 140 đạt, 12 bỏ qua, 0 lỗi. Test mới cần manifest gốc và PostgreSQL local nên đã chạy riêng thành công trên máy vận hành. [Lượt CI](https://github.com/Sysnetia/BizxMath-Challenge-2026-Naive/actions/runs/47157896181) · [Bàn giao và kết quả so sánh gói](DATABASE_HANDOVER.md#canary-postgresql-đọc-trực-tiếp-azure-blob)
