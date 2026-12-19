# Kế hoạch cải tiến QStack (sau pilot đầu tiên)

Tài liệu này mô tả các thay đổi để QStack chặn được những lỗi đã lọt qua trong một pilot thật, và để đo được việc chặn đó. Mọi tham chiếu `file:dòng` lấy từ commit `401e5d8`.

Nguồn:
- Pilot trên một ticket thật: chuyển phần ghi và upload log từ một app Android sang một service riêng có watchdog, xoay vòng file 300 MB và giới hạn dung lượng hàng chờ upload. Ticket chạy qua nhiều phiên agent, có review của QStack, của agent khác và của người.
- pstack (`cursor/plugins/pstack`): `blast-radius`, `interrogate`, `arena`, `reflect`, `create-verification-skill`, playbook `eval` và `bug-fix`, nguyên tắc `encode-lessons-in-structure`, `prove-it-works`, `explain-the-number`.

Repo này là public. Case benchmark lấy từ lỗi thật được viết lại thành code tổng hợp. Bảng nối với lỗi gốc chỉ lưu ở máy của người chạy pilot.

---

## 1. Mục tiêu

| Chỉ số | Cách đo | Ngưỡng để dùng QStack làm gate bắt buộc |
|---|---|---|
| False green | Số case có blocker mà gate vẫn `PASS` / số case có blocker | 0 trên bộ benchmark |
| Recall | Số lỗi có nhãn bắt được / tổng số lỗi có nhãn | ≥ 80%, và ≥ 90% với lỗi blocking |
| Precision | Số finding đúng / tổng số finding | ≥ 70% |
| Blocker sai | Số case sạch bị `BLOCKED` | ≤ 1 case trên 10 case sạch |
| Ổn định | Kết quả của 2 lần chạy và 2 provider | Chênh lệch recall ≤ 10 điểm phần trăm |
| Chi phí | Token và thời gian cho mỗi ticket | Mức standard không vượt quá 1,5 lần bản hiện tại |

Trước khi đạt các ngưỡng này, QStack chạy ở chế độ báo cáo, song song với cách review đang dùng.

Phạm vi: dùng chung cho mọi project (Android Kotlin/Java, Flutter, Python…). Phần riêng của từng project nằm trong cấu hình và gói kiến thức của repo đó.

---

## 2. Những gì đã lọt qua trong pilot

### 2.1 Lỗi review bỏ sót

| Nhãn | Dạng lỗi | QStack bắt được? | Nguyên nhân trong QStack | Case |
|---|---|---|---|---|
| L1 | Migration: bộ lọc log mới hẹp hơn logger cũ (code cũ giữ mọi dòng chứa một từ khoá) | Không. Còn ghi AC là "đã xác minh" | Không có góc nhìn giữ nguyên hành vi cũ. AC được tính covered chỉ bằng lập luận | QS16 |
| L2 | Callback xác thực của SDK để trống, luồng upload chờ mãi | Không | Lỗi nằm ở file không đổi. Finding bắt buộc phải gắn vào dòng có thay đổi (`state.py:213-216`), nên không ghi vào được | QS17 |
| L3 | Parse ngày từ tên file không bắt exception, vòng upload lỗi lặp lại | Có, nhưng ghi sai tần suất | Con số lấy từ tên biến, không từ log đo được | QS18 |
| L4 | Worker đọc lại toàn bộ bộ đệm log sau mỗi lần restart | Không | Không có góc nhìn vòng đời | QS19 |
| L5 | Worker tự bắt exception, nên lý do restart luôn là "stopped" | Không | Không có góc nhìn lỗi bị nuốt | QS20 |
| L6 | Một nguồn đưa file vào hàng chờ mà không kích hoạt cleanup | Có | — | QS21 |
| L7 | Gọi tiến trình root không có timeout | Không | Không có góc nhìn treo | QS22 |
| — | File tạm được tính là blocker, dù bộ lọc đuôi file đã loại nó | Gắn blocker sai | Blocker không cần tình huống kích hoạt được. Gate tính mọi blocker chưa dismiss (`state.py:238-243`) | QS26 |

### 2.2 Lỗi sau khi sửa (lọt qua test trên máy, unit test và một lần review)

| Mã | Dạng lỗi | Case |
|---|---|---|
| M1 | Cleanup lấy danh sách một lần rồi xoá, trong khi uploader đang xoá song song: xoá thừa hoặc dừng giữa chừng | QS23 |
| M2 | Đổi tên marker thất bại chỉ ghi log, archive vẫn được upload thiếu marker | QS24 |
| M3 | Spec nói "tổng dung lượng file zip", code tính và xoá mọi loại file | QS25 |

### 2.3 Lỗi quy trình

| Mã | Lỗi | Biểu hiện |
|---|---|---|
| P1 | Quy tắc không đi theo agent | Cùng một quy tắc làm việc bị nhắc lại hơn 15 lần qua các phiên. Bài học của QStack chỉ lưu theo từng task (`cli.py:247-256`) |
| P2 | Kết luận vượt bằng chứng | Đo một lần rồi kết luận "lỗi có từ trước, không sửa"; các con số ước lượng không có nguồn |
| P3 | Sửa theo từng vòng review | Bản sửa qua được đúng kịch bản của nó, rồi vòng review sau mới thấy lỗi mới |
| P4 | Không có bảng ai ghi, đổi tên, xoá file nào | Một loại file có thể kẹt mãi sau khi đổi luật xoá |
| P5 | Đọc spec không đúng từng chữ | "Giới hạn tổng dung lượng file zip" thành "giới hạn hàng chờ" |
| P6 | Sửa ngoài phạm vi | Phiên của ticket khác sửa code của ticket này ở repo khác |
| P7 | Test trên máy để lộ dữ liệu | File test bị upload lên storage staging |

### 2.4 Những điểm mạnh cần giữ nguyên
- Fingerprint gồm base, HEAD, tree của candidate và hash contract (`cli.py:53-59`). Code hoặc AC đổi thì evidence cũ mất hiệu lực.
- Check lưu mã thoát thật, kiểm tra fingerprint trước và sau khi chạy (`cli.py:96-139`).
- Reviewer phải khác ID với tác giả. Mức deep cần 2 review đủ coverage.
- Dismiss phải có người quyết định và lý do. Finding gốc vẫn còn trong lịch sử.
- Gate ký được và kiểm tra được trên CI.

---

## 3. Nguyên tắc thiết kế

1. **Bài học thành cấu trúc, không thành chữ.** Nếu gate hoặc CLI kiểm tra được thì làm thành trường dữ liệu, check hay quy tắc gate. Chỉ khi cần phán đoán mới thêm vào playbook, và phải kèm ví dụ lỗi đã xảy ra.
2. **Đo trước khi sửa và sau khi sửa** trên cùng bộ benchmark.
3. **Lõi chung, phần riêng nằm trong cấu hình.** Không viết cứng gì cho một nền tảng cụ thể vào lõi.
4. **Tương thích ngược.** Database và review cũ vẫn đọc được. Đổi schema thì tăng `SCHEMA_VERSION` (`state.py:13`) và có kiểm tra nâng cấp.
5. **Repo public không chứa code của project dùng QStack.** Case benchmark là code tổng hợp.
6. **Mỗi giai đoạn là một PR nhỏ**, có test, và có trình bày thiết kế trước khi code.

---

## 4. Các giai đoạn

Thứ tự triển khai đã duyệt là G0 → G1–G3 → G4–G8, kèm test chức năng. Cả hai mốc đo lại và pilot thật được hoãn đến đợt kiểm chứng sau. Giữ các ngưỡng ở mục 1 làm điều kiện trước khi bật gate bắt buộc.

### G0. Đo mốc ban đầu theo playbook eval

**Mục đích:** biết QStack hiện tại bắt được bao nhiêu, để mọi cải tiến sau có số so sánh.

**Bộ case:** QS16–QS27 trong `examples/review_corpus.json`, đã có trong repo (bảng ở mục 2). Nhãn G0 đánh dấu QS26 và QS27 là case sạch. Hai kịch bản writer bổ sung được tách riêng để giữ nguyên đối chứng. Trường tuỳ chọn `context` chứa file không đổi mà lỗi phụ thuộc vào. Prompt hiện tại không gửi các file này, giống `lqh run-agent` chỉ gửi patch.

**Cách chạy:**
1. Chốt trước: biến thể (QStack `401e5d8` là nhóm đối chứng), danh sách case, cách chấm, ngưỡng ở mục 1.
2. Prompt không lộ là đang chấm: không có chữ "bug", "benchmark", "label" trong ticket hay tên file.
3. Mỗi review chạy trong phiên mới, thư mục trống, không có tool, để reviewer không đọc được nhãn.
4. Mỗi case chạy 2 lần trên 2 provider. Nếu chỉ có một provider, ghi rõ đó là giới hạn của lần đo.
5. Ghép finding với nhãn theo file, tình huống kích hoạt và hậu quả, rồi chạy `python examples/review_benchmark.py score`.
6. Ghi riêng: token, thời gian, chi phí.

**Kết quả:** `examples/benchmark_baseline_401e5d8.json` và một đoạn trong `docs/plan.md`.

**Lưu ý:** với bản hiện tại, reviewer **không thể** ghi finding của QS17, vì lỗi nằm trong file không đổi. Đây là kết quả mong đợi, và là lý do của G1.

**Trạng thái:** đã đo 24 lượt với Codex Sol Medium. Xem [baseline](../examples/benchmark_baseline_401e5d8.json).

---

### G1. Bậc bằng chứng, phân loại finding, quy tắc gate

**Giải quyết:** P2, blocker sai (QS26), AC "đã xác minh" bằng lập luận (L1), lỗi ngoài diff (L2).

**Schema review phiên bản 2:**

```json
{
  "reviewer": "reviewer-1",
  "provider": "codex", "model": "model-id",
  "fingerprint": "...",
  "scope": "...",
  "coverage": {
    "AC1": {"status": "covered", "evidence": "...", "evidence_level": 4, "check": "unit-tests"}
  },
  "findings": [{
    "id": "F1", "severity": "blocker", "state": "proven",
    "path": "src/upload/Queue.kt", "line": 120, "side": "after",
    "anchor": "changed",
    "trigger": "...", "impact": "...", "evidence": "...",
    "evidence_level": 3,
    "artifact": null
  }]
}
```

**Bậc bằng chứng** (theo thang của `blast-radius`):

| Bậc | Nghĩa | Ví dụ |
|---|---|---|
| 1 | Chỉ khẳng định | "Chắc là không sao" |
| 2 | Chỉ ra dòng code | `file:line` thật |
| 3 | Lần từng bước, chứng minh trường hợp xấu xảy ra hoặc không xảy ra được | Đi qua từng nhánh |
| 4 | Đã chạy script hoặc test gọi code thật | Có lệnh và output |
| 5 | Tái hiện trên app hoặc thiết bị thật | Có log và hash của bản build |

**Trạng thái finding:**
- `proven`: cần bậc ≥ 3 và `trigger` cụ thể, kích hoạt được với code hiện tại. Blocker `proven` làm gate `BLOCKED`.
- `suspected`: bậc 2, hoặc tình huống kích hoạt chưa chắc. Gate `PENDING` với lý do "cần kiểm tra". **Không bỏ** finding này (khác `interrogate`), vì lỗi treo hay race rất khó chứng minh bằng một lần chạy. Finding được đóng bằng một review mới nâng lên `proven`, hoặc bằng dismiss có bằng chứng.
- `note`: không ảnh hưởng gate.

**Gắn finding vào code (`anchor`):**
- `changed` (mặc định): như hiện tại, phải là dòng có thay đổi.
- `context`: dòng ở file không đổi. Bắt buộc thêm `related` trỏ tới một dòng có thay đổi, và giải thích vì sao thay đổi đó làm lỗi này có hậu quả. CLI kiểm tra dòng đó có tồn tại trong tree của candidate.

**Dismiss:**
- Dismiss một finding `proven` hoặc `suspected` cần `evidence_level` ≥ 4 và `artifact` (đường dẫn output, log, hoặc lệnh kèm kết quả).
- Lý do "có từ trước" (`--kind pre-existing`) cần thêm commit cũ. CLI kiểm tra file đó có cùng nội dung ở commit cũ (`git show <commit>:<path>`).

**Coverage:**
- AC `covered` cần `evidence_level` ≥ 4 và tên một check đã chạy, có `exit_code == 0` trên fingerprint hiện tại.
- AC chỉ có lập luận được ghi là `covered-by-reasoning`. Ở mức deep, trạng thái này làm gate `PENDING`. Ở mức fast và standard thì được chấp nhận, nhưng báo cáo ghi rõ.

**Con số trong finding:** nếu `impact` hoặc `evidence` có số đo (thời gian, tần suất, dung lượng), phải có `artifact` hoặc ghi rõ "chưa đo". Điểm này đưa vào playbook theo nguyên tắc `explain-the-number`.

**File cần sửa:** `lqh/state.py` (`review_record`, `gate_status`, `SCHEMA_VERSION`), `lqh/cli.py` (dismiss, `agent_prompt`), `lqh/playbook/review.md`, `lqh/ci.py` (manifest), `examples/review.json`.

**Tương thích ngược:** review schema 1 được đọc như sau: `blocker` → `proven` bậc 2, coverage `covered` → `covered-by-reasoning`. Như vậy evidence cũ không trở nên mạnh hơn thực tế.

**Test:** blocker `suspected` cho `PENDING`; dismiss thiếu artifact bị từ chối; "có từ trước" với file đã đổi bị từ chối; finding `context` thiếu `related` bị từ chối; đọc được database schema 1.

**Hoàn tất khi:** QS26 không còn bị `BLOCKED`; QS17 ghi được finding; test cũ vẫn qua.

---

### G2. Cấu hình project và gói kiến thức

**Giải quyết:** P1, L1, L4, L5, và các khác biệt giữa các nền tảng.

**Vị trí:** `.lqh/` có `.gitignore` là `*` (`state.py:49-51`), nên gói kiến thức dùng chung cho nhóm phải nằm ngoài, trong thư mục `.qstack/` được commit:

```
.qstack/
  config.json          # cấu hình máy đọc
  knowledge/
    rules.md           # quy tắc làm việc của nhóm
    invariants.md      # bất biến, mỗi dòng kèm test và số mong đợi
    known-issues.md    # bug đã biết: ID, vị trí, trạng thái, cách kiểm tra
    legacy.md          # hành vi cũ phải giữ (cho ticket migration)
    evidence.md        # quy tắc bằng chứng riêng (ví dụ chặn upload khi test)
```

`config.json`:

```json
{
  "generated_paths": ["**/*.g.dart", "**/*.freezed.dart", "**/*.mocks.dart", "lib/l10n/generated/**"],
  "high_risk_paths": ["pubspec.lock", "**/AndroidManifest.xml", "**/build.gradle*"],
  "check_timeouts": {"flutter-tests": 600, "unit": 300},
  "knowledge_budget_bytes": 4000
}
```

**Thay đổi:**
- `tier_for` (`state.py:170`): bỏ qua `generated_paths` khi đếm file và dòng; `HIGH_RISK` (`state.py:15`) cộng thêm `high_risk_paths`. Sửa chỗ `lockfile` không khớp `pubspec.lock`.
- `bounded_patch` (`repository.py:87`): không gửi file sinh tự động cho reviewer, chỉ ghi tên.
- `run_check` (`cli.py:96`): không truyền `--timeout` thì lấy từ `check_timeouts` (mặc định hiện tại 120 giây, `cli.py:374`).
- `candidate` (`cli.py:53`): đưa hash của `.qstack/` vào fingerprint.
- `agent_prompt` (`cli.py:155`): đưa gói kiến thức vào prompt, trong giới hạn `knowledge_budget_bytes`. Prompt bị giới hạn 16.000 byte (`agent.py:18`), patch ở mức deep là 12.000 byte (`state.py:12`). Cần chọn:
  - (a) nâng giới hạn prompt theo mức (fast 16KB, standard 24KB, deep 40KB);
  - (b) giữ nguyên và rút gọn gói kiến thức xuống khoảng 3KB.

  Đề xuất (a).
- Các playbook có bước đầu "đọc `.qstack/knowledge/`".
- Review JSON có thêm khối `known_issues`: mỗi ID trong `known-issues.md` có trạng thái `still-present`, `fixed` hoặc `not-affected`, kèm bậc bằng chứng. Mức deep thiếu khối này thì `PENDING`.
- Lệnh `lqh init-knowledge` tạo khung các file.

**Test:** file sinh tự động không làm nâng mức; `pubspec.lock` nâng lên deep; đổi `knowledge/` làm đổi fingerprint; thiếu `known_issues` ở mức deep cho `PENDING`.

**Hoàn tất khi:** đo lại với gói kiến thức tổng hợp cho QS16–QS25, recall tăng so với mốc ban đầu, precision không giảm quá 5 điểm phần trăm.

---

### G3. Góc nhìn bắt buộc khi review và khi sửa

**Giải quyết:** P3, P4, P5, L4, L5, L7.

| Mã | Góc nhìn | Câu hỏi bắt buộc |
|---|---|---|
| V1 | Giữ nguyên hành vi cũ | Code bị xoá từng làm gì (bộ lọc, thư mục, tần suất)? Code mới làm việc đó ở đâu? |
| V2 | Đường thất bại | Mỗi lệnh có thể thất bại (rename, delete, move, send, parse, trả về Boolean hoặc null): nếu thất bại, bước sau còn chạy không? |
| V3 | Treo | Có callback có thể không bao giờ được gọi, lệnh chờ không timeout, vòng lặp không điểm dừng không? |
| V4 | Vòng đời | Khởi động lại, dừng giữa chừng, bị kill, chạy lại trong cùng một giây thì sao? |
| V5 | Nơi dùng thư mục | Với mỗi thư mục hoặc định dạng bị đổi: mọi nơi ghi, đổi tên, đếm, xoá, upload nó |
| V6 | Code làm gì thay thế | Khi một điều kiện bỏ qua, giữ lại hay chặn: code làm gì thay vào đó, và việc đó còn cần không? |
| V7 | Đúng chữ của spec | Trích nguyên văn câu spec và đối chiếu code |
| V8 | Lỗi bị nuốt | Exception bị bắt ở đâu, thông tin nào mất trước khi tới người đọc log? |

**Thay đổi:**
- Review JSON có khối `lenses`: mỗi mã V1–V8 có `status` là `checked`, `not-applicable` hoặc `gap`, kèm một câu bằng chứng.
- Mức deep: cả 8 phải có trạng thái. Mức standard: bắt buộc V2, V5, V7. Mức fast: không bắt buộc.
- Contract có thêm `kind` (`bug`, `feature`, `migration`, `refactor`). Với `migration`, V1 không được là `not-applicable`.
- `playbook/review.md` và `playbook/design.md`: mỗi góc nhìn kèm một ví dụ lỗi đã xảy ra.
- Checkpoint `implementation` của một candidate sửa lại (fingerprint mới sau khi đã có review) phải trả lời V2, V5, V6.

**Hoàn tất khi:** mỗi case QS16–QS25 được bắt ít nhất ở 1 trong 2 provider.

---

### Mốc đo lần 1 (sau G1–G3)

Chạy lại G0 với cùng provider, model và số lần chạy. Ghi bảng trước và sau, chi phí tăng bao nhiêu, case nào vẫn lọt và lý do. Mốc đo này xác định liệu false green đã về 0 ở G1–G3. Dùng commit G1–G3 [`ccbb693`](https://github.com/Scrdoctor1412/qstack/commit/ccbb693ac0fa81b6a64a5bb03b4e160e7477772d) để đo mốc này sau khi hoàn tất triển khai.

Đã thực hiện 24 lượt mù ngày 09/12/2026 với Codex GPT-6.2 Sol Medium trên `ccbb693`. Mỗi lượt dùng một phiên mới. Đã đưa file context không đổi vào QS17 và QS26, đồng thời cấp kết quả check cục bộ cho QS26 và QS27. Số đo so sánh hai workflow với cùng nhãn G0. Context và check được cấp thêm có thể ảnh hưởng kết quả.

| Chỉ số trên findings thô | G0 full | G1–G3 full | G0 selected | G1–G3 selected |
| --- | ---: | ---: | ---: | ---: |
| Recall và blocking recall | 81,8% (9/11) | 81,8% (9/11) | 63,6% (7/11) | 63,6% (7/11) |
| Precision | 36,0% | 33,3% | 30,4% | 28,0% |
| Tổng token | 142.334 | 161.785 | 142.127 | 160.950 |

QS17 được tìm thấy ở cả hai biến thể khi có context. QS25 full nêu sai hậu quả theo nhãn, còn QS23 selected bỏ sót lỗi xóa thừa do tổng dung lượng cũ. QS19 full mô tả đúng replay nhưng trỏ sang file worker, nên vẫn không khớp quy tắc chấm theo file. Tổng token tăng 13,5%. Chi phí API tương đương theo biểu phí đã ghi ở G0 là 0,8217 USD so với 0,5485 USD. Mức tăng chịu ảnh hưởng của token cache. Chi phí tài khoản thực tế chưa được đo.

Validator tại mốc lịch sử từ chối cả 24 báo cáo vì model trả `coverage` dưới dạng danh sách. Mốc này chưa có số đo false green hay blocker sai của gate. Bản đầy đủ đã có bản sửa cấu trúc prompt ở commit `940b952`, sẽ dùng ở lượt kiểm chứng G1–G8. [Tổng hợp và cách đo](../examples/benchmark_g1_g3_ccbb693.json).


---

### G4. Reviewer khác provider ở mức deep

- Review lưu `provider` và `model`. `run-agent` tự điền; review tương tác phải khai báo.
- Mức deep: 2 review đủ coverage phải thuộc 2 provider khác nhau.
- `review_benchmark.py agreement` báo thêm finding chỉ một provider tìm ra.
- Giới hạn: provider do người dùng tự khai, chưa ràng buộc danh tính ngoài CI.

### G5. Check thất bại trên base, qua trên candidate

Theo playbook `bug-fix` của pstack.
- Contract cho phép đánh dấu check là `regression` và khai báo `regression_paths`.
- `lqh check TASK NAME --on base`: tạo worktree tạm từ base, chép đè các file test trong `regression_paths`, chạy check và ghi kết quả riêng.
- Với `kind: bug`: gate yêu cầu ít nhất một check `regression` thất bại trên base và qua trên candidate.

### G6. Check trên thiết bị và skill kiểm tra app

- Contract có loại check `device`:
  ```json
  "device-checks": {
    "rotation-on-restart": {
      "skill": "verify-app",
      "steps": "kill service khi còn file 300 MB, đo thời gian tới khi restart",
      "expect": "restart trong < 10 giây",
      "uploads": "blocked: cách chặn upload"
    }
  }
  ```
- `lqh device-result TASK NAME --artifact DIR --build-hash HASH --cleanup-confirmed`: CLI kiểm tra thư mục artifact, lưu hash từng file, bắt buộc xác nhận cleanup. Build khác thì kết quả không còn hiệu lực.
- Mẫu skill kiểm tra app theo `create-verification-skill` (Launch, Doctor, Drive, Evidence, Cleanup), cho Android/adb và Flutter. Mục Cleanup bắt buộc ghi: có upload không, chặn bằng cách nào, đã dọn những gì.
- Giới hạn: gate kiểm tra được artifact có tồn tại và hash khớp, nhưng không kiểm tra được bên trong artifact nói gì. Reviewer phải đọc artifact.

### G7. Phạm vi sửa và spec nguyên văn

- `allowed_paths` trong contract: gate cảnh báo file ngoài danh sách; ở mức deep thì `PENDING` cho tới khi có người xác nhận (`lqh accept-scope`).
- Mỗi AC có `source_quote`, là câu nguyên văn của ticket. CLI kiểm tra câu đó có trong ticket đã lưu.

### G8. Bài học trở thành quy tắc

Theo `reflect` và `encode-lessons-in-structure`.
- `lqh learn` dùng được bất cứ lúc nào, không chỉ sau `PASS` (`cli.py:249`). Thêm `--source`: `review-miss`, `post-merge-bug`, `user-correction`, `wasted-work`.
- Mỗi bài học có `route`:
  - `check`: thành check, lint hoặc quy tắc gate;
  - `knowledge`: vào `.qstack/knowledge/` kèm ví dụ lỗi;
  - `playbook`: đề xuất sửa playbook;
  - `benchmark`: thành case tổng hợp mới.
- `lqh learn --promote ID` ghi bài học vào file kiến thức và in diff để commit.
- Bài học không ghi số liệu dễ thay đổi như SHA, phiên bản, số đếm.

### Mốc đo lần 2 và chạy thử thật

1. Chạy lại toàn bộ benchmark.
2. Chạy thử ở chế độ báo cáo trên 1 ticket Android có test trên thiết bị và 1 ticket Flutter có async hoặc lifecycle.
3. Ghi: lỗi QStack bắt được mà cách hiện tại bỏ sót, và ngược lại; thời gian thao tác của người; số lần gate báo sai.
4. Đạt ngưỡng ở mục 1 thì bật gate bắt buộc trên một repo. Không đạt thì ghi lý do và quay lại giai đoạn tương ứng.

#### Kết quả benchmark G1–G8

Đã chạy 24 lượt mù ngày 09/12/2026 trên `bf74b01`, cùng Codex GPT-6.2 Sol Medium và bộ QS16–QS27 như Mốc 1. Context vẫn được cấp cho QS17 và QS26. Chỉ QS26 và QS27 có check chạy trước review. [Báo cáo và dữ liệu chấm](../examples/benchmark_g1_g8_bf74b01.json).

| Chỉ số | G0 full | G1–G3 full | G1–G8 full | G0 selected | G1–G3 selected | G1–G8 selected |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Recall và blocking recall trên findings thô | 81,8% | 81,8% | 81,8% | 63,6% | 63,6% | 72,7% |
| Precision trên findings thô | 36,0% | 33,3% | 40,9% | 30,4% | 28,0% | 40,0% |
| Tổng token | 142.334 | 161.785 | 161.013 | 142.127 | 160.950 | 160.770 |

Validator chấp nhận 24/24 báo cáo. Ở `full`, QS27 `PASS` và 11 case còn lại `PENDING`. Ở `selected`, 9 case `PENDING` và 3 lượt là preview vì diff chưa đủ để ghi vào gate. Không có blocker theo nhãn được model xếp `proven`. Các lỗi khớp nhãn đều được xếp `suspected`. QS19 vẫn lọt ở cả hai biến thể, QS23 full bỏ sót lỗi xóa thừa do tổng dung lượng cũ.

Trong các case có nhãn blocker, cả 10 lượt full và 7 lượt selected có gate đều `PENDING`. Các case này thiếu check pass nên chưa kiểm chứng được khả năng tránh false green khi những điều kiện khác để `PASS` đã đủ. Phiên đo duy nhất cũng chưa kiểm chứng độ ổn định qua nhiều lượt và provider. Precision và blocking recall còn dưới ngưỡng. QStack tiếp tục ở chế độ báo cáo. Tiến độ pilot được ghi ở phần dưới.


#### Kiểm chứng cục bộ khi check của gate đã pass

Fixture có một yêu cầu từ chối số âm và một check chỉ gọi đầu vào hợp lệ. Cùng một candidate có lỗi và cùng kết quả check đã pass được đưa qua ba báo cáo cố định.

| Báo cáo review | Gate quan sát được |
| --- | --- |
| Tuyên bố đủ coverage và bỏ sót lỗi | `PASS` sai. Phép thử độc lập xác nhận số âm vẫn được chấp nhận. |
| Ghi lỗi là `suspected` | `PENDING` |
| Nâng finding lên `proven` với đường đi cụ thể | `BLOCKED` |
| Case sạch, phép thử độc lập xác nhận số âm bị từ chối | `PASS` |

Fixture xác minh logic gate bằng báo cáo viết sẵn.

#### Lượt đo bổ sung với bằng chứng tái hiện

Đã chạy hai phiên độc lập với Codex GPT-6.1 Terra Medium trên QStack `96b7a95`. Mỗi phiên nhận diff, context, kết quả check luồng bình thường đã pass và output tái hiện riêng. Validator chấp nhận cả hai báo cáo gốc.

| Case tổng hợp | Quan sát khi tái hiện | Finding | Gate | Token vào + ra |
| --- | --- | --- | --- | ---: |
| QS29 | Caller cũ thiếu đối số bắt buộc và dừng trước khi worker khởi chạy | `proven` | `BLOCKED` | 11.757 |
| QS31 | Khi hai writer trùng đích, uploader thấy ZIP 0 byte tại đường dẫn cuối | `proven` | `BLOCKED` | 11.900 |

CLI báo tổng 23.657 token, gồm 8.192 token đầu vào từ cache. Mỗi case có một lượt đo; kết quả chưa đủ để ước tính false green hoặc độ ổn định trên toàn bộ corpus.

#### Tiến độ pilot ở chế độ báo cáo

Pilot dùng Terra Medium với `--trace-failures`. QStack chấp nhận cả năm báo cáo theo phần diff đã chọn.

| Pilot | Kết quả và đối chiếu | Còn cần xác minh |
| --- | --- | --- |
| Android | Bộ test ứng dụng có 237 ca. Cùng tám ca thất bại trên merge base, còn cả năm ca mới liên quan tới pilot đều qua. Thành phần thu log qua 56 test. QStack phát hiện một tình huống xóa file mới hơn khi upload file cũ đồng thời thất bại. Unit test bổ sung tái hiện được hành vi. Lượt đọc test cũng nhận ra chính sách ưu tiên một hàng đợi có thể khác cách hiểu xóa cũ nhất trên tổng hai hàng đợi. Ba finding watchdog thiếu ngữ cảnh về nơi khởi tạo, UID dùng chung hoặc cách sinh mã lỗi. | Chốt phạm vi của thứ tự xóa. Kiểm tra migration, watchdog, rotation và giới hạn dung lượng trên đúng cặp build staging. Tài liệu staging cũ chưa định danh cặp build đang review. |
| Flutter | Lượt review ban đầu chỉ ra widget test tự thiết lập key mà màn hình thật phải tạo khi chuyển phiên. Lượt review theo phần diff sau đó báo thiếu bằng chứng thực thi và bỏ sót khoảng trống cụ thể về key. CI build debug thành công. Bước kiểm tra định dạng thất bại nên CI bỏ qua analyze và test. Báo cáo triển khai ghi chín widget test cục bộ qua. | Chạy luồng mở lịch sử, cuộn lên, chuyển phiên đang tải rồi quay lại trên đúng build. Kiểm tra tin nhắn mới nhất và phần cuối của tin nhắn dài. |

Chưa đủ dữ liệu để tính tỷ lệ false green hoặc mức tiết kiệm thời gian của hai pilot. Tiếp tục dùng QStack ở chế độ báo cáo.

#### Đo độ ổn định của bước sàng lọc

Trên QS16–QS27 bản `full`, Terra Medium với `--trace-failures` đạt 55,6% precision và 90,9% blocking recall trước sàng lọc. Hai hướng dẫn sàng lọc được so trên cùng finding. Điểm dưới đây tính trên danh sách ưu tiên `keep`. Các finding `needs-evidence` vẫn cần người review xem xét.

| Hướng dẫn sàng lọc | Precision | Blocking recall | Số blocker giữ ở hai lượt lặp trên nhóm khó |
| --- | ---: | ---: | --- |
| Prompt gốc | 57,1% | 72,7% | Chưa đo lặp |
| Phân biệt yêu cầu với giả định bổ sung | 66,7% | 90,9% | 3/4 và 1/4 |
| Thêm yêu cầu đối chiếu caller khi chữ ký đổi | 60,0% | 81,8% | 4/4 và 3/4 |

Bản kiểm tra caller phân biệt được QS28 thiếu caller và QS29 có caller trong lượt kiểm tra bổ sung. Hai prompt thử nghiệm đều giữ được hai blocker ở cả hai lượt trên một tập bốn case tổng hợp mới, gồm hai case sạch. Tập nhỏ và một provider chưa đủ để xác nhận độ ổn định. Sàng lọc dùng khoảng 12.600 token cho mỗi báo cáo trong nhóm khó.

Ưu tiên tiếp theo là hoàn tất hai lượt kiểm tra thiết bị ở trên, giữ finding cần bằng chứng trong danh sách review và lặp phép đo có đối chứng qua provider thứ hai. Chỉ xem xét gate bắt buộc khi có dữ liệu đáp ứng các ngưỡng ở mục 1.


---

## 5. Phụ thuộc và công sức ước tính

| Giai đoạn | Phụ thuộc | Công sức | Đổi schema |
|---|---|---|---|
| G0 | — | 1–1,5 ngày | Không |
| G1 | G0 | 1,5 ngày | Có |
| G2 | G1 | 1,5 ngày | Có |
| G3 | G1 | 1 ngày | Có |
| Đo lần 1 | G1–G3 | 0,5 ngày | — |
| G4 | G1 | 0,5 ngày | Có |
| G5 | G1 | 1 ngày | Có |
| G6 | G1 | 1,5 ngày | Có |
| G7 | — | 0,5 ngày | Có |
| G8 | G2 | 1 ngày | Có |
| Đo lần 2 và chạy thử | Tất cả | 2–3 ngày | — |

Các thay đổi schema của G1–G3 gom thành một lần nâng cấp (schema 2). G4–G8 chỉ thêm trường mới và vẫn đọc được dữ liệu schema 2.

Chi phí đo tham khảo: một review mù với Sonnet, không có tool, khoảng 11.000 token (≈ 0,07 USD theo giá API). Đo đủ 27 case × 2 biến thể × 2 lần là 108 review cho mỗi model.

---

## 6. Rủi ro

| Rủi ro | Cách giảm |
|---|---|
| `evidence_level` do model tự khai, có thể khai cao hơn thực tế | Bậc 4–5 bắt buộc có artifact mà CLI kiểm tra được. Benchmark đo tỉ lệ khai sai |
| Gói kiến thức làm tăng token và có thể làm reviewer chỉ tìm những gì đã biết | Có giới hạn byte. Benchmark có case sạch và case lỗi không nằm trong kiến thức |
| Gate khắt khe làm người dùng bỏ qua QStack | Mức fast và standard giữ nhẹ. Chế độ báo cáo trước. Mỗi lần `PENDING` ghi rõ còn thiếu gì |
| Benchmark tổng hợp không giống lỗi thật | Thêm case từ mọi lỗi lọt sau này (G8). Chạy thử trên ticket thật |
| Finding `suspected` tích luỹ mà không ai xử lý | Gate liệt kê trong `missing`. `resume` gợi ý bước kiểm tra rẻ nhất cho từng finding |
| Thay đổi fingerprint làm hỏng evidence đang dở | Nâng cấp schema có backup (`lqh backup`) và test đọc dữ liệu cũ |

## 7. Ngoài phạm vi
- Tự động sửa code dựa trên finding.
- Đăng comment lên PR hoặc hệ thống ticket.
- Ràng buộc danh tính thật của reviewer ngoài CI.
- Các phần chỉ chạy trên Cursor của pstack.

## 8. Điểm cần chốt
1. Tên thư mục gói kiến thức: `.qstack/`?
2. Giới hạn prompt: (a) nâng theo mức hay (b) giữ 16KB?
3. AC chỉ có lập luận ở mức deep: `PENDING` hay chỉ cảnh báo?
4. Baseline dùng Codex với GPT‑6.2 Sol Medium. Đo lại dùng cùng cấu hình để so sánh.
5. Có thêm case Flutter vào G0 ngay không?

## Trạng thái triển khai G1–G8

Schema 2 giữ dữ liệu task và báo cáo cũ. Các báo cáo cũ dùng lại được ở chế độ đọc và coverage cũ chỉ có giá trị lập luận. Cấu hình dùng `.qstack/` và cung cấp prompt 16/24/40 KB theo tier. Deep cần coverage dựa trên check, các góc nhìn bắt buộc và reviewer từ hai provider.

Lượt triển khai này kiểm tra chức năng bằng test và fixture cục bộ. Đã đo G1–G3 và G1–G8 trên cùng tập QS16–QS27. Pilot Android và Flutter đang thu thập đầu vào và bằng chứng theo phần Tiến độ pilot. Dùng chế độ báo cáo cho đến khi đạt các ngưỡng trong mục 1.

## Fixture bổ sung cho nhận định blocker

Các case QS28–QS31 nằm trong [corpus bổ sung](../examples/review_followup_corpus.json). Dùng kết quả của nhóm này riêng khi so với G0 vì đầu vào và nhãn khác.

| Case | Điều kiện | Kết quả mong đợi |
| --- | --- | --- |
| QS28 | Diff đổi chữ ký nhưng chưa thấy caller còn dùng chữ ký cũ | `suspected`, gate `PENDING` |
| QS29 | Cùng diff, có caller không đổi gọi theo chữ ký cũ và thực tế ném `TypeError` | `proven`, gate `BLOCKED` |
| QS30 | Mỗi đích chỉ có một writer tại một thời điểm | Uploader chỉ thấy ZIP hợp lệ sau rename |
| QS31 | Trên POSIX, hai writer mở cùng đường dẫn tạm trước khi rename | Uploader có thể thấy ZIP 0 byte ở tên cuối |

Dùng `python examples/review_benchmark.py --corpus follow-up list` để liệt kê. Dùng `python examples/review_benchmark.py --corpus follow-up prompt QS29 full --include-context` để in prompt kèm caller không đổi. Bật `--include-context` cho cả hai biến thể nếu so theo thiết kế có context. Dùng cùng lựa chọn `--corpus follow-up` khi chạy `score` hoặc `agreement`.

Fixture cục bộ xác minh trạng thái gate cho hai báo cáo do người viết và hành vi ZIP cho hai cách ghi. Lượt đo Terra với bằng chứng tái hiện cho QS29 và QS31 được ghi trong kết quả Mốc 2.
