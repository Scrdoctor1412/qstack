# QStack 0.1.0

QStack chạy luồng **ticket → tiêu chí chấp nhận → code → review độc lập → gate**. Git và SQLite giữ checkpoint, diff và evidence. Bạn dùng Claude Code, Codex hoặc Antigravity trong phiên tương tác đang có. Bản 0.1.0 giữ tên lệnh `lqh` và tên gói Python `lean-quality-harness`.

## Cài đặt

Yêu cầu Python từ 3.10, Git từ 2.31, và repo đã có commit. Dùng `py -3` thay `python` nếu máy Windows đang dùng Python Launcher.

```sh
git clone https://github.com/Scrdoctor1412/qstack.git
cd qstack
python -m pip install .
cd /path/to/project
lqh install
```

Nếu dùng gói ZIP 0.1.0, bạn có thể cài offline bằng `python -m pip install dist/lean_quality_harness-0.1.0-py3-none-any.whl` từ thư mục đã giải nén. Nếu launcher chưa có trên PATH, dùng `python -m lqh`. Cài adapter trước khi chốt baseline cho ticket. Nếu commit adapter vào repo, đặt chúng trong một commit thiết lập riêng để diff nghiệp vụ dễ review. Installer giữ nguyên file trùng tên có nội dung khác và báo đường dẫn đó. Có thể chọn `lqh install --provider codex`, `claude` hoặc `antigravity`.

| Agent | Nơi cài | Gọi review |
| --- | --- | --- |
| Claude Code | `.claude/skills/` | `/lqh-review R1234` |
| Codex | `.agents/skills/` | `$lqh-review` kèm ID ticket |
| Antigravity | `.agents/skills/` | `/lqh-review` kèm ID ticket |

Mở cùng Git worktree để các agent đọc chung checkpoint của một ticket. Nếu client chưa hiển thị lệnh, yêu cầu agent đọc `.lqh/playbook/review.md` và dùng CLI trực tiếp. Dùng worktree riêng cho mỗi ticket để tránh đưa thay đổi không liên quan vào diff.

## Ticket Redmine đến gate

1. Đặt `LQH_REDMINE_URL` là HTTPS base URL và `LQH_REDMINE_API_KEY` trong môi trường cục bộ. Giữ prefix nội bộ trong URL nếu có. Chạy `lqh run R1234 --redmine 1234 --author author-session-1`. Đọc một bản export qua `--redmine 1234 --issue-json /path/to/issue.json` hoặc dùng `--ticket /path/to/ticket.md`. Nếu đã commit thay đổi ticket, chọn baseline là tổ tiên của HEAD, ví dụ `--base origin/main`.
2. Dùng `lqh-investigate` để đọc ticket và ghi acceptance criteria. Mỗi AC cần nguồn, hành vi quan sát được và ít nhất một check. Ghi bằng `lqh contract R1234 /path/to/contract.json`.
3. Dùng `lqh-design` rồi `lqh-implement`. Lưu ghi chú bằng `lqh checkpoint R1234 design /path/to/design.md` hoặc `lqh checkpoint R1234 implementation /path/to/handoff.md`.
4. Chạy từng check theo đúng executable và argv đã khai báo, ví dụ `lqh check R1234 queue-tests -- python -m unittest discover -v`. Dùng `lqh context R1234` lấy fingerprint. Mở một phiên mới, gửi ID task, fingerprint và worktree. Reviewer đọc code và ghi với `lqh review R1234 /path/to/review.json`.
5. Chạy `lqh gate R1234`. Khi sửa code, làm mới check và review trên fingerprint mới. Nếu có false positive, người chịu trách nhiệm có thể lưu lý do với `lqh dismiss R1234 --reviewer reviewer-id --finding F1 --decision-by ten-nguoi --reason "Bằng chứng bác bỏ"`. Finding gốc vẫn đọc được từ `lqh show R1234 evidence`.
6. Sau PASS, lưu bài học đề xuất bằng `lqh learn R1234 /path/to/lesson.md`. Sau khi đóng chat, chạy `lqh resume R1234` để biết bước hiện tại và `lqh show R1234 checkpoints` để đọc ghi chú. Đặt file nháp trong `.lqh/` để chúng không đổi fingerprint.

`examples/contract.json` và `examples/review.json` là các mẫu nhập liệu. Gate trả mã thoát 0 khi pass, 2 khi pending hoặc blocked, 1 khi CLI gặp lỗi.

## Ngân sách

| Tier tối thiểu | Mục tiêu token cả task | Tối đa byte patch một lượt | Review đủ coverage |
| --- | ---: | ---: | ---: |
| Fast | 8.000 | 2.400 | 1 |
| Standard mặc định | 22.000 | 6.400 | 1 |
| Deep | 60.000 | 12.000 | 2 |

LQH nâng Fast lên Standard nếu diff vượt 3 file hoặc 120 dòng thêm/xóa, và nâng lên Deep nếu vượt 12 file, 450 dòng, có file nhị phân, path rủi ro cao hoặc contract gắn `risk: high`. Lấy danh sách path với `lqh context R1234`, rồi xem patch với `--patch --path PATH`. Phân trang bằng `--files` và `--offset`. Patch vượt giới hạn sẽ báo rõ. Có thể xem hunk từ base và tree đã chụp với `git diff BASE_SHA TREE_SHA -- path/to/file`.

Ghi số đo khả dụng bằng `lqh usage R1234 reviewer-session-turn-1 --provider codex --tokens 4200`. CLI báo khi tổng đã ghi chạm mục tiêu. Giới hạn byte áp dụng cho patch. Tổng token tùy client, prompt, lượt đọc và cache.

## Phạm vi kiểm chứng

- Gate kiểm tra mã thoát lệnh, độ mới của evidence, anchor dòng thực sự đổi và số review đủ coverage. Reviewer chịu trách nhiệm xác thực lập luận và báo gap. ID reviewer và quyết định dismiss là khai báo của các phiên/người dùng, chưa ràng buộc bằng danh tính của provider.
- Check chạy trực tiếp theo argv của contract với quyền và môi trường repo. Dùng argv đã duyệt và tránh chỉnh file trong lúc check chạy. `--timeout SECONDS` giới hạn process trực tiếp. Snapshot dùng index tạm và tạo Git objects cục bộ. Git ignore, clean filter và cấu hình sparse có thể ảnh hưởng phạm vi snapshot.
- Redmine intake đọc mô tả, journals, custom fields và tên attachment tại lúc bắt đầu. Mở tệp đính kèm riêng khi AC phụ thuộc vào nội dung của nó. Live Redmine và smoke test đăng nhập trên từng client cần môi trường của bạn.
- Tích hợp 0.1 yêu cầu mở phiên review mới và gửi task ID. Telemetry và điều phối headless nằm trong kế hoạch tiếp theo.

## Tái lập

Xem [kế hoạch phát triển và benchmark](docs/plan.md) để biết các mốc tiếp theo.

Chạy trong thư mục mã nguồn.

```text
python -m unittest discover -s tests -v
python examples/benchmark.py
```

Tài liệu tích hợp chính thức

- [Codex repository skills](https://developers.openai.com/codex/skills/)
- [Claude Code project skills](https://code.claude.com/docs/en/skills)
- [Antigravity workspace skills](https://antigravity.google/docs/skills/)
- [Redmine REST issues](https://www.redmine.org/projects/redmine/wiki/Rest_Issues)
