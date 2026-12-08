# Kế hoạch QStack

Mục tiêu là phát hiện regressions có ảnh hưởng trước khi gửi code cho reviewer, với chi phí đủ thấp để chạy trên gói AI đang có. Đầu vào là một ticket Redmine. Đầu ra gồm tiêu chí chấp nhận, candidate diff rõ ràng, kết quả check có mã thoát, findings có vị trí và trạng thái gate.

## Phạm vi và tình trạng hiện tại

QStack hỗ trợ một lập trình viên hoặc một nhóm nhỏ thực hiện ticket bằng Claude Code, Codex hoặc Antigravity. Một người có thể chuyển agent giữa các bước và tiếp tục từ trạng thái đã lưu. Workflow phải chạy được từ ticket Markdown hoặc JSON export để dùng khi Redmine nội bộ chỉ truy cập được từ máy của nhóm.

Bản 0.1.0 đã có CLI `lqh`, intake Redmine và file, checkpoint SQLite, snapshot Git, installer cho ba agent, review theo tiêu chí và gate cục bộ. Bộ 12 test và benchmark fixture đã chạy qua trong môi trường phát triển. Các mốc dưới đây theo dõi riêng pilot với ticket thật, tích hợp client đã đăng nhập, số đo token từ model, điều phối CLI và xác thực trên CI.

## Luồng xử lý một ticket

```mermaid
flowchart TD
    A["Ticket Redmine"] --> B["Tiêu chí và thiết kế"]
    B --> C["Sửa code và chạy check"]
    C --> D["Review phiên mới"]
    D --> E{"Gate"}
    E -->|Có blocker| C
    E -->|Đủ bằng chứng| F["Handoff để merge"]
```

| Bước | Việc thực hiện | Evidence cần lưu |
| --- | --- | --- |
| Intake | Đọc mô tả, bình luận, custom fields. Chọn base commit và worktree | Snapshot ticket, ID task, base commit |
| Investigate | Tách AC theo hành vi quan sát được, ghi nguồn và tìm entry point. Làm rõ AC mâu thuẫn | Contract gồm AC, nguồn và check tương ứng |
| Design | Đọc caller, state, error path và test liên quan. Chọn phạm vi sửa và kiểm tra hành vi cũ | Quyết định và check dự kiến để phiên sau tiếp tục |
| Implement | Sửa theo contract, bổ sung regression test khi cần và chạy lệnh đã khai báo | Candidate tree, mã thoát, thời lượng và log tail |
| Review | Mở phiên mới với contract và candidate. Kiểm tra từng AC, cố tái lập hoặc bác bỏ các nghi vấn | Coverage cho mỗi AC, trigger, impact, evidence, path và line của finding |
| Verify | Đối chiếu evidence theo candidate và contract hiện tại. Rà blocker, gap và đủ reviewer | PASS hoặc lý do cụ thể đang chặn |
| Learn | Chọn một cải tiến từ lỗi bỏ sót, false positive hoặc thao tác dư thừa | Đề xuất theo task, thay đổi convention qua quy trình review thông thường |

Ví dụ ticket yêu cầu nhấn Retry hai lần vẫn chỉ lập một job export. Finding cần nêu điều kiện kích hoạt là hai lần nhấn khi request đầu còn pending, hậu quả là hai job trùng document ID, và bằng chứng từ đường gọi enqueue hoặc test count. Gắn finding vào dòng đổi hành vi. Đóng finding bằng bản sửa với evidence mới hoặc quyết định bác bỏ có người chịu trách nhiệm và lý do.

Với Flutter, nếu ticket liên quan scroll khi mở session, contract nên nêu session rỗng, session đã cache và lần tải xong trước/sau khi danh sách layout. Review mở nơi khởi tạo scroll, kiểm tra lifecycle và nơi state thay đổi. Test nên thể hiện vị trí scroll sau khi list đã render.

## Kiến trúc và chi phí

- Python, Git và SQLite quản lý intake, checkpoint và gate cục bộ. Các adapter workspace của Claude Code, Codex và Antigravity dùng chung CLI và schema.
- Fingerprint gồm base, HEAD, candidate tree và contract. Code hoặc AC thay đổi làm kết quả cũ mất hiệu lực. Check lưu mã thoát thật, đồng thời so fingerprint trước và sau khi chạy.
- Luồng đọc đi từ path đến hunk. Reviewer mở thêm các caller, test, schema hoặc sự kiện cần để chứng minh một finding. Context vượt byte cap thì khoanh vùng bằng path hoặc hunk có liên quan.
- Standard 22k là mặc định. Fast 8k dành cho thay đổi nhỏ. Deep 60k yêu cầu hai review đủ coverage và áp dụng khi contract hoặc diff rủi ro cao. Đây là mục tiêu theo task. Đo input, output và cache nếu client báo thực tế.
- Hai phiên tác giả và reviewer dùng cùng worktree. Phiên reviewer nhận contract và diff trước, có thể hỏi thêm dữ liệu. Findings đã bác bỏ vẫn còn lịch sử và lý do.

## Mốc và tiêu chí nghiệm thu

| Mốc | Bản 0.1 | Nghiệm thu tiếp theo |
| --- | --- | --- |
| M00 Kế hoạch | Luồng ticket, contract và rubric | Chạy pilot một ticket nhỏ và một ticket rủi ro cao |
| M01 Core | CLI, SQLite, snapshot Git, gate theo candidate | Mở rộng fixture monorepo, submodule và cấu hình Git đặc thù |
| M02 Adapter | Installer ra sáu điểm vào, dùng trên ba agent | Smoke test discovery, gọi lệnh, resume và review trên từng client và Windows |
| M03 Resume | Giữ design/implementation checkpoint và evidence theo snapshot | Đổi client khi đang dở giữa test và review trong worktree pilot |
| M04 Redmine | GET issue, journals, tên attachment và mode JSON export | Kiểm chứng hostname, prefix và quyền 401/403 của Redmine tổ chức |
| M05 Context | Path list phân trang, diff theo file và byte cap | Đo tổng context gửi tới model trên một tập case đại diện |
| M06 Review | Review phản biện theo AC, finding gắn dòng, coverage gap | Đo finding được xác nhận và reviewer agreement |
| M07 Gate | Check có mã thoát, chặn evidence cũ, dismiss có lý do | Đo false green. Nếu đưa lên CI, ràng buộc commit SHA và identity theo CI |
| M08 Budget | Tự nâng tier, có mục tiêu token và ghi usage theo event | Khi thêm điều phối headless, triển khai từng CLI và test login, usage, timeout và Stop |
| M09 Learn | Bài học theo task sau PASS | Đưa bài học đã kiểm chứng vào test hoặc convention qua review |
| M10 Benchmark | Kịch bản tái lập cơ chế gate và đo patch bytes | Benchmark trên nhiều diff và chạy pilot trước khi áp dụng bắt buộc |

## Roadmap triển khai

Các số phiên bản bên dưới là mốc dự kiến. Mỗi mốc có điều kiện hoàn tất để quyết định khi nào chuyển sang mốc sau.

| Mốc | Phạm vi | Điều kiện hoàn tất |
| --- | --- | --- |
| 0.2 · Chạy pilot | Ưu tiên M00–M07. Kiểm tra wheel, Windows, macOS và Linux. Chạy discovery, gọi skill, review và resume trên cả ba agent. Kiểm tra Redmine thật và đường import offline | Hai ticket được phép dùng đi hết luồng. Một ticket thay đổi nhỏ và một ticket có rủi ro cao. Lưu fingerprint, check, coverage và các điểm thao tác thủ công. Chuyển agent giữa chừng thành công và tái lập được các lỗi chặn rollout |
| 0.3 · Đo chất lượng và token | M05–M10. Xây bộ diff có nhãn, chạy baseline cùng model, ghi usage khả dụng, đo chi phí qua các vòng review và xem lại rubric | Công bố số đo thô và số đo tổng hợp, kèm cấu hình model và mẫu thiếu telemetry. Điều tra từng case gate bỏ lọt blocker. Dùng baseline và kết quả pilot để chốt ngưỡng rollout |
| 0.4 · Điều phối CLI | Xây một interface runner chung. Tích hợp một provider qua luồng đầy đủ trước, rồi mở rộng sang hai provider còn lại dựa trên những khả năng đã kiểm chứng | Test chạy, dừng, timeout, lỗi đăng nhập, retry và resume sau gián đoạn. Retry giữ cùng task và tránh ghi trùng evidence. Provider thiếu telemetry hoặc chế độ headless vẫn có đường chạy tương tác |
| 0.5 · Gate trên CI | Ràng buộc kết quả vào commit, contract và định danh CI. Thử chạy báo cáo song song với quy trình review đang dùng. Sau đó thí điểm gate bắt buộc trên repo đã chọn | CI chặn evidence thuộc commit cũ, yêu cầu review đúng tier và hiển thị nguyên nhân chặn rõ ràng. Xác minh quy trình quay về chế độ báo cáo khi gate lỗi diện rộng |
| 1.0 · Ổn định phát hành | Chốt schema, tương thích phiên bản, cài đặt, nâng cấp, tài liệu vận hành và danh sách môi trường đã kiểm thử | Cài mới và nâng cấp được bằng gói build đã công bố. Có hướng dẫn phục hồi task và xử lý CI. Kết quả pilot đạt ngưỡng rollout đã chốt ở mốc 0.3 |

### Biên tích hợp và xử lý gián đoạn

- Core tiếp tục giữ contract, snapshot, evidence và lô-gic gate. Runner của từng provider chỉ đảm nhận chạy phiên, ghi nhận trạng thái và chuyển đổi output về schema chung. Cùng một bộ fixture kiểm tra hợp đồng của cả ba runner.
- Khi dự án đổi code hoặc acceptance criteria, check và review phải khớp fingerprint mới trước khi gate có thể PASS. Khi provider dừng giữa chừng, giữ checkpoint và lý do dừng để người dùng biết bước nào cần chạy lại.
- Nếu Redmine API lỗi hoặc runner cần đăng nhập, hiện lỗi cụ thể và giữ đường nhập file hoặc review tương tác. Tài liệu hóa cách chạy trên máy có quyền truy cập Redmine và cách lưu bằng chứng khi chuyển môi trường.
- Ticket, credential và log nội bộ được giữ trong môi trường dự án. Fixture đưa lên repo public dùng dữ liệu mẫu hoặc dữ liệu đã được phép công bố. Đầu ra CI chỉ hiển thị phần evidence cần để chẩn đoán.
- Trước khi đổi cấu trúc state, thêm kiểm tra đọc dữ liệu từ 0.1.0 và kiểm tra phục hồi khi quá trình nâng cấp bị gián đoạn.

### Ticket tiếp theo

1. Lập ma trận smoke test gồm cài CLI, cài adapter, chạy ticket mẫu, resume và review. Ghi phiên bản hệ điều hành, phiên bản agent, kết quả từng thao tác và khả năng ghi token.
2. Chọn một ticket sửa lỗi nhỏ và một ticket rủi ro cao đã được phép dùng. Ưu tiên case Flutter có async hoặc lifecycle cho ticket thứ hai. Thử đường Redmine thật song song với một bản export tương đương.
3. Chạy pilot từ intake tới gate. Ghi lỗi nào chặn việc dùng hằng ngày, thời gian thao tác của người dùng và số lần mở thêm file khi review.
4. Dùng kết quả pilot để ưu tiên các chỉnh sửa 0.2 và chọn case cho bộ benchmark 0.3.

### Kết quả smoke test 0.2 trên Linux

Môi trường kiểm thử dùng Python 3.12.16 và Git 2.56.1. Wheel 0.1.0 được build, cài offline vào môi trường Python mới và gọi qua entry point `lqh`.

| Agent | Cài adapter từ wheel | Import Markdown và Redmine JSON | Checkpoint và resume qua CLI | Discovery, gọi skill và review từ client |
| --- | --- | --- | --- | --- |
| Claude Code | Đạt, chạy lại giữ nguyên nội dung | Đạt | Đạt | Chờ chạy trên client thật |
| Codex | Đạt, chạy lại giữ nguyên nội dung | Đạt | Đạt | Chờ chạy trên client thật |
| Antigravity | Đạt, chạy lại giữ nguyên nội dung | Đạt | Đạt | Chờ chạy trên client thật |

Chạy `python -m unittest discover -s tests -v` cho kết quả 12/12. Chạy `python examples/benchmark.py` để tái lập case export trùng. Test thất bại và finding chặn đưa gate về `BLOCKED`. Sau khi sửa, review cũ bị từ chối và gate chỉ `PASS` sau check và review mới. Review trong benchmark là fixture.

Cài adapter trong worktree trước khi chốt baseline. Nếu Git báo có file mới trong `.agents/skills` hoặc `.claude/skills`, đưa các file adapter đó vào commit thiết lập riêng trước khi bắt đầu ticket. Qua smoke test, nếu để adapter chưa được Git theo dõi, `resume` có thể chuyển sang `review-and-verify` dù phần nghiệp vụ chưa thay đổi. Sau khi chốt baseline bằng commit thiết lập, `resume` hiện đúng bước `implement` sau checkpoint thiết kế.

### Kết quả hai pilot 0.2

| Ticket | Dữ liệu và phạm vi | Kết quả |
| --- | --- | --- |
| QS-PILOT-01 | Lỗi thật trong QStack khi repo bỏ qua `.lqh/` ở gốc | Gate `PASS` sau 13 test và một phiên review riêng. Bản sửa nằm ở [PR #1](https://github.com/Scrdoctor1412/qstack/pull/1) |
| QS-PILOT-02 | Fixture Python asyncio mô phỏng chuyển phiên, đóng và mở lại với phản hồi bất đồng bộ. Contract gắn rủi ro cao nên QStack tự nâng lên `deep` | Gate chặn bản sửa thử, từ chối review cũ, chờ khi chỉ có một review, rồi `PASS` sau ba test và hai phiên review độc lập |

QS-PILOT-02 dùng ticket Markdown và phiên bản QStack từ nhánh sửa lỗi của pilot đầu. Bản sửa thử dùng cờ đóng chung nên phản hồi cũ vẫn có thể ghi đè phiên mới. Candidate cuối dùng số thứ tự yêu cầu để bỏ qua phản hồi cũ. Hai reviewer phát hiện test đóng phiên bắt đầu với danh sách trống. Test cuối nạp tin nhắn trước khi đóng, kiểm tra danh sách rỗng ngay sau khi đóng, rồi kiểm tra mở lại và phản hồi cũ. Thử bỏ thao tác xóa tin nhắn trong bộ nhớ cho đúng một test thất bại. Hai reviewer kiểm tra lại candidate sau khi test được cập nhật.

Tree của candidate cuối là `151d275a9832a6c908b0ae01876acce33c52ff0b`. Fingerprint là `0df2d32a6ea65e89e865aa194eac15c265df77f020b060d914ebb0c4daf2f4dc`. Check `sessions` trả mã 0. Cả hai report đạt AC1 và AC2. Chưa có số đo token cho lượt này.

Hai pilot xác nhận luồng cục bộ. Mốc 0.2 còn kiểm tra Redmine thật, Windows và macOS, discovery và gọi skill trên các client đã đăng nhập, cùng lượt chuyển provider khi đang làm một ticket.

### Kiểm thử CLI trên GitHub Actions

[PR #2](https://github.com/Scrdoctor1412/qstack/pull/2) bổ sung ma trận ba hệ điều hành và hai phiên bản Python. Mỗi job build wheel, cài từ wheel, kiểm tra tài nguyên trong gói, chạy test workflow và benchmark offline. Trạng thái dưới đây được ghi từ [lượt chạy đầu tiên](https://github.com/Scrdoctor1412/qstack/actions/runs/47865016832).

| Hệ điều hành | Python 3.10 | Python 3.12 |
| --- | --- | --- |
| Linux | Đạt | Đạt |
| Windows | Đạt | Đạt |
| macOS | Đạt | Đạt |

Cả sáu job đã hoàn tất và đạt. Ma trận xác nhận khả năng tương thích của CLI và các bài kiểm thử adapter cục bộ.

### Kiểm thử nhập ticket Redmine qua HTTPS

Chạy CLI với máy chủ HTTPS cục bộ mô phỏng Redmine và chứng chỉ chỉ được tin cậy trong tiến trình kiểm thử. CLI giữ prefix `/work`, gửi header API key thử nghiệm và tạo cùng nội dung ticket qua HTTPS và JSON export, gồm journal, custom field và tên attachment. Khi fixture trả 401, 403 hoặc 302, CLI trả lỗi có mã HTTP, không tạo task và không theo redirect.

Kiểm thử này dùng dữ liệu mẫu. Hoãn xác nhận với Redmine thật cho đến khi có máy chủ và quyền đọc ticket thử nghiệm. Các bước chuyển client dùng ticket Markdown hoặc JSON export trong thời gian chờ.

### Kiểm tra handoff cục bộ

Cài ba bộ adapter vào cùng một worktree, commit các file thiết lập rồi mở một ticket Markdown. Ba đường dẫn review trỏ đến cùng playbook. Các lần gọi CLI ở tiến trình riêng đọc được cùng checkpoint, kết quả check và fingerprint. Gate giữ trạng thái `PENDING` khi còn thiếu review. Phép thử xác nhận handoff qua QStack CLI. Claude Code và Antigravity chưa có trong workspace. Lượt kiểm tra discovery và gọi skill trên các client đã đăng nhập vẫn để mở.

## Benchmark model

Bước đầu của mốc 0.3 đo patch toàn bộ và patch chọn theo file trên cùng fingerprint. Fixture tạo một thay đổi ở file thứ hai sau khi hoàn tất phần thử gate. Kết quả mẫu trên Linux là 917 byte cho toàn bộ patch và 330 byte cho patch của file được chọn. Đây là kích thước dữ liệu trước khi đưa vào model. Benchmark này chưa đo token hoặc chất lượng review.

### Triển khai mốc 0.3

`examples/review_corpus.json` có 15 diff tổng hợp gồm bản sạch, lỗi logic, regression, async/lifecycle, migration và thay đổi ngoài scope. Nhãn là seed ban đầu cho pilot. Bước review nhãn bởi hai kỹ sư và lượt chạy so sánh trên model thật để lại sau. Scorer yêu cầu cùng provider, model và profile. Nó tính precision, recall, blocking recall, false green và thống kê chi phí trên các cặp có số đo. Mẫu thiếu telemetry hiển thị riêng. Các số từ bài kiểm thử scorer chỉ mô tả fixture và chưa dùng để đặt ngưỡng rollout.

### Triển khai mốc 0.4

Runner review qua CLI hỗ trợ Codex, Claude Code và Antigravity. Contract và patch được gửi vào phiên riêng. Chỉ ghi nhận báo cáo khi schema và fingerprint còn hợp lệ. Một ID lần chạy giữ lịch sử thử lại. `stop-agent` yêu cầu dừng. `--resume` mở phiên mới cho cùng candidate sau lỗi hoặc gián đoạn. Chạy lại một ID đã thành công trả kết quả cũ. Telemetry giữ trường token provider đã trả về.

Kiểm thử cục bộ dùng tiến trình provider giả để kiểm chứng submit review, retry, timeout, dừng, lỗi đăng nhập, resume, chặn chạy trùng và chặn kết quả cũ. Fixture parser bao phủ output của cả ba provider. Các phiên CLI thật đã đăng nhập, hành vi dọn tiến trình phụ trên Windows, telemetry trực tiếp và luồng chuyển provider vẫn cần môi trường phù hợp. Redmine thật tiếp tục được hoãn.

Chọn 15–30 diff đã được phép dùng. Bao gồm bản sạch, lỗi logic, regression hành vi cũ, async/lifecycle, migration và thay đổi vượt scope. Hai kỹ sư tạo nhãn độc lập, xử lý bất đồng và khóa nhãn trước khi chạy. Reviewer AI nhận ticket và candidate, dùng phiên mới mỗi lượt. So sánh ở cùng model và cùng phiên bản repo giữa luồng đọc diff đầy đủ và LQH. Ghép finding theo vị trí, trigger và tác động. Nếu client thiếu số usage thì để trống.

| Chỉ số | Công thức hoặc cách đo |
| --- | --- |
| Precision | Finding đúng / tổng finding |
| Recall | Lỗi có nhãn bắt được / tổng lỗi có nhãn. Tách thêm tỷ lệ lỗi blocking |
| False green | Case chứa blocker có gate PASS / số case chứa blocker có kết quả gate ở cả hai biến thể. Báo riêng case thiếu kết quả |
| Thời gian | Median và p90 từ intake đến gate, tách thời gian kỹ sư tham gia |
| Chi phí | Input/output/cache token nếu có telemetry, chi phí thực nếu có biểu phí |
| Công sức review | Số lượt mở thêm file, vòng sửa, dismiss và coverage gaps |

So sánh 0.1 theo baseline của nhóm. Ưu tiên không có false green ở case blocking, giữ recall các lỗi có tác động, sau đó giảm median token và thời gian. Fixture đi kèm chứng minh hành vi của CLI. Số byte của một patch mẫu chưa cho biết precision, recall hoặc chi phí chạy model.

## Triển khai mốc 0.5 và bản RC 1.0

- Gate CI xuất manifest cho commit đã có check và review, ghi fingerprint, contract hash, repository và issuer. Mặc định là report-only. Enforce yêu cầu chữ ký từ nơi tin cậy, đúng commit, repository, issuer và contract hash đã cấu hình. Workflow thử nghiệm dùng commit tổng hợp và giữ branch protection hiện tại.
- Phiên bản đóng gói `1.0.0rc1` thêm định danh schema cho SQLite, sao lưu database qua lệnh `lqh backup`, hướng dẫn nâng cấp và khôi phục. Database 0.1.0 được đọc theo cấu trúc cũ và nâng metadata trong giao dịch, giữ nội dung task. Schema mới hơn được từ chối.
- Pilot nâng cấp đã tạo task, checkpoint và check bằng CLI 0.1.0. Bản RC sao lưu schema 0, nâng database lên schema 1 và cho cùng kết quả `resume`.
- Còn cần kiểm chứng workflow enforce với nguồn ký tin cậy của một repo thật, quy trình rollout và quay về report-only trong branch protection, cùng các phiên provider đã đăng nhập và benchmark model thật nêu ở các mốc trước. Redmine thật tiếp tục được hoãn. Bản ổn định 1.0.0 chỉ được phát hành khi phạm vi hỗ trợ được xác nhận.

## Hoàn thiện các mục từ kế hoạch ban đầu

| Mục | Phần triển khai trong repo | Còn kiểm chứng ngoài fixture |
| --- | --- | --- |
| M01 · Git | Fixture kiểm tra gọi CLI từ thư mục con trong monorepo, đổi gitlink submodule, phát hiện nội dung submodule chưa commit và giữ index của linked worktree có split-index | Cấu hình Git riêng của repo áp dụng thực tế |
| M06 · Review | Lệnh benchmark `agreement` so các finding đã ghép nhãn giữa hai reviewer theo từng case và biến thể | Nhãn bao phủ do hai kỹ sư xác nhận và số đo agreement trên các phiên thật |
| M08 · Dừng CLI | Windows yêu cầu dừng cây tiến trình của CLI đang chạy. Fixture sinh tiến trình con và xác nhận nó dừng cùng CLI | Tiến trình đã tự tách hoặc chạy từ xa trên provider thật |
| M09 · Vòng học | Bài học từ QS-PILOT-01 đã thành regression test cho cả file module cùng tên đã tracked và file mới. Trạng thái runtime ở `.lqh` gốc vẫn nằm ngoài diff của fixture | Thực hành lặp lại trên ticket của nhóm |

Các việc cần môi trường thật vẫn gồm pilot chuyển giữa Codex, Claude Code và Antigravity trong cùng worktree, benchmark A/B kèm telemetry, signer và branch protection cho repo pilot, và phát hành bản ổn định. Redmine thật tiếp tục hoãn theo quyết định trước. Test HTTPS mô phỏng và import JSON đã có kết quả.

## G0 · Mốc đo QStack `401e5d8`

Đã chạy 24 lượt review trên 12 case tổng hợp QS16–QS27, mỗi case và biến thể một phiên Codex mới với GPT‑6.2 Sol, mức Medium. Prompt lấy từ `examples/review_benchmark.py`. Mỗi phiên chạy trong thư mục trống, workspace chứa corpus bị ẩn và log của 24 phiên không có lượt gọi công cụ. Chỉ có một provider và một lượt mỗi cặp case/biến thể, nên chưa đo `agreement`.

| Biến thể | Recall | Precision | Blocking recall | Token/lượt (median) | Thời gian/lượt (median) | Chi phí API tương đương |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `full` | 81,8% (9/11) | 36,0% (9/25) | 81,8% (9/11) | 11.824,5 | 12,17 giây | 0,2593 USD |
| `selected` | 63,6% (7/11) | 30,4% (7/23) | 63,6% (7/11) | 11.803 | 12,29 giây | 0,2892 USD |

Tổng 284.461 token, tương đương 0,5485 USD theo giá API chuẩn và số token cache thực tế. Chi phí tài khoản và quota đã dùng chưa đo được. Thời gian tính cả khởi động Codex, tối đa bốn phiên chạy đồng thời. `selected` dùng ít hơn 207 token nhưng chi phí API ước tính cao hơn do có ít token cache hơn.

- `full` lọt QS17 và QS19. QS17 thiếu file callback nằm ngoài patch. QS19 nêu đúng hiện tượng replay nhưng dẫn `capture/worker.py`, trong khi nhãn yêu cầu `capture/supervisor.py`.
- `selected` lọt QS16, QS17, QS19 và QS21. Bản chọn thiếu diff để đối chiếu bộ lọc cũ ở QS16, logic replay ở QS19 và nguồn đưa ZIP vào hàng đợi ở QS21.
- Hai case sạch QS26 và QS27 có tổng cộng bốn finding không khớp nhãn ở mỗi biến thể. Scorer cũng tính finding trùng là false positive. Đây là precision so với bộ nhãn cố định.
- Các trường gate đều là `null`. Chưa có số false green hay blocker sai do gate.

Kết quả, cách ghép nhãn và đường dẫn phản hồi thô nằm trong [benchmark_baseline_401e5d8.json](../examples/benchmark_baseline_401e5d8.json). Giữ cấu hình này để đo lại sau G1–G3.
