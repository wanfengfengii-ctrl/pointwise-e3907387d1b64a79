# 社区装裱课堂

周末课堂中，教师把画框和两张饰纸的原始实测值、具名搭边和联合试贴录入馆务。两桌领到各自的副联后可独立离线压合。带班人凭原票验收一幅练习框，归档保留实际使用的搭边。

## 运行

使用 Python 3.11 标准库，从项目目录运行。完整回归入口由运行环境提供。

```sh
python3 -B check_project.py
python3 -B demo.py
```

套件也可用 `python3 -B -m unittest discover -s tests -t .` 直接运行。演示创建三份独立临时库，通过实际 HTTP 入口办理业务并清理临时目录。它先关闭馆务，分别实收两桌副联，再逐桌启动工位办理压合，此时另一桌和馆务均已停服。重开馆务收件并按成品号查询。

日常使用时，三个入口分别指向三份库。`init` 可重复执行，`serve` 也会初始化。既有记录保留，固定版本通过另发新版本更新备课资料。

```sh
python3 -B -m issue.server init --db staff.sqlite
python3 -B -m press.server init --desk A --db desk-a.sqlite
python3 -B -m press.server init --desk B --db desk-b.sqlite
python3 -B -m issue.server serve --db staff.sqlite --port 8100
python3 -B -m press.server serve --desk A --db desk-a.sqlite --port 8101
python3 -B -m press.server serve --desk B --db desk-b.sqlite --port 8102
```

在不同终端启动三个服务。监听地址是 `127.0.0.1`。副联和原票由课堂人员交接，桌端没有馆务或另一桌的网络配置。固定件封存摘要用于检查交接中的意外改动和绑定来源。系统采用可信课堂交接，摘要不承担身份认证。

## 一天的工作

1. 教师量好框、两张纸和搭边，将实测填入校样输入。搭边身份由桌位和该桌的具名项共同确定。
2. 教师录下联合试贴的允许对并冻结。旧版本仍可按号读取，新的测量需另冻一版。
3. 教师登记场次、给两桌分工，选定一个冻结版并给每桌指定至少一个必练类别。
4. 馆务签发一组有保证的选择。两桌各保留全部必练类别，且两张副联上的任何获准项组合都相配。无解时本次无签单。回包遗失时按原号原参重领。
5. 两桌分别实收副联，断开后用同一副联查看可选项和直接提交。副联保留本桌冻结实测目录，获准项另行列明。
6. 每桌以实际选中的项完成一次正式压合，取得原票。重开后同号同参仍取回原票。
7. 带班人分次或同时交票。缺桌返回待件，两桌齐后查原试贴并签成品。
8. 带班人重开后按成品号读回原记录。重复初始化为下一堂课补建结构，旧课堂的签单、原票及成品仍可复领。

## JSON HTTP 接口

成功返回 HTTP 200 和 JSON。错误返回 `{"error":"错误码","message":"说明"}`。路径里的标识应按 URL 路径段编码。提交对象使用表内所列字段。`A` 是甲桌，`B` 是乙桌。输入标识是非空、无首尾空白的字符串，不含斜线或控制字符。标签和类别是非空文本。毫米数字必须为正整数，搭边不得超过框边或纸宽。

| 服务 | 方法与路径 | JSON 输入及结果 |
| --- | --- | --- |
| 馆务 | `POST /editions` | `sample/proof.json` 给出完整输入。返回 `edition_id`、实测和按甲乙定向的关系。每对恰含一条 A 引用和一条 B 引用，送入顺序任意。重复对按一条处理，空关系可冻版。 |
| 馆务 | `GET /editions/{edition_id}` | 返回原冻结版。 |
| 馆务 | `POST /sessions` | `session_id`、`name`。返回场次。 |
| 馆务 | `POST /sessions/{session_id}/desks` | `A` 和 `B` 各填工位标签。返回分工。 |
| 馆务 | `GET /sessions/{session_id}` | 返回场次和已登记的两桌分工。 |
| 馆务 | `POST /sessions/{session_id}/exercises` | `exercise_id`、`edition_id` 和 `requirements`。`requirements` 是 `{"A":["ordinary","reinforced"],"B":["standard"]}` 这样的逐桌类别数组。返回保存的练习卡。 |
| 馆务 | `GET /exercises/{exercise_id}` | 返回原练习卡。 |
| 馆务 | `POST /orders` | `request_id`、`exercise_id`。返回 `order_id`、`session_id`、`edition_id`、`receipt` 及 `copies`。`copies.A` 和 `copies.B` 是两份完整封存副联。 |
| 馆务 | `GET /orders/{order_id}` | 返回原正单、首执和两份副联。 |
| 桌端 | `POST /intakes` | `desk` 和 `copy`，其中 `copy` 为原封不动的本桌副联。返回 `status: received` 和实收原件。 |
| 桌端 | `GET /intakes/{order_id}` | 返回本桌已实收副联。 |
| 桌端 | `GET /options/{order_id}` | 返回 `order_id`、`desk`、`options`，以及 `placement`。尚未压合时 `placement` 为 `null`，压合后为原票正文。 |
| 桌端 | `POST /placements` | `order_id`、`option_id`、`submission_id`。返回实贴原票，正文中的 `option` 为实际所选项。 |
| 馆务 | `POST /finish` | `order_id` 和 `tickets`，其中 `tickets` 是原票数组。空数组可查该单收件状态。待件返回 `status: pending`、`received` 和 `missing`。齐件相配返回 `status: finished`、`frame_id`、`order_id`、`edition_id`、按桌索引的 `tickets` 和 `placements`。参加联签且结局未明的原单返回 202，已被联签使用的原单返回 409。 |
| 馆务 | `GET /finished/{frame_id}` | 返回冻结成品和原票。 |
| 馆务 | `POST /swaps` | 换框联签入口，仅在配置对馆后可用。交 `swap_id` 和 `members`，详见 SWAPS.md。成立返回 200 成组 `frames`，欠馆间依据返回 202 `pending`，撤办返回 `cancelled`。 |
| 馆务 | `GET /swaps/{swap_id}` | 查询联签件，不推进办理。未知号 404。 |
| 馆务 | `POST /swaps/{swap_id}/cancel` | 交空对象申请撤办；已成立的联签返回 409。 |
| 馆务 | `POST /swap-peers/prepare`、`/commit`、`/cancel` | 两馆之间的内部联调入口，由受理馆经 HTTP 调用，携带对馆号。课堂人员不直接使用。 |

`invalid_input`、`invalid_dimensions`、`invalid_trials`、`invalid_requirements`、`invalid_copy`、`invalid_ticket` 和 `wrong_desk` 为输入拒绝。未找到的冻结版、场次、练习卡、签单、实收或成品使用 404。无解使用 409 `no_safe_choices`。复用签发或压合编号换参使用 409 `request_conflict` 或 `submission_conflict`。错单原票、冲突件或第二次正式压合拒绝且保留原记录。无授权项使用 403 `choice_not_authorized`，本次不留实贴或原票。齐件后实际关系不相配使用 409 `incompatible_pair`，保存已核实来源的实收原票，无成品。

签发编号在馆务库内绑定练习卡，提交编号在对应桌库内绑定签单和实选项。签发或压合成功后的重投会返回原对象；拒发或越权未写入成功绑定。两张冲突原票一并送达时，本次收件事务撤销，先前实收保留。已经签成品后重交原票仍返回同一成品。

## 相容口径与样例

允许关系是按甲、乙具名项组成的精确集合。签发检查每个必练类别在本桌至少有一个代表，并保证两桌代表的每个跨桌组合出现于该集合。固定顺序只用来复现同一输入。没有空值默认或浮点换算。

样例中甲左属 `ordinary`，甲右属 `reinforced`，两者都可配乙右，只有甲左还能配乙左。甲要保留两类，所以两项都可选。乙虽只有一类，获准范围也只能是乙右。演示实际选择甲右，先交乙右原票时仍欠甲，补甲票后成品保留实际的甲右、乙右及各自原票。回归另核对只有交叉配对时的可签与拒签、纸边及来源拒绝、原号复领和重复初始化。
