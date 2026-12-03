# Quyền truy cập V7

| Dữ liệu | Truy cập đã kiểm tra | Điều kiện cho phạm vi rộng hơn |
|---|---|---|
| Macro công khai | Bản phát hành do Python kiểm nguồn, quyền theo chỉ tiêu, checksum và khóa quan sát. Reader PostgreSQL được đọc các bảng và view đã cấp. | Mỗi nguồn mới cần biên nhận phù hợp với hiển thị, tái phân phối và lưu cloud. |
| Tài chính Tấn/Quỳnh | Máy vận hành, thành viên đã xác thực và gói đúng SHA. API kiểm quyền trước truy vấn và kiểm lại sau khi đọc từ SQLite riêng. | Trình chiếu, xuất qua API công khai hoặc xử lý/lưu trên Azure cần căn cứ riêng. |
| NHNN và RAW/OCR Drive | Kho nghiên cứu và đối soát local. Quyền Viewer Drive giới hạn theo hai gốc được duyệt trong connector. | Biên nhận chính chủ theo tệp, phiên bản và mục đích. |
| Bản gốc PDF công khai | API đối chiếu edition, quyền, hash catalog của release và SHA PDF trước khi trả bytes. Thư viện ghi nguồn và dẫn đến giấy phép. | Tệp chưa đủ bằng chứng chỉ mở được trang nguồn khi có liên kết. |

## Thành viên và phiên

Chạy công cụ đăng ký tài khoản dưới quyền người quản trị của máy nghiên cứu. Danh sách thành viên cục bộ nằm ngoài repo. Mật khẩu được băm bằng scrypt và salt ngẫu nhiên. Người dùng hệ điều hành đã được đăng ký có thể mở trang bằng vé một lần. Cookie phiên là HttpOnly, SameSite=Strict. Launcher dùng host loopback riêng cho nghiên cứu và tắt proxy headers. Truy cập từ xa cần thiết kế HTTPS và xác thực tổ chức trước khi mở listener. Khi thu hồi tài khoản trong danh sách, request kế tiếp phải đăng nhập lại. Khi gói bàn giao đổi phiên bản, cấp lại biên nhận cho đúng SHA sau khi xét quyền. Đồng bộ gói đã thu hồi làm rỗng phần số liệu đang phục vụ.

Trên Windows, script đọc credential PostgreSQL theo vai trò từ thư mục riêng của người dùng, dựa trên DPAPI. Firewall Azure giới hạn một địa chỉ IPv4 của máy vận hành. Đăng nhập PostgreSQL qua TLS xác minh hostname và CA. Role quản trị chỉ dùng cho migration và phục hồi. Thu hồi quyền thành viên trên máy và quyền nhà cung cấp khi rời nhóm.

Người quản trị đăng ký gói mới bằng `python -m src.platform_data.ops pin-grant --snapshot <sha256-goi>` sau khi kiểm tra biên nhận và phạm vi cho phép. Dùng `python -m src.platform_data.ops remove-member --member <ten>` để thu hồi quyền thành viên. Thư mục chứa SQLite nghiên cứu và tệp WAL dùng ACL cho tài khoản vận hành, SYSTEM và Administrators trên Windows hoặc quyền thư mục 0700 trên POSIX. Các tệp bàn giao gốc vẫn do chủ dữ liệu quản lý.

## Drive và cloud

Ngày 03/12/2026, chủ dự án xác nhận đã thu hồi OAuth Desktop Client cũ tại Google. Lúc 23:18 ICT, máy vận hành dùng client thay thế để refresh và kiểm tra đúng hai thư mục qua ba request. Lượt chạy ngay sau đó trả `NOT_DUE`. Khi thay grant, tác vụ kiểm tra lại hai thư mục trước khi dùng lại biên nhận. Người vận hành cần theo dõi trạng thái External/Testing. Với Drive scope, refresh token của External/Testing thường hết hạn sau bảy ngày. Khi xử lý cloud được phép, ưu tiên Viewer cho đúng hai thư mục và danh tính liên kết ngắn hạn. Tách quyền xử lý cloud khỏi quyền impersonation. [Quản lý client](https://support.google.com/cloud/answer/15549257) · [Chính sách refresh token](https://developers.google.com/identity/protocols/oauth2#expiration)

Các job trên pull request chỉ đọc checkout. Azure so khớp chủ thể OIDC của repo, nhánh main và workflow cụ thể cho từng danh tính. Quyền Blob giới hạn theo prefix. Job writer PostgreSQL cần environment riêng và runner có đường mạng đã duyệt. [Cấu hình cloud](CLOUD_ARCHITECTURE.md)

Ngày 04/12/2026 ICT, người vận hành xoay mật khẩu quản trị PostgreSQL qua kết nối TLS xác minh chứng thư bằng libpq PQchangePassword. Server chấp nhận mật khẩu mới và từ chối mật khẩu cũ. Sau khi thay tệp DPAPI, ba phiên độc lập với vai trò quản trị, đọc và ghi đều chạy thành công SELECT 1. Biên nhận chi tiết lưu ngoài Git trong kho vận hành riêng. Phạm vi quyền và lịch phát hành giữ nguyên.
