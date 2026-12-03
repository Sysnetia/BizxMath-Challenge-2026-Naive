# BIZMATH V5 · nghiệm thu bản phân phối Demo-1

Bản phát hành gồm pipeline Python, SQLite, API và năm trang đọc dữ liệu đã công bố. Database dựng từ [35 tệp trong manifest](../data/metadata/platform_release_manifest.json) có 5.229 quan sát của 36 chuỗi, 27 mã ngân hàng và 118 mục trong thư viện báo cáo. MVP có 5.053 quan sát, supporting có 176.

| Kiểm tra | Kết quả |
|---|---|
| Dựng trong thư mục trống | Kiểm SHA của manifest, nạp schema 3 thành công, SQLite integrity trả `ok`. |
| Chạy lại ETL | `NO_CHANGE`, 0 hàng thay đổi. |
| API và giao diện | 25 đường dẫn OpenAPI. Đã mở năm trang với trình duyệt, kiểm tra bộ lọc, so sánh hai mã, viewport 390 px và phục hồi kết nối. |
| Phát lại hai kỳ công bố | Hai trình duyệt nhận kỳ USD/VND mới qua SSE. 21 hàng quan sát thay đổi, 0 lần tải lại trang, 0 request nhà cung cấp. |
| Phạm vi công bố | Danh mục tự quản của nhóm cung cấp 27 mã và ID nội bộ. Trường hồ sơ VSDC, dữ liệu nghiên cứu, bản gốc PDF/OCR và thông tin đăng nhập nằm ngoài bản phát hành này. |
| Dữ liệu tài chính | Cơ sở dữ liệu phân phối có 0 hàng tài chính riêng từng ngân hàng và 0 hàng benchmark. Công bố các hàng này cần bằng chứng nguồn và quyền cho từng phiên bản. |

[Kết quả kiểm thử bản phân phối](release_validation.json) · [Khởi động và phục hồi](HANDOVER.md) · [Database và API](DATABASE_HANDOVER.md) · [Bàn giao giao diện](DESIGN_HANDOVER.md)
