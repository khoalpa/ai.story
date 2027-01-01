# Vận hành và kiểm thử ai.story

Phạm vi áp dụng là mã nguồn Studio 0.2.3, gồm Story, Summary, Audio, Video và ba wheel độc lập. Các lệnh PowerShell dưới đây chạy từ thư mục gốc repository. Phiên bản prompt và phiên bản payload được theo dõi riêng.

### Kiểm tra bản 0.2.3

- Dùng Story 1.1.1 và Summary 1.1.7. Giữ các prompt Summary 1.1.1–1.1.6 để đọc gói cũ. Không đổi số phiên bản trực tiếp trong gói.
- Gói xuất từ `ai-summary-build` dùng `summary_manifest.json`. Gói theo giai đoạn dùng `package.json` và `manifest.json`. Kiểm tra mã thoát của `ai-story-audit` trước khi chuyển bước.
- Chạy `python -m pytest -q`, `ruff check .` và `python scripts/release_smoke.py`. Ghi nhận riêng các ca thiếu ZIP tham chiếu. Script giữ lại wheel cũ trong `dist`, nên chọn đúng tệp `ai_studio-0.2.3-py3-none-any.whl` khi cài.

### Kiểm tra dựng thử từ gói SUMMARY 1.1.7

Dùng môi trường đã cài VieNeu, mô hình cục bộ, FFmpeg và FFprobe. Lệnh sau đọc hai câu thoại đầu và hai ảnh mỗi tỷ lệ từ ZIP Stage 3 hoàn chỉnh. Tệp tạm được dọn sau khi kiểm tra. Thời gian đo bao gồm khởi động tiến trình và nạp mô hình.

```powershell
$env:HF_HUB_OFFLINE = "1"
$sample = Get-ChildItem samples -Directory | Where-Object { $_.Name.StartsWith("[TDK-01]") } | Select-Object -First 1
python -m scripts.summary_render_smoke (Join-Path $sample.FullName "package.zip") tay_du_ky
```

Chạy thêm `python scripts/verify_prompt_release.py`, `mypy` và `python scripts/check_reference_samples.py --registered --require-tracked`. Git cần theo dõi dữ liệu mẫu đã đăng ký để CI dùng được khi tải kho mới.

## 1. Kiến trúc và điểm bàn giao

| Thành phần | Đầu vào | Đầu ra cần kiểm tra | Mã nguồn |
| --- | --- | --- | --- |
| Story Studio | Nguồn, draft, canonical Story, media cung cấp từ bên ngoài | Canonical, kế hoạch ảnh/video, kiểm tra tài nguyên, package | `studio/story_studio.py`, `studio/workflow_package.py` |
| Summary Studio | Nguồn, extraction, canonical Summary, media đã review | Projection, package theo stage, audit và lineage | `studio/summary_studio.py`, `studio/summary_stages.py`, `studio/summary_audit.py` |
| Audio | Kịch bản văn bản hoặc JSON, cấu hình giọng và tài nguyên âm thanh | Audio, phụ đề, báo cáo chất lượng, manifest `audio.video-handoff` | `audio/entrypoints.py`, `audio/app_api.py` |
| Video | Audio hoặc handoff, ảnh bìa hoặc ảnh theo cảnh, phụ đề nếu có | MP4, manifest kết quả và báo cáo chất lượng | `video/cli_entry.py`, `video/app_api.py`, `video/media_quality.py` |
| Catalog và package | Thư mục dự án, canonical, artifact, ZIP và bằng chứng lineage | `studio_catalog.json`, trạng thái, snapshot hoặc báo cáo kiểm tra | `studio/unified_catalog.py`, `studio/workflow_lineage.py`, `studio/package_snapshot.py` |

Story đi từ nguồn → draft → canonical → kế hoạch ảnh/video → media → package. Summary đi từ nguồn → extraction → canonical → projection → media → package. Khi chuyển Summary sang Story, lưu SHA-256 nguồn và kiểm tra `source_summary_sha256` trên liên kết. Studio nhập và kiểm tra nội dung, ảnh từ nguồn bên ngoài. Việc dùng provider dựng media qua CLI Summary cần cấu hình riêng.

| Trạng thái giao diện | Cách xử lý |
| --- | --- |
| `PASS` | Kiểm tra phạm vi của gate và lưu báo cáo tương ứng. Xem tiếp các gate bắt buộc trước khi bàn giao. |
| `FAIL` | Mở gate hoặc báo cáo, sửa artifact tại bước phát sinh và chạy lại các bước phụ thuộc. |
| `PARTIAL` | Giữ bản hiện tại để tiếp tục. Bổ sung đúng payload hoặc bằng chứng đang thiếu trước khi kiểm tra lại. |
| `NOT_VERIFIED` | Chạy kiểm tra tương ứng và lưu kết quả. |
| `STALE` | Dựng và kiểm tra lại phần dẫn xuất từ canonical hiện hành. |

`COMPLETE` là giá trị metadata ZIP được kiểm tra ở biên stage. Khi bàn giao, đối chiếu cả metadata, audit và receipt với đúng tệp ZIP.

## 2. Chuẩn bị máy vận hành

Yêu cầu Python 3.10–3.12, Streamlit từ 1.49 đến dưới 2, FFmpeg và FFprobe truy cập được từ tiến trình chạy ứng dụng. Ví dụ dưới đây dùng Python 3.11 khi tạo môi trường mới.

```powershell
py -3.11 -m venv .venv
& .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pip install -e .
python --version
ffmpeg -version
ffprobe -version
render-audio doctor --help
render-video --help
ai-studio-gui
```

Cài thêm `python -m pip install -r requirements-dev.txt` trên máy kiểm thử. Nếu chính sách PowerShell chặn activation, gọi Python và các entry point bằng đường dẫn trực tiếp trong `.venv/Scripts/`. Nếu dùng VieNeu hoặc mô hình cục bộ, cấu hình `AI_AUDIO_MODELS_ROOT` theo [tài liệu tài nguyên ngoài](EXTERNAL_ASSETS.md). Ghi lại phiên bản Python, FFmpeg, provider, preset và Git revision trong biên bản mỗi lần chạy.

## 3. Quy trình vận hành

### Story và Summary

1. Tạo thư mục riêng cho từng lần dựng. Lưu nguồn và package cha ở đường dẫn riêng, kèm checksum. Chọn preset theo loại nội dung trước khi tạo draft. Giữ canonical của các bản đã bàn giao để truy vết.
2. Nhập nguồn và tạo draft hoặc extraction. Rà soát phần dẫn nguồn, đoạn trích và bằng chứng trước khi lưu canonical. Khi thay nội dung canonical, kiểm tra các node phụ thuộc trong workflow và dựng lại phần `STALE`.
3. Tạo projection hoặc kế hoạch cảnh, sau đó gắn media đúng ID và đường dẫn. Mở media để kiểm tra ảnh, nội dung, chiều ảnh và cảnh tương ứng. Với Summary, đối chiếu từng hàng review theo `path`, `sha256`, `status`. So sánh thời lượng lời đọc, phụ đề và video ở phần kiểm tra riêng.
4. Build ra đích mới, mở lại ZIP thành phẩm để audit, rồi lưu ZIP cùng manifest, audit và receipt tương ứng. Ghi rõ bằng chứng review ngữ nghĩa, nguồn và quyền sử dụng media. Kiểm tra cấu trúc tự động chỉ xác nhận các điều kiện được validator triển khai.

### Summary theo stage

```powershell
ai-summary-stage1 .\stage1-artifacts --output .\stage1_candidate.zip
ai-summary-audit .\stage1_candidate.zip

ai-summary-stage2 .\stage1_complete.zip --output .\stage2_candidate.zip --media-root .\stage2-media --media-review .\stage2-review.json --parent-receipt .\stage1_postzip_receipt.json
ai-summary-stage3 .\stage2_complete.zip --output .\stage3_candidate.zip --media-root .\stage3-media --media-review .\stage3-review.json --parent-receipt .\stage2_postzip_receipt.json
```

Đối số Stage 1 hiện nhận thư mục artifact canonical có `package.json` với `stage: 1`. CLI đọc trạng thái từ metadata ZIP vừa tạo. Builder tạo checkpoint; audit ZIP và hoàn tất các gate độc lập trước khi dùng làm gói cha. Stage 2 dùng ZIP Stage 1 `COMPLETE` đã được audit, và Stage 3 dùng ZIP Stage 2 `COMPLETE` theo cùng quy tắc. Hai lệnh media dựng ứng viên từ inventory và review cung cấp, sau đó báo trạng thái đọc từ `package.json`. Receipt POSTZIP là tệp riêng và phải khớp SHA-256 của đúng ZIP cha, stage, phiên bản prompt trong payload và trạng thái POSTZIP `PASS`. Dùng ZIP cha nguyên byte. Khi canonical thay đổi, tạo bản Stage 1 mới và dựng lại các bản dẫn xuất. Các tên `*_complete.zip` trong ví dụ đại diện cho đầu vào đã đủ bằng chứng từ quy trình bàn giao.

### Audio → Video

1. Mở Audio, kiểm tra kịch bản và thiết lập giọng. Render thử một đoạn có lời thoại, khoảng nghỉ và phụ đề. Nghe lại đoạn nối câu, đổi giọng và chuyển cảnh trước khi render toàn bộ.
2. Xuất handoff và giữ audio, phụ đề cùng cấu trúc đường dẫn mà manifest tham chiếu. Mở Video, nhập handoff và gắn ảnh theo cảnh. Kiểm tra ảnh thiếu, ảnh lỗi giải mã và thứ tự cảnh trên màn hình readiness.
3. Render MP4 vào thư mục đích của lần chạy. Phát thử đầu, giữa và cuối. Đối chiếu thời lượng, thứ tự cảnh, độ rõ phụ đề và báo cáo media. Dùng FFprobe để ghi lại stream và thời lượng khi kiểm tra kết quả hoặc chẩn đoán lỗi.

```powershell
ffprobe -v error -show_streams -show_format -of json .\output.mp4
Get-FileHash .\output.mp4 -Algorithm SHA256
```

### Nâng cấp, sửa gói và quay lui

Giữ ZIP, receipt và checkpoint gốc trước khi nâng cấp. Cài các bản phân phối Audio, Video, Studio tương thích. Mở thư mục cha từ Catalog để kiểm tra lineage trước khi phát hành. Trong **Migration & repair snapshot**, rà soát thay đổi `CREATE`, `MODIFY`, `REMOVE` và xuất vào đích mới ngoài nguồn. Sau khi xuất, mở lại đích và xác minh inventory, bytes, manifest và lineage. Khi kết quả lỗi, quay lại bộ ZIP và receipt đã xác minh của lần trước. Chi tiết tại [hướng dẫn nâng cấp Studio 0.2](MIGRATION_STUDIO_0.2.md).

## 4. Kế hoạch kiểm thử

| Ca | Thao tác | Kết quả cần quan sát |
| --- | --- | --- |
| Story E2E | Tạo draft trong thư mục trống, lưu canonical, lập kế hoạch, gắn media và build | Workspace mở được qua AppTest, lineage có đủ bước và package mở lại được. |
| Summary E2E | Tạo canonical và projection, áp review, audit rồi build | Các gate phản ánh bằng chứng tương ứng, package thiếu payload giữ trạng thái chưa hoàn tất. |
| Invalidation | Sửa canonical sau khi đã tạo projection hoặc plan | Node dẫn xuất xuất hiện `STALE`. Sau khi dựng lại, báo cáo tham chiếu canonical mới. |
| Parent chain | Thử ZIP cha sai stage, `PARTIAL`, thiếu receipt hoặc receipt từ ZIP khác | Builder từ chối đầu vào và giữ nguyên gói cha. |
| Review media | Sửa nội dung ảnh sau khi ghi hash, đổi đường dẫn review, hoặc đặt ảnh lỗi | Trạng thái kiểm định phản ánh sai lệch của đúng artifact. |
| Bàn giao Audio → Video | Chạy fixture chuẩn, sau đó thử handoff có tệp tham chiếu bị thiếu | Fixture chuẩn pass. Trường hợp lỗi được báo trước khi công nhận đầu ra. |
| Snapshot | Tạo kế hoạch sửa, xuất đích mới và so hash nguồn trước/sau | ZIP hoặc thư mục nguồn giữ nguyên, đích có inventory khớp kế hoạch đã duyệt. |
| Prompt | Kiểm tra hai prompt đang hoạt động và hợp đồng nhúng | Đối chiếu hash và phiên bản payload với [PROMPT_SYNC.md](PROMPT_SYNC.md). |

```powershell
python -m pytest -q tests/contracts/test_summary_stages.py tests/contracts/test_workflow_lineage.py tests/contracts/test_package_snapshot.py tests/contracts/test_video_handoff_failures.py
python -m pytest -q tests/integration/test_studio_authoring_ui_e2e.py tests/smoke/test_streamlit_launchers.py
python scripts/run_audio_to_video_e2e.py --fixture --report e2e-report.json
```

Suite fixture chạy được khi chưa cấu hình bộ tham chiếu ngoài. Fixture Audio → Video kiểm tra bàn giao và render bằng dữ liệu giả lập. Muốn xác nhận provider thực tế và chất lượng giọng, chạy thêm một mẫu ngắn bằng đúng provider, giọng và preset sản xuất rồi nghe đối chiếu.

### Cổng trước khi phát hành

```powershell
python scripts/check_reference_samples.py --all --require-tracked
python scripts/verify_prompt_release.py
ruff check .
mypy
python scripts/check_security_policy.py
python -m pytest -q --cov=audio --cov=video --cov=studio --cov-report=term-missing:skip-covered --cov-report=xml
python scripts/run_audio_to_video_e2e.py --fixture --report e2e-report.json
python scripts/check_public_api.py
python scripts/check_dependency_direction.py
python scripts/check_standalone_architecture.py
python scripts/check_module_size_budget.py
python scripts/check_wheel_contents.py
python scripts/check_independent_wheels.py
python scripts/release_smoke.py
```

Kiểm tra exit code sau mỗi lệnh trước khi tiếp tục. Coverage đo branch trên ba package với ngưỡng tổng hợp 45% tại `pyproject.toml`. [CI](../.github/workflows/ci.yml) chạy nhóm kiểm tra bàn giao và API trên Windows/Ubuntu với Python 3.10–3.12, full suite Windows trên 3.11, và build wheel cùng coverage trên Ubuntu 3.11. Lưu `coverage.xml`, kết quả E2E, log audit, wheel và checksum theo cùng revision. Trước khi phát hành xác minh các gate bắt buộc đã qua cho artifact thực tế.

## 5. Xử lý sự cố

| Triệu chứng | Kiểm tra và phục hồi |
| --- | --- |
| Video báo thiếu FFmpeg hoặc FFprobe | Chạy `Get-Command ffmpeg,ffprobe` và kiểm tra phiên bản trong chính môi trường chạy Studio. Trên Windows, kiểm tra binary thực nếu PATH trỏ vào Chocolatey shim. |
| Audio không dựng được | Kiểm tra `render-audio doctor --help`, sau đó chạy doctor và render mẫu ngắn. Đối chiếu cấu hình provider, thư mục mô hình, log lỗi và đầu vào kịch bản. |
| Thiếu ZIP cha hoặc sai receipt | Đối chiếu SHA-256 với `Get-FileHash`, xác nhận stage và trạng thái trong metadata. Khôi phục cặp ZIP và receipt đúng lần xuất. |
| Audit media báo hash sai hoặc projection cũ | Dựng lại phần phụ thuộc từ canonical đang dùng, review bytes mới và build ZIP sang đường dẫn mới. |
| Kiểm tra sample báo không có dataset | Xem `samples/registry.json`. Registry trống cho phép chạy fixture, còn việc chứng nhận trên mẫu tham chiếu cần dataset được đăng ký và checksum được ghim. |
| Prompt verifier báo nhiều ZIP Summary v1.0.4 | Chạy verifier hiện hành để kiểm tra prompt. Chỉ định ZIP bằng `--summary-reference` và checksum đã ghim bằng `--summary-reference-sha256` khi cần kiểm tra mẫu. |

Biên bản sự cố nên lưu revision, lệnh và exit code, trạng thái artifact, thông báo lỗi đầu tiên, tên gate, SHA-256 đầu vào/đầu ra và đường dẫn bản sao tái hiện. Ghi rõ ca dùng fixture, dữ liệu tham chiếu hay media sản xuất.

## 6. Kết quả xác minh ban đầu trước bản sửa Summary Stage 1

| Kiểm tra trên Windows, Python 3.12.13 | Kết quả |
| --- | --- |
| AppTest và Streamlit launcher | 4 ca pass. |
| Audio → Video với fixture | Pass. Runtime dùng binary FFmpeg và FFprobe thực sau khi phát hiện Chocolatey shim. |
| Summary stages, lineage, snapshot và handoff lỗi | 20 pass, 3 fail. Cả ba lỗi nằm ở test Summary Stage 1, nơi test truyền dict hoặc tệp JSON trong khi builder nhận thư mục artifact. |
| Registry tham chiếu | Lệnh chạy thành công, registry có 0 dataset bật. |
| Xác minh bản phát hành prompt | Fail do phát hiện nhiều ZIP tham chiếu Summary Stage 1 v1.0.4. |

Kết quả trên áp dụng cho nhóm kiểm tra đã chạy. Full suite, build wheel và provider sản xuất cần kết quả riêng trước khi xác nhận phát hành.

Sau bản sửa, nhóm Summary Stage, lineage, snapshot và handoff đạt 25 ca. Kiểm tra wheel tổng hợp và bộ wheel độc lập đạt. Prompt verifier đạt với các prompt hiện hành và ZIP được chọn có đúng SHA-256, đồng thời từ chối checksum sai. Full suite trên môi trường Windows này chưa hoàn thành vì ca VieNeu bị chặn khi asyncio khởi tạo socket loopback.
