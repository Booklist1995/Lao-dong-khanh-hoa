# Ứng dụng Theo dõi Tin tức Lao động & An sinh Khánh Hòa

## Hướng dẫn đưa lên điện thoại (5 phút, miễn phí)

1. Tạo một **Repository** mới trên GitHub (chế độ Public để bật GitHub Pages miễn phí).
2. Tải toàn bộ các tệp trong thư mục này (bao gồm thư mục ẩn `.github/workflows/update.yml`, `khanh_hoa_labor_monitor.py`, `index.html`) lên Repository.
3. Vào **Settings → Pages**: ở mục *Source*, chọn `Deploy from a branch`, chọn nhánh `main` và thư mục `/ (root)` rồi bấm **Save**.
4. Vào tab **Actions** trên GitHub, chọn workflow *Cap nhat tin tuc Lao dong Khanh Hoa* → bấm **Run workflow** để chạy quét lần đầu tiên.
5. Mở đường dẫn GitHub Pages trên điện thoại và chọn **Thêm vào Màn hình chính** (Safari trên iPhone hoặc Chrome trên Android).

## Bật cảnh báo khẩn cấp qua Telegram (Tùy chọn)

1. Nhắn `/newbot` cho `@BotFather` trên Telegram để lấy `TELEGRAM_BOT_TOKEN`.
2. Lấy `TELEGRAM_CHAT_ID` của bạn (hoặc nhóm công tác) qua `@userinfobot`.
3. Trên GitHub, vào **Settings → Secrets and variables → Actions → New repository secret**, thêm 2 biến `TELEGRAM_BOT_TOKEN` và `TELEGRAM_CHAT_ID`.
4. Hệ thống sẽ tự động gửi tin nhắn Telegram ngay khi phát hiện tin mới đạt ngưỡng **KHẨN CẤP (≥75 điểm)** và tự bỏ qua các tin đã gửi trước đó.
