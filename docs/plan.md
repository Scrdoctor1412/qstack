# Kế hoạch QStack

Mục tiêu là phát hiện regressions có ảnh hưởng trước khi gửi code cho reviewer, với chi phí đủ thấp để chạy trên gói AI đang có. Đầu vào là một ticket Redmine. Đầu ra gồm tiêu chí chấp nhận, candidate diff rõ ràng, kết quả check có mã thoát, findings có vị trí và trạng thái gate.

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

## Benchmark model

Chọn 15–30 diff đã được phép dùng. Bao gồm bản sạch, lỗi logic, regression hành vi cũ, async/lifecycle, migration và thay đổi vượt scope. Hai kỹ sư tạo nhãn độc lập, xử lý bất đồng và khóa nhãn trước khi chạy. Reviewer AI nhận ticket và candidate, dùng phiên mới mỗi lượt. So sánh ở cùng model và cùng phiên bản repo giữa luồng đọc diff đầy đủ và LQH. Ghép finding theo vị trí, trigger và tác động. Nếu client thiếu số usage thì để trống.

| Chỉ số | Công thức hoặc cách đo |
| --- | --- |
| Precision | Finding đúng / tổng finding |
| Recall | Lỗi có nhãn bắt được / tổng lỗi có nhãn. Tách thêm tỷ lệ lỗi blocking |
| False green | Case chứa blocker có gate PASS / tổng case chứa blocker |
| Thời gian | Median và p90 từ intake đến gate, tách thời gian kỹ sư tham gia |
| Chi phí | Input/output/cache token nếu có telemetry, chi phí thực nếu có biểu phí |
| Công sức review | Số lượt mở thêm file, vòng sửa, dismiss và coverage gaps |

So sánh 0.1 theo baseline của nhóm. Ưu tiên không có false green ở case blocking, giữ recall các lỗi có tác động, sau đó giảm median token và thời gian. Fixture đi kèm chứng minh hành vi của CLI. Số byte của một patch mẫu chưa cho biết precision, recall hoặc chi phí chạy model.

Bản 0.1 dùng workflow tương tác và gate cục bộ. Gate kiểm tra snapshot, trạng thái test và hình thức evidence. Chất lượng lập luận và độ độc lập của review dựa vào phiên reviewer. Nghiệm thu trên client có đăng nhập, Redmine thật và điều phối headless thuộc các mốc đã nêu.
