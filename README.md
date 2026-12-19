# QStack

QStack chạy luồng **ticket → tiêu chí chấp nhận → code → review độc lập → gate**. Git và SQLite giữ checkpoint, diff và evidence. Bạn dùng Claude Code, Codex hoặc Antigravity. Tên lệnh là `lqh` và tên gói Python là `lean-quality-harness`.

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
2. Dùng `lqh-investigate` để đọc ticket và ghi acceptance criteria. Mỗi AC cần nguồn, trích dẫn nguyên văn `source_quote`, hành vi quan sát được và ít nhất một check. Ghi bằng `lqh contract R1234 /path/to/contract.json`.
3. Dùng `lqh-design` rồi `lqh-implement`. Lưu ghi chú bằng `lqh checkpoint R1234 design /path/to/design.md` hoặc `lqh checkpoint R1234 implementation /path/to/handoff.md`.
4. Chạy từng check theo đúng executable và argv đã khai báo, ví dụ `lqh check R1234 queue-tests -- python -m unittest discover -v`. Dùng `lqh context R1234` lấy fingerprint. Mở một phiên mới, gửi ID task, fingerprint và worktree. Reviewer đọc code và ghi với `lqh review R1234 /path/to/review.json`.
5. Chạy `lqh gate R1234`. Khi sửa code, làm mới check và review trên fingerprint mới. Nếu có false positive, người chịu trách nhiệm có thể lưu lý do với `lqh dismiss R1234 --reviewer reviewer-id --finding F1 --decision-by ten-nguoi --reason "Bằng chứng bác bỏ" --evidence-level 4 --artifact /path/to/result.txt`. Với lỗi đã có từ trước, thêm `--kind pre-existing --old-commit SHA`. Finding gốc vẫn đọc được từ `lqh show R1234 evidence`.
6. Lưu bài học ở bất kỳ bước nào bằng `lqh learn R1234 /path/to/lesson.md --source review-miss --route knowledge`. Khi đã duyệt bài học, dùng `lqh learn R1234 --promote ID` và kiểm tra diff. Sau khi đóng chat, chạy `lqh resume R1234` để biết bước hiện tại và `lqh show R1234 checkpoints` để đọc ghi chú. Đặt file nháp trong `.lqh/` để chúng không đổi fingerprint.

`examples/contract.json` và `examples/review.json` là các mẫu nhập liệu. Gate trả mã thoát 0 khi pass, 2 khi pending hoặc blocked, 1 khi CLI gặp lỗi.

### Quy tắc cho project

- Chạy `lqh init-knowledge` để tạo cấu hình và các mẫu trong `.qstack/`. Commit quy tắc dùng chung và ghi các lỗi đã biết thành mục `- ID:` trong `known-issues.md`. Cấu hình khai báo pattern file sinh tự động, pattern rủi ro cao, timeout theo tên check và giới hạn byte dành cho knowledge. QStack giữ tên file sinh tự động trong danh sách và bỏ nội dung patch.
- Review schema 2 ghi provider, model, bậc bằng chứng và các góc nhìn kiểm tra. Một blocker `proven` chặn gate. Một finding `suspected` làm gate chờ xác minh. Fast và Standard chấp nhận `covered-by-reasoning`. Deep cần check đã chạy cho mỗi AC và hai reviewer đầy đủ coverage thuộc hai provider khác nhau.
- Sau khi sửa candidate đã có review, ghi checkpoint `implementation` bằng JSON có `lenses` V2, V5 và V6. Mỗi mục chứa `status` và `evidence`.
- Contract `kind: bug` cần ít nhất một check dạng `{"kind":"regression","argv":[...],"regression_paths":["tests/test_fix.py"]}` trong `checks`. Chạy `lqh check TASK NAME --on base -- <argv>` rồi `lqh check TASK NAME -- <argv>`. Lượt base dùng worktree tạm, chỉ chép đè các test được khai báo.
- Contract có thể thêm `device-checks` với từng mục chứa `skill`, `steps`, `expect` và `uploads`. Dùng skill `lqh-verify-app` và ghi kết quả bằng `lqh device-result TASK NAME --artifact DIR --build-hash SHA256 --cleanup-confirmed`. Dùng `lqh gate TASK --build-hash SHA256` khi cần đối chiếu với build hiện tại. Có thể ghim `build_hash` trong contract nếu đã biết.
- Khai báo `allowed_paths` bằng pattern tương đối trong repo nếu cần giới hạn phạm vi. Với Deep, một candidate ngoài phạm vi cần `lqh accept-scope TASK --decision-by NAME --reason TEXT`. Chấp nhận chỉ áp dụng cho fingerprint đó.


## Ngân sách

| Tier tối thiểu | Mục tiêu token cả task | Tối đa byte patch một lượt | Review đủ coverage |
| --- | ---: | ---: | ---: |
| Fast | 8.000 | 2.400 | 1 |
| Standard mặc định | 22.000 | 6.400 | 1 |
| Deep | 60.000 | 12.000 | 2 |

LQH nâng Fast lên Standard nếu diff vượt 3 file hoặc 120 dòng thêm/xóa, và nâng lên Deep nếu vượt 12 file, 450 dòng, có file nhị phân, path rủi ro cao hoặc contract gắn `risk: high`. Lấy danh sách path với `lqh context R1234`, rồi xem patch với `--patch --path PATH`. Phân trang bằng `--files` và `--offset`. Patch vượt giới hạn sẽ báo rõ. Có thể xem hunk từ base và tree đã chụp với `git diff BASE_SHA TREE_SHA -- path/to/file`.

Ghi số đo khả dụng bằng `lqh usage R1234 reviewer-session-turn-1 --provider codex --tokens 4200`. CLI báo khi tổng đã ghi chạm mục tiêu. Giới hạn byte áp dụng cho patch. Tổng token tùy client, prompt, lượt đọc và cache.

## Review qua CLI của agent

Các lệnh trong phần này nằm trong mã nguồn triển khai mốc 0.4. Cài từ mã nguồn có runner để dùng chúng.

Chạy check và ghi contract trước khi review. Dùng một ID lần chạy và ID reviewer khác với ID author.

```sh
lqh run-agent R1234 review-1 --provider codex --reviewer reviewer-1 --timeout 120 --retries 2
lqh agent-status R1234 review-1
lqh gate R1234
```

Hai provider còn lại dùng `--provider claude` hoặc `--provider antigravity`. Chỉ định model bằng `--model` nếu cần một cấu hình dùng lại được. Khi bỏ qua và provider không báo model thực tế, report ghi `provider-default`. Runner gửi contract và diff cho provider trong thư mục tạm, lưu review sau khi kiểm tra schema và fingerprint. Khi dùng `--path` để chỉ gửi một phần diff, kết quả nằm trong `agent-status` với `review_recorded: false`. Dùng review tương tác đầy đủ để đưa bằng chứng vào gate. Dùng `--context-path PATH` để gửi file không đổi từ candidate, trong ngân sách của tier. Dùng `--context-lines N` để mở rộng số dòng quanh diff trong file đã đổi. Thêm `--trace-failures` vào lượt review đầy đủ khi cần rà kỹ retry, timeout hoặc trạng thái dùng chung. Giới hạn tổng prompt là 16/24/40 KB tương ứng Fast/Standard/Deep. Thêm `--check-output NAME` để gửi trạng thái, exit code và phần cuối output đã lưu của một check trên đúng candidate. Có thể lặp lại tùy chọn cho nhiều check. Xem output từ `lqh check` trước khi gửi cho provider.

Dùng `lqh run-agent TASK NEW_RUN --provider codex --reviewer REVIEWER --verify-finding F1 --check-output NAME` để kiểm tra lại một finding `suspected`. Giữ provider và model của review trước. Có thể gửi caller không đổi qua `--context-path`. Kết quả `proven` giữ nguyên vị trí, trigger và impact đã ghi; kết quả còn `suspected` lưu nhận định trong lượt chạy.

Dùng `lqh run-agent TASK NEW_RUN --provider codex --reviewer REVIEWER --triage-review` để sàng lọc findings trong review đã lưu của REVIEWER trên candidate hiện tại. Có thể cung cấp thêm `--context-path` hoặc `--check-output`. Mở `lqh agent-status TASK NEW_RUN` để xem các đề xuất `keep`, `needs-evidence` và `out-of-scope` cùng lý do. Đề xuất chỉ phục vụ người review; review và trạng thái gate giữ nguyên.

Từ terminal khác, chạy `lqh stop-agent R1234 review-1` để yêu cầu dừng. Chạy lại lệnh ban đầu với `--resume` để mở phiên mới từ cùng candidate và giữ lịch sử các lần thử. Khi fingerprint hay cài đặt provider đổi, đặt ID lần chạy mới. Lần chạy đã thành công trả lại kết quả đã lưu. Retry tự động dành cho lỗi thoáng qua được nhận diện, còn lỗi đăng nhập được báo qua trạng thái `login-required`.

Các lượt chạy có telemetry lưu số liệu provider trả về trong `agent-status`. Khi dữ liệu chưa có tổng token, báo cáo giữ các trường gốc đã nhận. Kiểm thử end-to-end trên các CLI đã đăng nhập đang chờ môi trường phù hợp. Trên Windows dùng executable gốc của provider. Khi CLI còn chạy, QStack yêu cầu Windows dừng cây tiến trình của CLI và thử dừng tiến trình trực tiếp nếu cần. Tiến trình đã tự tách hoặc tiếp tục chạy từ xa cần kiểm thử riêng trên client thật.

## Phạm vi kiểm chứng

- Gate kiểm tra mã thoát lệnh, độ mới của evidence, anchor của finding, check trên base, artifact thiết bị, phạm vi và số review đủ coverage. Reviewer chịu trách nhiệm xác thực lập luận và báo gap. ID reviewer và quyết định dismiss là khai báo của các phiên/người dùng, chưa ràng buộc bằng danh tính của provider.
- Check chạy trực tiếp theo argv của contract với quyền và môi trường repo. Dùng argv đã duyệt và tránh chỉnh file trong lúc check chạy. `--timeout SECONDS` giới hạn process trực tiếp. Snapshot dùng index tạm và tạo Git objects cục bộ. Git ignore, clean filter và cấu hình sparse có thể ảnh hưởng phạm vi snapshot.
- Redmine intake đọc mô tả, journals, custom fields và tên attachment tại lúc bắt đầu. Mở tệp đính kèm riêng khi AC phụ thuộc vào nội dung của nó. Live Redmine và smoke test đăng nhập trên từng client cần môi trường của bạn.
- Review tương tác tiếp tục dùng phiên mới và task ID. Runner hỗ trợ review headless. Việc thực hiện thay đổi code vẫn theo luồng tương tác.

## Gate trên CI

Commit candidate trước, rồi chạy lại check và review để evidence gắn đúng commit. Lưu manifest trong `.lqh/` hoặc ngoài worktree để thao tác export giữ nguyên snapshot.

```sh
lqh ci-export R1234 .lqh/evidence.json --repository owner/repo --issuer review-ci
lqh ci-gate .lqh/evidence.json --repository owner/repo --commit "$EXPECTED_COMMIT" --base "$EXPECTED_BASE" --min-tier deep --issuer review-ci --mode report
```

`report` in kết quả và trả mã 0 cho manifest có cấu trúc hợp lệ. `accepted` cho biết kết quả có đủ điều kiện để enforce hay chưa. Lỗi đọc file hoặc sai schema trả mã 1. `enforce` trả mã 2 nếu evidence thiếu chữ ký hợp lệ, sai binding hoặc gate chưa PASS.

Chỉ bật enforce trên workflow tin cậy. Cấu hình `LQH_CI_SIGNING_KEY` bằng bí mật riêng do nơi ký và nơi xác minh quản lý, tối thiểu 32 byte. Lấy repository, commit, base, issuer, tier tối thiểu và contract hash mong đợi từ cấu hình tin cậy. Có thể đặt `LQH_CI_BASE`, `LQH_CI_MIN_TIER` và `LQH_CI_CONTRACT_HASH`. `GITHUB_REPOSITORY` và `GITHUB_SHA` là giá trị mặc định khi chạy trên Actions. Nếu cần kiểm tra SHA của PR head, truyền SHA đó từ sự kiện tin cậy thay cho SHA của merge commit tạm. Xuất và chọn manifest mới từ quy trình tin cậy sau mỗi lượt gate cần xác minh.

Giữ key trong job ký và bước xác minh tin cậy. Nơi ký cần tự thu thập kết quả check và review từ quy trình đã xác thực. Workflow PR thông thường chạy report-only và dùng dữ liệu mẫu. Evidence chỉ chứa metadata gate và chữ ký, giữ các log và ticket nội bộ trong máy dự án. Khi cần quay về chế độ báo cáo, dùng `--mode report` và gỡ yêu cầu bắt buộc của job enforce khỏi branch protection nếu đã bật.

## Nâng cấp và khôi phục

Bản cải tiến G1–G8 đọc database schema 0 và 1, rồi nâng metadata lên schema 2 trong giao dịch ghi đầu tiên. Report cũ vẫn đọc được. Coverage cũ được diễn giải là lập luận khi tính gate, vì vậy Deep cần review mới. CI có thể đọc manifest schema 1 trong chế độ báo cáo. Khi nâng cấp một worktree đang làm việc, tạo bản sao trước.

```sh
lqh backup ../qstack-before-upgrade.sqlite3
lqh init
lqh install
lqh resume R1234
```

Giữ bản backup ở thư mục riêng trên hệ thống tệp hỗ trợ hard link để QStack tạo file an toàn. Nếu cần khôi phục, dừng các tiến trình QStack và giữ lại thư mục `.lqh` hiện tại làm bản đối chiếu. Trong worktree khôi phục, dùng cùng repo, commit và candidate như phiên đã lưu. Chép bản sao vào `.lqh/tasks.sqlite3` ở worktree đó, rồi chạy `lqh resume R1234`. QStack từ chối mở schema mới hơn phiên bản đang chạy. Dùng wheel 0.1.0 hoặc 1.0.0rc1 theo mục đích kiểm tra và giữ bản backup gốc cho tới khi xác nhận resume thành công.

## Tái lập

Xem [kế hoạch phát triển và benchmark](docs/plan.md) để biết các mốc tiếp theo.

Chạy trong thư mục mã nguồn.

```text
python -m unittest discover -s tests -v
python examples/benchmark.py
python examples/ci_gate_pilot.py
```

### Benchmark chất lượng review

```sh
python examples/review_benchmark.py list
python examples/review_benchmark.py --corpus holdout list
python examples/review_benchmark.py --corpus holdout materialize QS37 /tmp/qs37-eval
python examples/review_benchmark.py --corpus holdout run-suite --provider codex --model MODEL --trace-failures --triage --out /tmp/run.json --template-out /tmp/template.json
python examples/review_benchmark.py prompt QS14 full
python examples/review_benchmark.py prompt QS14 selected
python examples/review_benchmark.py score results.json
python examples/review_benchmark.py score results.json --single-variant full
python examples/review_benchmark.py agreement first-review.json second-review.json
python examples/review_benchmark.py --corpus holdout check-rollout first-review.json --peer second-review.json
```

Bộ case G0 có 27 diff tổng hợp với nhãn gốc tại `examples/review_corpus.json`; bộ kiểm chứng bổ sung nằm ở `examples/review_followup_corpus.json` (`--corpus follow-up`) và bộ holdout tổng hợp độc lập gồm 10 case (`QS32`–`QS41`, 8 lỗi + 2 sạch) nằm ở `examples/review_holdout_corpus.json` (`--corpus holdout`). Lệnh `materialize` dựng repo Git tạm và task QStack sẵn để chạy trọn luồng `lqh run-agent --trace-failures --context-lines` → `--triage-review` → `--verify-finding` → `lqh gate` trên từng provider. Trường `context` tuỳ chọn chứa file không đổi mà lỗi phụ thuộc vào. Prompt hiện tại không gửi các file này, giống `lqh run-agent` chỉ gửi patch. Gửi prompt của từng biến thể vào phiên review mới với cùng provider, model và cấu hình. Giữ output thô của mỗi phiên để ghép finding theo file, điều kiện kích hoạt và tác động. Khi ghép xong, tạo một mảng JSON với một dòng cho mỗi cặp case và biến thể.

```json
[
  {
    "case": "QS14", "variant": "full", "provider": "codex", "model": "model-id",
    "profile": "same-prompt-settings", "matched_labels": ["F1"],
    "false_positives": 0, "gate": "BLOCKED", "tokens": null, "seconds": 30
  }
]
```

`false_positives` bao gồm finding sai và finding trùng. Dùng `null` khi thiếu số đo hoặc chưa có gate. Các trường tùy chọn gồm `tokens`, `seconds`, `human_seconds`, `cost_usd`, `extra_files_opened`, `review_rounds`, `dismissals` và `coverage_gaps`. Scorer báo riêng case thiếu cặp. Chi phí và tỷ lệ false green dùng mẫu có số đo tương ứng ở cả hai biến thể.

`agreement` nhận hai tập kết quả đã ghép finding về nhãn gốc. Lệnh so cùng case và biến thể, báo tỷ lệ trùng toàn bộ, độ giao nhau của các tập nhãn, những lượt thiếu một reviewer và lượt cả hai chưa chạy. Một cặp cùng rỗng được tính vào tỷ lệ trùng toàn bộ. Độ giao nhau trả `null` khi cả hai phía không ghép được nhãn nào.

Tài liệu tích hợp chính thức

- [Codex repository skills](https://developers.openai.com/codex/skills/)
- [Claude Code project skills](https://code.claude.com/docs/en/skills)
- [Antigravity workspace skills](https://antigravity.google/docs/skills/)
- [Redmine REST issues](https://www.redmine.org/projects/redmine/wiki/Rest_Issues)
- [Codex non-interactive mode](https://developers.openai.com/codex/noninteractive/)
- [Claude Code headless](https://code.claude.com/docs/en/headless)
- [Antigravity CLI headless](https://antigravity.google/docs/cli/headless/)
- [GitHub Actions variables](https://docs.github.com/en/actions/reference/workflows-and-actions/variables)
