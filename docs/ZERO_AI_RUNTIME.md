# Chạy BIZMATH độc lập với dịch vụ AI thương mại

Python, SQL và JavaScript phục vụ bản phát hành. ETL đọc CSV cùng biên nhận, kiểm định và cập nhật database theo giao dịch. API và năm trang web đọc release này. Các connector trực tuyến trao đổi với nhà cung cấp dữ liệu, Drive hoặc Azure trong phạm vi quyền của tác vụ.

| Đường xử lý | Cách thực thi và kiểm tra |
|---|---|
| Phát hành và API | Script dựng lại database tạm từ các bảng phát hành, chạy ETL lần hai, truy vấn quan sát và mở các route giao diện. Nó dùng thư mục người dùng trống và loại credential khỏi môi trường. Guard ghi nhận mọi lần thử mở kết nối ngoài hoặc khởi động tiến trình con. |
| PDF mới | pdfplumber đọc văn bản và bảng. Trang scan dùng Windows OCR hoặc Tesseract cục bộ khi đã cài gói ngôn ngữ. Trang không đọc được vào diện rà soát. Kết quả MinerU lịch sử vẫn có thể đọc từ kho nội bộ. |
| Inventory và từ điển | openpyxl ghi workbook từ CSV hoặc catalog PostgreSQL. Pipeline đối chiếu từng ô trước khi chấp nhận. Thử với inventory 165 dòng × 93 cột cho kết quả UPDATED rồi NO_CHANGE; từ điển tái tạo 144 trường. |
| Môi trường chạy | CI cài các profile requirements, chạy pip check và duyệt dependency trực tiếp, bắc cầu và extras. Job Linux hạ quyền và tắt egress bằng network namespace. Phép thử kết nối đối chứng phải thất bại trước khi ETL và API chạy. |

Từ gốc checkout có dependencies platform, chạy kiểm thử phát hành bằng lệnh sau.

~~~shell
python -I -B scripts/verify_independent_runtime.py
~~~

Windows đã trả 5.229 quan sát, NO_CHANGE ở lần chạy lại và 0 lần thử kết nối ra ngoài trong quá trình dựng và đọc release. Kiểm thử cô lập dùng dữ liệu công khai đã lưu. Việc lấy dữ liệu mới từ nhà cung cấp và xác thực cloud có biên nhận riêng. [Workflow Linux](../.github/workflows/runtime-independence.yml) · [Sổ nghiệm thu](COMPLETION_LEDGER.json)

Kiểm tra qua giao diện nhập đã đọc đủ 5 trang và 6 bảng của một PDF World Bank đã lưu. Một trang scan dùng để kiểm thử đã cho đúng văn bản qua Windows.Media.Ocr. Gói tài nguyên của dự án gồm Storage, PostgreSQL và hai managed identity. Audit file Python, JavaScript, requirements, Dockerfile và workflows đã loại dependency MinerU kéo theo OpenAI SDK và công cụ xuất Excel gắn với môi trường phát triển.
