# 社区电台返听与场记服务

节目夹提供每期社区资讯的文字、稿源、源块和切点。制作员冻结节目带并投递口述，值机员在监听中回收启动延时，下一班用场记核对听众实际收到的内容。输出是一条确定性的文字实录，使用固定时长的源块作为走带和计量单位。

## 本地运行

需要 Python 3.11，使用标准库。完整回归入口由控制台提供。在项目根目录运行 `python3 -B check_project.py`。生活周期演示使用 `python3 -B demo.py`，在临时目录创建两份数据库并通过真实环回 HTTP 请求走完整流程。演示先核对业务结果，再输出一行 `POINTWISE_SCENARIO`。可用 `python3 -B -m unittest discover -s tests -t . -v` 直接运行同一套测试。

要保留本地场次，在两个终端分别启动制作端和返听端。二者使用不同 SQLite 文件。

```text
python3 -B -m editorial.service --db desk.sqlite --port 8761 --peer http://127.0.0.1:8762
python3 -B -m playout.service --db playout.sqlite --port 8762 --peer http://127.0.0.1:8761
```

两个入口均支持 `--init-only`。初始化补齐表及索引，保留已经录入的节目、会话和实绩。固定样例通过节目接口导入。服务监听 IPv4 环回地址，端口可以改配。

## 一班的操作顺序

1. 制作员将 `samples/evening.json` 提交为冻结节目版。块从 1 起按提交顺序连续，统一使用 `block_ms` 毫秒。每块提交 `block`、`duration_ms`、`content`、`source_id`。标记由 `name` 和 `block` 组成，必须引用本版已有块。`silence` 只接受正文恰为空串的块。正文为空但未声明的块仍正常走带。
2. 值机员用该版打开 `S` 并设置一块起始延时。返听端原子保存节目快照、会话和初始游标。新录入的 `samples/evening-next.json` 可用于新场，已有场次继续使用各自的冻结版。
3. 申请回收单 `R`，在 `end` 所指的块 5 之前归还一块。当前静音候选为 2、4，初选 2，实际归还为零。会话内已承诺的量占用启动延时。候选按截止时间分配，每块至多归属一笔实际回收。
4. 制作员投递固定稿 `C` 到块 2。只要目标还可输出且保住它后仍能兑现原回收，就确认。每个源块可承载一笔口述，口述追加在该块的原稿实录中。只剩块 2 能兑现回收时拒绝补句。
5. 返听逐块推进。已确认块 2 输出原稿出处及 `C`，从块 4 略过一块。若块 2 先实略过，查实后拒绝该补句，块 4 正常输出。略过提示到得迟时，返听用当前稿件、游标、截止与剩余回收评估它。
6. 制作员、值机员分别查 `C`、`R`、原推进号和实效。回收 `actual` 只数原截止前已经提交、属于本单的实际略过。同号重投不会多走一块，达到原数量才完成。临时未能查实补句时，制作端显示 `pending` 且不发成功首执。
7. 到达并处理段末块后，值机员按交班号签发场记。段末包含在源序场记中。场记要求段内实绩齐全，凡截止点在本段内或在本段已略过的回收都已经结清。
8. 换版或重开后，下一班按原交班号领取冻结的原稿、实播口述、略过原因、回收出处和首执。

## JSON HTTP 接口

POST 接受 JSON 对象，GET 使用表中的同名查询参数。标识和稿源使用最长 128 字符的非空文本，正文最长 65536 字符，业务整数最大 2147483647。各类原号在所属端点的编号空间内唯一。

| 服务 | 请求 | 字段或查询参数 | 结果 |
| --- | --- | --- | --- |
| 制作 | `POST /edition` | `edition_id`, `programme_id`, `block_ms`, `blocks`, `markers`, `silence` | 校验并冻结整版，原号同版可重复提交 |
| 制作 | `GET /edition` | `edition_id` | 冻结版，包括原稿和静音声明 |
| 返听 | `POST /session` | `session_id`, `edition_id`, `initial_delay` | 固定版的会话、起始延时、当前剩余延时和下一块 |
| 返听 | `GET /session` | `session_id` | 当前会话视图 |
| 返听 | `POST /recover` | `session_id`, `recovery_id`, `quantity`, `cutoff` | 原回收单的受理或拒绝及当前实回结果 |
| 返听 | `GET /recover` | `session_id`, `recovery_id` | `status`, `actual`, `receipt`, `completion_receipt`, `initial_blocks` 等 |
| 制作 | `POST /cue` | `cue_id`, `session_id`, `block`, `content`, `source_id` | 保存原申请并办理，返回确认、待核或拒绝 |
| 制作 | `GET /cue` | `cue_id` | 只读制作端最后持久结果 |
| 制作 | `POST /cue/resume` | `cue_id` | 查证或续办原申请，恢复时不需要重交稿文 |
| 返听 | `POST /advance` | `session_id`, `request_id`，可选 `expected_block` 和 `skip_hint` | 处理当前源块并返回原实效，或返回 `pending`、`rejected`、`ended` |
| 返听 | `GET /advance` | `request_id` | 原推进结果或待核 |
| 返听 | `GET /effects` | `session_id` | 依源序列出实播与实略过 |
| 制作 | `POST /handover` | `session_id`, `report_id`, `marker` | 冻结段末及以前的实绩、回收证据和首执 |
| 制作 | `GET /handover` | `report_id` | 冻结场记及首执 |

`expected_block` 针对投递时预期的游标。不传时处理当前块。`skip_hint` 是含 `block`、`recovery_id` 的安排提示。只有在现场仍合格且不妨碍其他义务时才采用提示，最终办理以下一次实际提交为准。`initial_blocks` 固定显示本单受理时的候选分配。

正常办理结果用 HTTP 200，并通过 `status`、`reason` 和 `receipt` 区分。回收状态为 `accepted`、`partial`、`completed` 或 `rejected`。补句状态为 `pending`、`confirmed` 或 `rejected`。实际推进成功返回 `advanced` 和一个 `effect`。未知号或版为 404，已绑定原号改参为 409，格式错误为 400，非法业务输入或证据未齐为 422。暂不可连接的通用对端请求可返回 503，补句核实或场记取证若失答则返回待核。过早签发没有固定场记，可在证据齐备后原参重试。

两端之间使用返听端 `POST /cue-delivery` 和 `GET /cue-delivery?cue_id=…` 办理或核回原稿，并使用 `GET /evidence?session_id=…` 读取一份一致的场记证据。制作员使用制作端的补句入口。实略过、可播稿、推进结果和回收证据在返听端提交，制作端另行保存补句首执和固定场记。返听断开制作端后仍可输出已掌握的节目与稿件，并履行可确定的回收。

### 静音实略的回收归属更正

开场 `POST /session` 可带可选布尔 `credit_correction`（默认 `false`），仅新开会话生效，原会话号重投须与原开场一致，否则 409。启用场次每会话最多成功改归一次。制作端 `POST /recovery-correction` 接收 `correction_id`、`session_id`、`request_id`（已成立静音实略的原推进号）、`recovery_id`（同场目标单）：原单须已结清、目标单须已受理且仍欠量、实略块须早于目标截止，且改归后所有欠量仍能按原量与截止排开；任一条件不满足或无解返回 409，未知引用 404，字段无效 400，裁决未明返回 202 `pending` 并可原参续办。`GET /recovery-correction?correction_id=…` 只读制作端已知裁决（办成返原结果、待核 202、未知 404），不续办、不走带。

返听端内部以 `POST /recovery-correction` 原子办理并幂等复领同一更正号；更正只写入归属账（`credit_corrections`），不改写 `/advance` 首执、`/effects` 实录、游标与剩余延时。`/recover` 的 `actual`/状态、补句准入、推进选块与 `/evidence` 核账一律按有效归属计算。已签场记的 `recoveries` 一旦引用两张涉单中任一单，更正退回 409；更正先成立时，早于更正取得的旧证据在场记签发处返回 202，须原参重试取新证据。新场记的 `timeline[].effect` 保持原实效（含原归属），`timeline[].recovery` 指向有效归属单，`recoveries` 按有效归属核账，并在用到更正依据时顶层列 `correction_id`。未启用场次与已签旧场记完全沿用原路径。

`python3 -B credit_rehearsal.py baseline` 展示未开启改归的原 A/A/B 结果；`feature` 运行 `correction_first`、`sign_first`、`deadline_rejects`、`disconnected`；`overlap` 用 `--method/--path` 选择要暂扣的取证响应（默认暂扣 `GET /evidence`）；`peer-loss` 用相同参数选定一次已实际执行但回包被扣的双端请求（本工程返听更正办理腿为 `POST /recovery-correction`）。

## 回归覆盖

`tests/test_preparation.py` 验证原带保留、会话钉版及坏标记拒绝。`tests/test_playout.py` 验证普通播出、推进重投、截止和静音不足，以及多个截止的供给争用。`tests/test_cue_delivery.py` 验证唯一候选保护、两种补句与略过先后、扣掉投递或首答再重开、原号与部分回收。`tests/test_handover.py` 验证过早签发、相关回收未结清和换版后的原样复领。`tests/test_correction.py` 验证开场开关与改参冲突、更正后的有效核账与新场记、签场记锁定、截止无解拒绝、断联待核续办、回包丢失复领和普通会话原行为。扣请求和扣回包由测试内环回转发器执行，业务请求仍访问各自的真实 SQLite 服务。推进顺序由请求明确指定，可复演而无需墙钟或随机种子。
