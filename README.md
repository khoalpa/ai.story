# AI Audio & Video Studio

Bộ công cụ Python để kiểm tra gói truyện, dựng lời thoại và ghép video trong một
quy trình thống nhất. Dự án cung cấp ba ứng dụng có thể cài và chạy độc lập:

- **Audio** chuyển kịch bản văn bản hoặc JSON chuẩn thành giọng đọc, phụ đề, báo
  cáo chất lượng và manifest bàn giao cho Video.
- **Video** ghép audio, phụ đề và ảnh do người dùng cung cấp thành MP4 đã được
  kiểm tra đầu ra.
- **Studio** tập hợp các luồng Audio, Video và Story Studio trong một giao diện
  Streamlit duy nhất.

Story Studio và Summary Studio dùng chung `studio_core` cho dashboard trạng thái,
gate viewer, asset filter và dependency notice. Trạng thái công khai được chuẩn
hóa thành `PASS`, `FAIL`, `PARTIAL`, `NOT_VERIFIED`, `STALE`; các nhãn runtime
legacy như `COMPLETE`, `NOT_CHECKED` hoặc `INVALIDATED` chỉ được hiển thị sau khi
ánh xạ qua lớp này. Chỉnh canonical trong session làm artifact dẫn xuất hiện
`STALE` cho đến khi được dựng và kiểm định lại.
Mục workflow hiển thị lineage Graphviz dùng chung. Story theo chuỗi nguồn →
draft → canonical → image/video plan → media → package; Summary theo chuỗi
nguồn → extraction → canonical → projection → media → package. Mỗi node hiển
thị trạng thái, SHA-256, thời điểm cập nhật và lỗi. Nút trên node lỗi mở đúng
Story section hoặc Summary step để xử lý artifact liên quan.

Studio nhận kịch bản do bạn cung cấp. Video dùng ảnh có sẵn. Với gói Summary có
`summary.json` và `summary_visual_plan.json` đạt kiểm định, bạn có thể tạo ảnh qua một chương trình bên ngoài bằng lệnh dưới đây sau khi
cài dự án. Thay các đường dẫn bằng gói ZIP đã kiểm định và bộ chuyển đổi của bạn.

```powershell
ai-summary-render "stage1.zip" --output "output/media" --orientation landscape --provider-executable "C:/tools/image-adapter.exe" --pilot-count 2
```

Chương trình nhận yêu cầu JSON qua stdin, trả dữ liệu nhị phân của ảnh qua
stdout và ghi nhật ký vào stderr. Dùng `--orientation portrait` cho ảnh dọc. Chỉ dùng bộ chuyển đổi đáng tin cậy vì nó nhận cả
prompt và đường dẫn ảnh tham chiếu. Xem `ai-summary-render --help` để biết
các tùy chọn giới hạn thời gian và số lần thử.

Trong thanh bên Audio và Video, **Cơ bản** giữ nguyên giá trị đã chọn và ẩn
một số thông số kỹ thuật. Chọn **Nâng cao** để chỉnh VieNeu và đường dẫn
FFmpeg ở Audio hoặc cấu hình mã hóa và phụ đề ở Video.

## Yêu cầu

- Python 3.10, 3.11 hoặc 3.12
- FFmpeg và FFprobe có trong `PATH`
- Windows, Linux hoặc môi trường tương thích với các phụ thuộc Python của dự án

Các mô hình Audio dung lượng lớn nên được lưu ngoài repository. Đặt biến môi
trường `AI_AUDIO_MODELS_ROOT` để chỉ đến thư mục mô hình; xem
[Tài nguyên bên ngoài](docs/EXTERNAL_ASSETS.md) để biết thêm chi tiết.

## Cài đặt

Tạo và kích hoạt môi trường ảo, sau đó cài các phụ thuộc và package chính:

```bash
python -m pip install -r requirements.txt
python -m pip install -e .
```

Nếu phát triển hoặc chạy bộ kiểm tra, cài thêm công cụ dành cho lập trình viên:

```bash
python -m pip install -r requirements-dev.txt
```

Repository cũng định nghĩa ba wheel độc lập tại `packages/audio`,
`packages/video` và `packages/studio`.

## Khởi động

Trên Windows, cách nhanh nhất để mở Studio là:

```powershell
.\open_app.bat
```

Script này kiểm tra phiên bản Python và Streamlit trước khi khởi động. Sau khi
cài package, bạn cũng có thể dùng các entry point sau:

```bash
render-audio --help
render-audio-gui
render-video --help
render-video-gui
ai-studio-gui
ai-story-audit --help
```

Giao diện Studio gồm bốn không gian làm việc: **Overview**, **Audio**,
**Video** và **Story Studio**.

## Quy trình cơ bản

1. Chuẩn bị kịch bản ở dạng văn bản thuần hoặc JSON theo schema chuẩn.
2. Dùng Audio để kiểm tra kịch bản, dựng giọng đọc và phụ đề. Khi cần chuyển
   sang Video, xuất manifest `audio.video-handoff`.
3. Cung cấp audio hoặc manifest bàn giao cho Video, kèm ảnh bìa hay thư mục ảnh
   theo cảnh.
4. Dựng MP4, sau đó xem lại video, manifest kết quả và báo cáo chất lượng.

Video không tự tạo ảnh. Pillow được dùng để kiểm tra định dạng, kích thước và
mức độ sẵn sàng của ảnh trước khi dựng slideshow.

## Làm việc với kịch bản và gói truyện

Các tài liệu biên soạn chuẩn nằm trong `prompts/`, theo tên
`story_prompt_vX.Y.Z.txt`; tên tệp có thể có thêm tiền tố số như `01-`. Runtime
luôn chọn phiên bản semantic mới nhất, đồng thời ghi nhận phiên bản và SHA-256.
Studio 0.2.3 uses Story v1.1.1 and Summary v1.1.7. Summary v1.1.1 through
v1.1.6 remain bundled for compatibility. Package versions come from the embedded canonical schemas.
Summary media-stage commands require the original parent ZIP and its external
POSTZIP receipt via `--parent-receipt`.

See [release notes](docs/releases/0.2.0.md) for the reference sample and
validation scope.

## Nhịp đọc Audio

Mixer đo khoảng lặng đầu và cuối của từng đoạn tổng hợp rồi chỉ chèn phần còn
thiếu để đạt nhịp đã chọn. Preset `natural` mặc định đặt mục tiêu 550 ms giữa
hai câu, 650 ms khi đổi giọng hoặc ngôn ngữ, 800 ms khi đổi đoạn và 1200 ms khi
đổi vùng. Thẻ `[PAUSE]` và `[SILENCE]` luôn được ưu tiên. Các preset khác gồm
`compact`, `dramatic` và `off`.

## Phát triển và kiểm tra

Các bộ dữ liệu tham chiếu được khai báo trong `samples/registry.json`; mỗi bộ có
`reference-set.json` và một `set_id` ổn định. Studio cho phép chọn bộ đang dùng.
CLI chọn một bộ bằng `--set <set_id>` hoặc kiểm tra toàn bộ bằng `--all`. Biến
`AI_STORY_REFERENCE_SET` có thể đặt bộ mặc định cho automation. Bộ tham chiếu có
thể là project đã giải nén hoặc bốn archive Stage 1–4; archive phải được ghim
trong `SHA256SUMS` trước khi sử dụng.

Chạy toàn bộ cổng kiểm tra trước khi phát hành:

```bash
python scripts/check_reference_samples.py --all --require-tracked
ruff check .
mypy
pytest -q --cov=audio --cov=video --cov=studio --cov-report=term-missing:skip-covered --cov-report=xml
python scripts/run_audio_to_video_e2e.py --fixture --report e2e-report.json
python scripts/check_public_api.py
python scripts/check_dependency_direction.py
python scripts/check_standalone_architecture.py
python scripts/check_module_size_budget.py
python scripts/check_wheel_contents.py
python scripts/check_independent_wheels.py
python scripts/release_smoke.py
```

Lệnh coverage đầy đủ đo cả branch của ba package được phát hành và áp dụng
ngưỡng trong `pyproject.toml`. Các lần chạy test có mục tiêu hẹp không chịu
ngưỡng toàn cục, phù hợp cho vòng lặp phát triển nhanh.

Hai hành trình UI E2E cho Story và Summary nằm tại
`tests/integration/test_studio_authoring_ui_e2e.py`. Test bắt đầu từ thư mục
trống, tạo và chỉnh canonical, kiểm invalidation/projection, gắn media và audit,
build package, rồi mở workspace thật bằng Streamlit AppTest để phát hiện lỗi
widget hoặc session state.

Khi chủ động thay archive tham chiếu, hãy kiểm tra nội dung, cập nhật checksum
đã ghim rồi chạy lại các contract test. Loader không tự sửa checksum.

## Tài liệu liên quan

- [Tổng quan Story Studio](docs/OVERVIEW_STORY_STUDIO.md)
- [Xử lý sự cố](docs/TROUBLESHOOTING.md)
- [Di chuyển sang package độc lập](docs/MIGRATION_STANDALONE_PACKAGES.md)
- [Các API và hành vi đã ngừng dùng](docs/DEPRECATIONS.md)
- [Đồng bộ prompt với runtime](docs/PROMPT_SYNC.md)
- [Thay đổi theo nhóm](docs/CHANGE_GROUPS.md)
- [Lịch sử phát hành](CHANGELOG.md)

## Giấy phép

Dự án được phát hành theo giấy phép MIT. Xem [LICENSE](LICENSE).
