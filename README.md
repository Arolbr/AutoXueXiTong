# AutoXueXiTong · 学习通自动化

自动完成学习通的**课程任务点（视频/文档/音频）、章节测验、作业**。
所有可变参数集中在 **`config.ini`**，改配置不用动代码。因为**`config.ini`**包含敏感信息, 所以我只上传了**`config.example.ini`** **如果遇到问题请在Github提交Issues, 提交Issues时请描述清楚问题并且附带日志以便处理** 

---

## 1. 快速开始(配置文件是config.ini, 项目拉取后请将config.example.ini修改为config.ini)

```bat
克隆仓库: git clone https://github.com/Arolbr/AutoXueXiTong.git

:: 0) 依赖（已装可跳过）
pip install -r requirements.txt

:: 1) 先跑接口探针，确认能登录、能解析课程
python -m superstar probe --dump data\dump

:: 2) 看账号下有哪些课，拿到 courseId:clazzId
python -m superstar courses

:: 3) 把 ID 填进 config.ini 的 course_ids，然后演练一遍
::    先把 [runtime] dry_run = true
python.exe -m superstar run

:: 4) 演练没问题，把 dry_run 改回 false，正式跑
python -m superstar run
```

双击 `run.bat` 等价于第 4 步；`run.bat probe` / `run.bat courses` 等同理。

---

## 2. 账号问题（重要，实测结论）

**A. 确认密码**：去 <https://v8.chaoxing.com/> 用手机号 + 密码登录一次。能登进去就把密码填回 `config.ini`，脚本用的就是网页同款 AES 加密流程（已对齐 `login.js`），密码对就能直接通。

**B. 用 cookie（推荐，绕开密码）**：

1. 浏览器登录 <https://v8.chaoxing.com/>
2. F12 → Network → 随便点一个请求 → Request Headers 里复制**整行 cookie**
3. 粘到 `config.ini`：

```ini
[account]
cookie = _uid=12345678; UID=12345678; fid=1234; _d=1750000000000; vc3=xxxx...
```

4. 验证：`R:\python\python.exe -m superstar login --cookie "复制的那串"`

cookie 一般能撑几天到两周，过期重导一次即可。填了 `cookie` 就优先用它，不再试密码。

---

## 3. config.ini 全部可调项

### [account] 账号
| 键 | 说明 |
|---|---|
| `username` / `password` | 手机号/学号 + 密码 |
| `login_mode` | `auto`（依次试两种接口）/ `phone` / `uid` |
| `school_id` | 学校 fid，不知道填 `-1` |
| `cookie` | 浏览器 cookie，填了就优先用，绕开密码登录 |
| `force_relogin` | `true` 每次强制重登 |
| `captcha_mode` | `manual` 弹图手输 / `none` 直接报错 |

### [course] 刷哪些课
| 键 | 说明 |
|---|---|
| `course_ids` | `courseId:clazzId` 列表，逗号分隔；**留空 = 全部课程** |
| `include_keywords` / `exclude_keywords` | 按课程名包含/排除关键字过滤 |
| `max_courses` | 最多刷几门，0 不限 |
| `max_chapters` | 每门课最多几章，0 不限 |
| `chapter_order` | `forward` 正序 / `backward` 倒序 |

### [task] 任务点开关
| 键 | 说明 |
|---|---|
| `do_video` / `do_document` / `do_audio` / `do_quiz` / `do_homework` | 各类任务点开关 |
| `do_exam` | 考试，默认关（有监考/时限） |
| `skip_finished` | 已完成章节跳过 |
| `speed` | 视频倍速，1.0 原速，建议 ≤2.0 |
| `doc_read_seconds` | 文档任务点停留秒数 |
| `delay_min` / `delay_max` | 任务点之间随机间隔 |
| `course_delay_min` / `course_delay_max` | 课程/章节之间随机间隔 |

### [ai] AI 模型与准确率
| 键 | 说明 |
|---|---|
| `enabled` | 是否启用 AI 答题 |
| `provider` | `deepseek` / `openai` / `moonshot` / `zhipu` / `ollama` / `custom` |
| `base_url` | OpenAI 兼容地址，如 `https://api.deepseek.com/v1` |
| `model` | 模型名，如 `deepseek-chat`、`gpt-4o-mini`、`qwen2.5:7b` |
| `api_key` | 密钥（本地 ollama 留空） |
| **`accuracy`** | **最低置信度 0~1**。AI 自评低于此值不提交该题，避免瞎填 |
| `low_confidence_action` | `skip` 留空 / `retry` 重问 / `guess` 蒙一个 |
| `retry` | 低置信度重问次数 |
| `answer_subjective` | 是否让 AI 答填空/简答 |
| `verify_rounds` | 独立复核轮数（0=关）。只对选择/判断生效，投票定案 |
| `verify_min_agreement` | 多数派占比低于此值只告警，仍按多数派提交 |
| `temperature` / `max_tokens` / `timeout` | 采样与超时 |

置信度是模型自评，不是真实正确率。经验值：

- 0.85：比较稳定，只提交有把握的题，空题多
- 0.70：平衡
- 0.50：几乎全填，正确率看模型

`[quiz] double_check = true` 会让 AI 把答案再复核一遍，慢约一倍、准确率略高。

### [quiz] 测验
`engine` 答题通道（`browser` 页面内点选 / `requests` 纯接口），`auto_submit` 自动提交、`submit_retry` 提交重试、`record_score` 记录分数。
`double_check = true` 现在等价于 `[ai] verify_rounds = 1`（独立复核一轮再提交）。

### [homework] 作业
`auto_submit`（默认 **false**）、`homework_ids` 指定作业、`skip_subjective` 跳过主观题、
`min_remaining_hours` 剩余时间下限（从列表里的「剩余 276 小时」解析）、
`min_score_ratio` 预估得分率低于此值就只存草稿不交卷。

### [network] 网络
`proxy`（如 `http://127.0.0.1:7890`）、`timeout`、`retries`、`concurrency`（建议 1~2）、`rate_limit`、`user_agent`。

### [storage] / [runtime]
`log_level`、`answer_db`（本地题库，答过的题下次直接命中）、`dry_run`（演练，不提交任何数据）、`max_minutes_per_course`、`continue_on_error`。

---

## 4. 接口校准（站点改版时）

所有 URL 集中在 `superstar/endpoints.py`，所有解析器都在 `api.py`。

```bat
:: 抓一份真实响应
python -m superstar probe --dump data\dump

:: 目录里会有
::   登录页.html  首页.html  courses.json  chapters.json  jobs.json
```

- 课程解析为空 → 看 `登录页.html`/`courses.json`，对照 `api._parse_course_html` 里的选择器；
- 章节解析为空 → 对照 `_parse_chapters`；
- 任务点为空 → 对照 `_parse_jobs` 的 `jobtype/type` 映射；
- 上报不通过 → DEBUG 日志里看 `/multimedia/log` 的返回，比对 `report_video` 参数。

`--log-level DEBUG` 打印每个请求的 URL、状态码、响应片段。

---

## 5. 常用命令

```bat
python -m superstar run --only video,quiz    :: 只刷视频和测验
python -m superstar run --course 233344      :: 只刷某门课
python -m superstar chapters --course 233:667 :: 列章节
python -m superstar quiz --course 233:667 --work-id 123456  :: 单测
python -m superstar show-config              :: 打印生效配置（已脱敏）
python tools\selftest.py                     :: 离线自测
```

运行结果写到 `data/report.json`，日志在 `data/logs/`。

---

## 6. 实现要点（实测校准后的结论）

### 6.1 登录
- 逆向 `passport2-static.chaoxing.com/js/fanya/login.js`：
  `AES-128-CBC(key=iv=u2oh6Vu^HWe4_AES, PKCS7)` → `Base64(ciphertext)`，
  `uname` 与 `password` **都要加密**后再 POST `/fanyalogin`。
- 密码错时服务端按次数返回「还能输几次，超了冻结 15 分钟」，看到计数就别再试。
- 兜底：`[account] cookie` 直接贴浏览器 cookie，优先级最高。

### 6.2 课程 / 章节
- 课程列表：`mooc2-ans/visit/courselistdata`，
  卡片结构 `div.course#c_{courseId}[info="{clazzId}_{cpi}"]`，
  标题在 `.course-name[title]`。
- 章节：`mooc2-ans/mycourse/studentcourse?courseid=&clazzid=&cpi=`，
  节点 `div.chapter_item#cur_{knowledgeId}[title]`，
  `input.knowledgeJobCount` = 该节**剩余**任务点数（刷完会减）。
- 页面里 `#enc` 是本节访问校验码，后续所有任务点请求都要带。

### 6.3 任务点为什么必须用浏览器
实测三条硬规律：

| 尝试 | 结果 |
|---|---|
| `GET /multimedia/log/a/{uid}/{dtoken}`（老路径） | 403 `【9011】code=5` |
| `GET /mooc-ans/multimedia/log/...`（正确路径）+ 全套参数 | 仍 403 |
| 在 Chrome 里播放，网页自己发同一个请求 | 200，进度正常入库 |
| `GET /mooc-ans/api/work?api=1&workId=...`（requests） | 403 |

结论：`mooc-p2-*` 节点会校验「请求是否来自真实播放/答题会话」，
纯 HTTP 复制参数过不去。所以：

- **视频**：`[video] engine = browser`，用本机 Chrome 打开 `studentstudy` 页，
  递归进 iframe 找到 `<video>`，设倍速播放，网页自己上报；
- **文档**：同一页面里切到 PDF 卡片，周期滚动/翻页，网页自己记阅读时长；
- **测验/作业**：浏览器里提取 `.TiMu` 题目节点 → AI 作答 → 存
  `data/quiz_drafts/{workId}.json`（题干有 `font-cxsecret` 字体混淆，答案只作参考）。

视频任务点上报的真实参数（CDP 抓包还原，留档在 `endpoints.py`）：

```
GET /mooc-ans/multimedia/log/a/{uid}/{dtoken}
    ?clazzId= &playingTime= &duration= &clipTime=0_{dur}
    &objectId= &otherInfo=nodeId_{kid}-cpi_{cpi}-rt_d-ds_d-ff_d-be_0_0-vt_1-v_6-enc_{enc}
    &courseId= &jobid= &userid= &isdrag=0 &view=pc &enc=
    &rt=0.9 &videoFaceCaptureEnc= &dtype=Video &_t= &attDuration= &attDurationEnc=
```

### 6.4 素材信息
`ananas/status/{objectId}?k={学校fid}&flag=normal&ro=0&_dc=` 返回
`dtoken / duration / filename`。`k` 用错（比如传 1）就拿不到正确 token，
学校 fid 从 cookie `fid` 或页面 `#courseBelongSchoolId` 取。

### 6.5 AI 答题
- 强制 JSON 输出 `{"answer","confidence","reason"}`；
- `confidence < accuracy` 不提交（`skip` / `retry` / `guess`）；
- 命中 `data/answers.sqlite3` 直接复用，不花 token。

### 6.6 风控友好
全局限速 `rate_limit`、任务点随机间隔、单课时间上限、失败可续跑；
视频 1.5 倍速、文档真实停留，避免"瞬间完成"这种明显特征。

---

## 7. 本机实测状态

账号 `15187744194`（李鑫 / uid 404709561），课程《遗传学》第 1.1 节实测：

| 功能 | 状态 | 实测证据 |
|---|---|---|
| AES 加密登录 | ✅ | `/fanyalogin` 通过，拿到 `_uid` 与全部 cookie |
| 课程列表 | ✅ | 44 门课，标题 + `courseId:clazzId` 全对 |
| 章节解析 | ✅ | 50 章，含每节剩余任务点数 |
| 任务点分类 | ✅ | video / document / quiz 正确拆分 |
| 视频 | ✅ | 671s 视频播到 669s，学习通入库 |
| 文档 | ✅ | 浏览器停留 + 滚动，学习通入库 |
| 章节进度 | ✅ | 第 1.1 节的剩余任务点 **3 → 1** |
| 测验 | ⚠️ | 解析层已修（题干/选项/判断题填充），等实测数据；题库脏记录已清 |
| 作业 | ⚠️ | 同上；另修了「统计显示 0」「结论文案被覆盖」「不点开作答框就写填空」 |

跑通后的章节日志：

```
浏览器播放: 1.1 什么是遗传学？+赵凤娟0930-2OK.mp4 (时长 671s, 1.5x)
播放完成 669/671s
浏览器阅读: 1.1 什么是遗传学-赵凤娟-美化后OK.pdf (停留 60s)
文档结束: 网页已自行上报阅读进度
章节完成: 2/3 任务点
```

### 已知限制
1. **测验/作业题干字体混淆**：`font-cxsecret` 把部分汉字替换成生僻字，页面用自定义字体显示成正确字形，纯文本提取到的是乱码。AI 只能按上下文猜，彻底解决要下载 woff 解析 glyph 字形比对，属独立模块。
2. **视频必须真播**：`mooc-p2` 节点校验播放会话，纯 HTTP 上报过不去，所以 1.5 倍速就是体感上限；40 分钟的视频大约跑 27 分钟。
3. **浏览器占用**：`[video] headless = true` 不弹窗；改 `false` 可以盯着它跑。

### 想让测验也能全自动
1. 在 `config.ini` 的 `[ai] api_key` 填一个 key（deepseek / openai 都行），AI 才有能力读题；
2. 字体混淆这一层，可以先用 AI 做「乱码 → 通顺句」的语义还原，准确率打折但能答；
3. 要 100% 准确就得做字形比对模块（woff 解析 + 字库特征匹配）。

`data/quiz_drafts/{workId}.json` 里已经存好每道题的题干、选项和 AI 给的答案 + 置信度，
可以直接对照着填。

---

## 8. 篡改请求 / 倍速 / 作业板块 实验记录

### 8.1 能不能篡改进度请求？—— 不行

用 CDP 的 `Fetch.requestPaused` 拦截播放器自己发出的上报，四种策略：

| 策略 | 结果 |
|---|---|
| 截获后原样放行（对照组） | **200**（证明拦截本身不破坏请求） |
| `playingTime` +60，urlencode 重编码 | 403 |
| `playingTime` +60，只换数字、其余字节不动 | 403 |
| `playingTime` 直接改成 `duration-1`（一次到顶） | 403 |
| 纯 requests 直连 `/mooc-ans/multimedia/log`（参数全对） | 403 `code=5` |

结论：`mooc-p2` 节点校验「上报的 playingTime 与真实播放时间是否吻合」，
改任何超前值都会被判非法。**不存在"改请求秒过"的路子，必须真播。**

### 8.2 倍速上限：服务端不设限，播放器设了 2x，可伪装绕过

| 设置倍速 | 播放器行为 | 实测速度 | 服务端 | 任务点 |
|---|---|---|---|---|
| 1.0 | 正常 | x0.99 | 200 | 大量测试, 全部完成 |
| 2.0 | 正常 | x1.98 | 200 | 大量测试中, 极大部分完成 |
| 2.5 | **限流**（进度几乎不动） | x0.00 | — | — |
| 4.0 直接设 | 限流 | x0.00 | — | — |
| 4.0 **伪装** | 正常 | x3.96 | 200 | 大量测试中, 多数部分完成 |
| 8.0 伪装 | 正常 | 8x | 200 | 大量测试中, 少数完成 |
| 16.0 伪装 | 正常 | 16x | 200 | 大量测试中, 极少数完成 |
| 32.0 伪装 | 缓冲跟不上 | 卡顿 | 上报 200 但没播完 | 未完成 |

伪装方法：`Object.defineProperty(video,'playbackRate',{get:()=>1, set:x=>真值})`，
播放器读到 1 就放行，底层按真倍速解码。代码在 `browser.py` 的 `JS_WALK`。

`config.ini` 默认 `playback_rate = 2`

### 8.3 独立作业板块

作业区和章节测验不是一回事，是课程主页的「作业」tab，内容是跨域 iframe：

| 尝试 | 结果 |
|---|---|
| `mooc2/work/list?courseId&classId&cpi&enc`（课程 enc） | 「无权限的操作！」 |
| 同上 + `ut=s` / `mooc2=1` / `mooc-ans/work/getAllWork` | 全部无权限 |
| 浏览器直接打开该 URL | 「无权限的操作！」 |
| 浏览器里从课程页点「作业」→ 读 iframe | ✅ 可读，URL 里参数是 **`stuenc`** 不是 `enc` |
| requests 复刻 stuenc 流程 | stu 页只回 781 字节「无效的参数」 |

结论：作业列表必须走浏览器 frame 树（`Page.getFrameTree` +
`Page.createIsolatedWorld`），代码在 `browser.py` 的 `list_homeworks()`。

实测该账号前 6 门课（食用菌、遗传学、气排球、大学外语、马原、生物化学）的作业区
都显示「0/0 暂无作业」，所以自动提交作业暂时没有实物可验；
有作业的课会自动提取到 `data/homework_drafts/{workId}.json`。

### 8.4 实测刷课进度（遗传学）

| 章节 | 剩余任务点 | 状态 |
|---|---|---|
| 1.1 什么是遗传学？ | 3 → **1** | 视频 ✅ 文档 ✅ 测验待答 |
| 1.2 遗传学的发展简史 | 3 → **2** | 视频 ✅ 文档 ✅ |
| 2.1 染色体的形态结构及分类 | 3 → **2** | 视频 ✅ |
| 2.2 染色体的四级螺旋结构 | 2 → **1** | 视频 ✅ |
| 2.3 有丝分裂与减数分裂 | 2 → **1** | 视频 ✅ |
| 2.4 生物的生殖方式 | 2 → **1** | 视频 ✅ |

剩下的"1"基本都是测验，需要 AI key 才能作答。

---

### 8.5 倍速不是都能被服务端承认（重要）

**播放器能跑到 16x，不代表服务端认这个进度。** 服务端有一个「有效观看时长」下限——视频真实播放时间不够，`isPassed` 就一直不置 true。

实测案例（同一门课）：

| 章节 | 时长 | 倍速 | 结果 |
|---|---|---|---|
| 1.3 | 630s | 16x 播完 | isPassed = **true** |
| 1.4 | 595s | 16x 第一次 | false |
| 1.4（重播） | 595s | 16x | **true** |
| 1.7 | 497s | 16x 播完 | false |
| 1.7（4x 重播） | 497s | 4x | **true** |
| 3.1 | 580s | 16x、8x 都不认 | **4x 才 true** |

规律：16x 真实播放只有 30~40 秒，凑不够有效时长；4x（真实 145 秒）就认。

### 8.6 策略：服务端确认 + 逐级降速

```
用配置倍速播放（默认 8x）
  → 查 mArg 里的 isPassed
  → true：完成
  → false：8 → 4 → 2 → 1 依次重播，直到 isPassed
  → 全都不认：标记失败写进报告
```

完成**只看服务端 `isPassed`**，不看本地 `currentTime`——本地播完但服务端不认很常见。

代价：不认的视频要重播 2~3 遍，所以**盲目上 16x 反而更慢**（16 失败 + 8 失败 + 4 成功 = 3 遍）。8x 是最优起点。

### 8.7 为什么别人的脚本能 4 路并发

那个项目（lispringing/SuperStar）是**云端部署**，服务器上行带宽大。家宽 4 路会互抢带宽，实测 268s vs 单路 146s，更慢。

它内部有 `_recover_after_forbidden`——遇到 403 刷新 token 重试，说明它也会被拒，只是重试扛住了。

### 8.8 纯接口上报：能发，但过不了

enc 算法完整挖出并验证通过：

```python
md5(f"[{clazzId}][{uid}][{jobid}][{objectId}][{playingTime*1000}][d_yHJ!$pdA~5][{duration*1000}][0_{duration}]")
# 关键：URL 路径里是 cpi，不是 _uid
/mooc-ans/multimedia/log/a/{cpi}/{dtoken}
```

requests 直连返回 **HTTP 200**，但连续上报 37 次（12 秒推完 595 秒）`isPassed` 始终 false。
**服务端校验真实播放时长，纯接口过不了。**

---

## 9. 风险与安全使用建议

### 9.1 学习通能看到什么

| 维度 | 我们的行为 | 风险 |
|---|---|---|
| 播放会话 | 浏览器真播，网页自己上报 | 低 |
| 上报频率 | 约每 40 秒一次（播放器决定） | 低 |
| 进度增速 | 16x 时约 16 倍于正常 | **中** |
| 登录设备/IP | 单 IP 单设备 | 低 |
| 并发 | 默认 1 | 低 |
| 答题正确率 | AI 未配置时全部跳过 | 低 |

### 这里是我目前测试得到比较稳定的配置

```ini
[video]
playback_rate = 2          ; 16 → 2，增速降到正常的 2 倍，最像真人

[task]
delay_min = 3              ; 任务点间隔拉长
delay_max = 8
doc_read_seconds = 120     ; 文档停留 2 分钟
course_delay_min = 20      ; 课程之间多歇一会
course_delay_max = 60

[course]
max_chapters = 5           ; 每次只刷 5 章，分几天跑完
```

####　常见问题:

- 进度被清零：把倍速降到 2 或 1，只刷被清的章节；
- 上报开始 403：cookie 过期，`python -m superstar login` 重新登录；
- 任务点数字不动：看 `data/logs/` 当天日志里 `[上报]` 的状态码。

---

## 10. 题目里有图片怎么办

### 10.1 现状：默认跳过，不会瞎填

`quiz.py` / `homework.py` 解析题目时会记下每道题里的 `<img>`（数量、尺寸、src）
和这道题在页面上的位置（rect）。**题目带图且没配视觉模型时，这道题会被直接跳过**，

### 10.2 DeepSeek 读不了图

```
[deepseek-flash]  200  → 模型能看到"有图"，但回答为空（60 token 全被 reasoning 吃掉）
[deepseek-v4-pro] 200  → 明确回复："图片不支持，显示[Unsupported Image]，我们看不到"
```

所以要处理图片题，必须另配一个**视觉模型**。

### 10.3 本地 OCR(默认开启)

但是本地OCR只能用来识别图片中的文字, 如果遇到需要看图片猜东西这一类的题这个也不好使, 一般建议单独使用一个可以独立识别图片的模型

```ini
[ai]
ocr_enabled = true
```

依赖 `rapidocr_onnxruntime`（约 50MB，纯 CPU，不用显卡）：

```bat
python -m pip install rapidocr_onnxruntime -i https://pypi.tuna.tsinghua.edu.cn/simple
```

流程：精确裁剪该题的 DOM 区域 → 截图 → OCR → 用干净文本替换被混淆的题干 → 交给 DeepSeek 作答。

**实测效果（《遗传学》2.1 节，6 道题）**：

| 题目 | DOM 文本（乱码） | OCR 后 | 置信度 |
|---|---|---|---|
| 1 填空 | 跳过 | `46\|\|\|23\|\|\|23\|\|\|46\|\|\|23` | 0.95 |
| 2 填空 | 跳过 | `50\|\|\|200` | 0.90 |
| 3 单选 | A（0.55，不达标） | `B` | 0.95 |
| 4 单选 | A（0.55，不达标） | `C` | 0.98 |
| 5 判断 | 正确（0.50，不达标） | `错误` | 0.95 |
| 6 判断 | 正确（0.50，不达标） | `正确` | 0.90 |

### 10.4 图片识别接口（独立配置）

和文本 AI **完全分开**，单独一个 `[vision]` 段：

```ini
[vision]
base_url = https://dashscope.aliyuncs.com/compatible-mode/v1
model = qwen-vl-max
api_key = sk-你的key
```

**`base_url` / `model` / `api_key` 三个缺任何一个，`usable` 就是 `false`，
所有带图的题目一律跳过**（不提交、不瞎填）。现在默认三个都空，所以图题全部跳过。

支持的识别能力（prompt 里写死了）：

1. **识别图片里的文字**——题干、选项、图注、坐标轴、公式，截图是渲染后的真实字形；
2. **识别图片的内容**——植物、动物、细胞、化学结构式、遗传系谱图、电路图、表格曲线；
3. 输出里会带一个 `seen` 字段，说明它在图里看到了什么，方便你核对。

常见组合（任选其一）：

| 服务商 | base_url | model |
|---|---|---|
| 通义千问 | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `qwen-vl-max` |
| OpenAI | `https://api.openai.com/v1` | `gpt-4o` |
| 智谱 | `https://open.bigmodel.cn/api/paas/v4` | `glm-4v-plus` |
| 月之暗面 | `https://api.moonshot.cn/v1` | `moonshot-v1-vision` |
| 本地 ollama | `http://127.0.0.1:11434/v1` | `qwen2.5vl:7b` |

分流规则（实测验证过）：

| 题目类型 | 走哪个 |
|---|---|
| 纯文字题 | 本地 OCR 清乱码 → 文本 AI（`[ai]`） |
| 带图片的题 | 截图 → 图片识别接口（`[vision]`） |
| 带图但没配 `[vision]` | **跳过，不提交** |
| 没配 `[ai]` 的 key | 只做 OCR + 规则兜底，主观题跳过 |

检查当前状态：

```bat
python -m superstar show-config
```

会看到 `"vision": {"base_url": "", "model": "", "api_key": ""}` —— 三个空就是"图题全跳过"。

### 10.5 关于本地 Qwen2.5-VL 的实测判断

| 模型 | OCRBench（读字） | MMMU（看图理解） | VQA v2 |
|---|---|---|---|
| Qwen2.5-VL-**7B** | 86.4 | **68.2** | **64.2** |
| Qwen2.5-VL-72B | 87.3 | 约 78 | — |

来源：[Qwen2.5-VL 技术报告](https://arxiv.org/html/2502.13923#4)

OCRBench 86 分测的是识别图片里面的文字，不是识别图片的具体内容
"这是什么植物"属于 MMMU/VQA 那一类，7B 只有 64~68，加 4bit 量化还要再降
对常见园林植物实测约 60~75%，野生草本 40~55%——**达不到 85%**

### 10.６ 验证截图是否正常

```bat
python tools\probe\test_img_chain.py
```

会在 `data/dump/` 生成 `q1.png`、`q2.png`，直接打开看截得对不对

---

## 11. 2026-12-2 更新

按「缺陷 → 原因 → 现在怎么做」列，改动时进行离线测试(因为作者没人脉, 借不到账号测试)

| # | 缺陷 | 原因 | 修复 |
|---|---|---|---|
| A | 选项被污染：`("A","对") ("B","A") ("B","错") ("D","B")` | `JS_WORK_PICK` 用 `.answerBg,[class*=option],...` 的**并集**取选项，容器和里面的字母 span 各命中一次 | 只认容器选择器，字母从 `span[data]` 取、文本剥掉字母前缀，同字母只留第一条（`JS_UTIL.optPairs`） |
| B | 第 1 题题干抓成卷头「题量/满分/作答时间」 | 整张卷子的文本被塞进第一个题目容器 | `cleanStem` 从「数字.(题型)」锚点处切、再截到下一题/下一大题；`stemOf` 依次试候选节点，卷头一律判为 junk 并丢弃（日志会报 `dropped` 条数） |
| C | 判断题填不进去 | 页面选项是「对/错」，代码拿「正确」去 `includes` 比对，永远 false | `judgeValue` 把 `对/√/T/TRUE…` 归一成「正确」、`错/×/F…` 归一成「错误」；判断/文本型只校验「点中了某个选项」，不再拿 input 里的字母去比 |
| D | 报告里测验提交、作业提交恒为 0 | 统计靠 `note` 里有没有「提交成功」四个字；作业那行是 `+= 0` 占位 | `TaskStat` / `QuizResult` 增加 `submitted / saved / blocked / score` 结构化字段，报告按字段统计；作业列显示 `已交/总数` + 草稿数 |
| E | 作业的「提交=True / 已阻止提交 / 已存草稿」被最后一行覆盖 | 函数结尾重新赋值 `res.message` | 改成 head + tail 分段拼装，一次输出全部结论 |
| F | 死代码 | `chapter_quiz_url()` 里 `return` 之后还有 40 行；`tasks.py` 重复 import 和重复 `except` | 全部删除 |
| G | 5 个配置项写了没反应 | `double_check / record_score / do_exam / min_remaining_hours / idle_timeout` 只读不用 | 逐个接上：`double_check`→`verify_rounds=1`；`record_score` 控制分数记录；`do_exam` 拦截标题含「考试/期末/期中/补考…」的任务点；`min_remaining_hours` 按列表剩余时间过滤；`idle_timeout` 变成「连续无进度多久放弃」 |
| H | 答题通道被视频引擎绑架 | `tasks` 里用 `cfg.video.engine` 决定测验走不走浏览器 | 新增 `[quiz] engine`，与 `[video] engine` 解耦 |
| I | 风控页被误报成「没找到 video」 | 没有区分「真没视频」和「被拦到验证页」 | `page_blocked()` 识别验证页；播放前后各加一次「过验证码再重播」；video 元素消失的重试次数 14→20 |
| J | 登录态、人脸照、作业草稿都在公开仓库里 | 没有 .gitignore 规则 | 补齐 `.gitignore`，并把 `cookies.json / face.jpg / answers.sqlite3 / report.json / captcha*.png / dump / *_drafts` 用 `git rm --cached` 移出索引（本地文件保留） |

配套工具：

```bat
python tools\selftest.py        :: 离线自测：解析 / 加密 / 选项归一 / 剩余时间 / 配置开关
python tools\selftest_js.py     :: 前端 JS 单测（需要 node）：题干清洗、判断题归一、选项抽取
python tools\clean_answer_db.py :: 查题库里的脏记录（--apply 才删，删前自动备份）
python tools\check_config.py    :: 核对 config.ini 每个键是否真的被代码读取
```

> 题库里被旧逻辑写坏的 50 条已经清掉（备份 `data/answers.sqlite3.bak-*`）。
> 这些坏 key 的题干是卷头、选项是字母垃圾，留着只会在下次答题时命中错误答案

---

## 12. 12-02 拿真实账号跑出来的问题（已修）

登录、课程、章节、作业、测验都在账号 `18387786575`（高玉福）上实测过。这一轮又抓到 4 个只有真页面才会暴露的坑：

| # | 现象 | 真实原因 | 现在 |
|---|---|---|---|
| K | 判断题一条都点不中（`clicked=0`） | 判断题的 `<span class="num_option" data="true">A</span>` 里 **data 是布尔值**，字母在 span 文本里；旧代码把 `true` 当字母 `T`，`_textOf` 就剥不掉前缀，`judgeValue("A 对")` 解析失败 | `_letterOf` 优先取 `span.num_option` 的文本，data 只作兜底；实测 60 题判断题 **60/60 命中**（`value=true/false` 与「正确/错误」对得上） |
| L | 已交过的测验被当新题重做，白填一遍还算失败 | 学习通打开已交测验是「答案回顾页」，没有可点选项框 | 新增 `review_state()`：**有「我的答案/正确答案」标记 + 0 个可点选项框** → 判为已交，直接跳过（PHP《搭建WAMP环境》实测生效） |
| M | 被拦在人脸采集页却报「没找到题目/视频」 | 有的课强制手机 APP 人脸核验，网页端只有一个二维码 | 新增 `page_face_required()`，视频/测验都会明确报「本课需要先在手机 APP 完成人脸采集」；另外 `open_work_card()` 会主动点测验卡片，解决「章节页不自动加载测验」 |
| N | 题库里又冒出「卷头题干」 | 第 1 题截图把卷头一起截进去了，OCR 文本反过来覆盖掉本来干净的 DOM 题干 | `_clean_ocr` 现在从「题号.(题型)」处切卷头，切不到就整段作废、保留原题干 |

实测记录（节选）：

```
登录        fanyalogin 通过（AES-128-CBC，fid=-1）→ 高玉福 uid=468965726
课程列表    10 门，courseId:clazzId 全部正确
作业抽取    思想道德 60 题 / 形势与政策 80 题 / 计算机网络 100 题，题干与选项全干净（dropped=0）
选项污染    旧实现 [('A','数量性'),('B','A'),('B','总体性'),('D','B')] → 现在 A-D 4 项，无字母垃圾
填充        选择题+判断题 100/100、60/60 全部 OK；多选勾选后回读 input 与目标一致
作业结论    80 题：AI 作答 79（达标 78）→「已存草稿=True（auto_submit=false，未正式提交）」完整保留
已交识别    已批阅作业详情页 / 已交测验回顾页 均正确跳过
人脸页      大学英语 → 明确报「需先在手机 APP 完成人脸采集」
```

> 说明：测验的「真填 + 真提交」在这台账号上没有可用的未交测验（大学英语被人脸拦住、
> PHP 那节已交、其它课没有 quiz 任务点），所以只验证到「找到 frame → 抽题 → 判已交」这一段；
> 填充代码与作业共用同一份 `fill_answers`，作业侧已 100/100 实测通过。

---

## 13. 视频「播完了却不通过」的真实原因（12-02 实测）

### 13.1 先说结论

| 现象 | 真实原因 | 证据 |
|---|---|---|
| 视频播到 749/751s，日志说「播放完成」，服务端 `isPassed` 一直是 false | 到点后程序**立刻 pause**，把播放器最后那条 `playingTime=duration` 的收尾上报掐掉了，服务端只停在 720s 那个 40 秒节点 | 抓包：上报 200，响应 `{"isPassed":false,"videoTimeLimit":false,"hasJobLimit":false}`；mArg 里 `playTime=720000`（720s）而时长 751 |
| 降级重播「1.0x」只用 32 秒就报完成 | 播放器会用服务端记住的进度**续播**（从 749s 起），根本没重播 | 日志 13:09:09→13:09:41 只有 32s；`playTime` 从 720 直接变 751 |
| 反复重播十几分钟也没用，还容易触发风控 | 服务端已经记满 100% 时，问题不在「没播完」，重播是白烧时间 | `playTime=751000 == 751s` 但 `isPassed=false` |

### 13.2 改了什么

1. **播完不要马上 pause**：等 8 秒，让播放器把收尾上报发出去（`browser.play`）。
2. **重播必须真播**：`start_over=True` 时把 `currentTime` 拉回 0；并且只在「拉回后又被恢复」时重拉，看到 0~5s 就收手，避免正常播放被反复拉回开头。
3. **认账口径改成看 playTime**：`api.video_state()` 返回 `(isPassed, playTime)`。
   - `playTime >= 时长 - 2s` 却仍不通过 → 直接停手，报告「疑似人脸核验/异常标记」；
   - 播一遍 `playTime` 一点没涨 → 会话被判无效，也停手。
   这样不会再出现「为一条视频空转 30 分钟 + 触发风控」。
4. **页面验证码弹窗**：章节页会弹 `.zc_table`（请输入验证码），不点掉卡片 iframe 不加载 → 视频找不到、文档读了不计数。现在 `inline_captcha()` 截图 → 本地 OCR → 填写 → 确定，并复查弹窗是否消失。
5. **挡路弹窗**：「继续学习 / 去学习 / 我知道了」这类按钮会挡住播放器和课件，`dismiss_overlays()` 会先点掉。
6. **按卡片名点开课件**：`open_card()` 支持按文件名/objectId 精确点开课件卡片（图片课件在章节里是多张，滚的永远是当前那张）。

### 13.3 实测（账号 18760978412 / 谭建宇，课程《军事理论》）

| 视频 | 情况 | 处理 | 结果 |
|---|---|---|---|
| 1.8.mp4 751s | 播完两次仍不通过，`playTime=720000` | 从 0 真播 1x（770s）+ 8s 收尾等待 | **isPassed=true**（playTime 751000） |
| 1.10.mp4 442s | 未播完（`playTime=207000`） | 2x 续播到结尾 | **isPassed=true** |
| 中国驻南斯拉夫大使馆被炸 203s | 未播完 | 2x 播放 | **isPassed=true** |
| 1.9.mp4 722s | 未播完（`playTime=162000`） | 2x 续播 | **isPassed=true** |

> 由此确定：**2x 续播到结尾是有效的**；只有在「服务端已记满进度却仍不认」时才需要真 1x 重播，而这种情况新代码会先报原因，不再盲目重播。

### 13.4 还没解决的那个任务点

第 8 章两条视频都已 `isPassed=true`，服务端仍显示还剩 1 个任务点。它不是视频：mArg 里剩下的是 3 个 `insertimage` 图片课件，而页面的卡片 tab 只有图标没有文字（`open_card` 按名字命中 0 次），且页面会间歇弹出 `请输入验证码`。
下一步需要确认这个「1」在 App/网页上具体显示成什么（名字或截图），才能精确点它。

---

## 14. 章节测验（第二页卡片）怎么自动化（12-02 实测）

### 14.1 为什么以前完全做不到

一个知识点（比如「1.8 国防的联盟类型【上】」）的任务点**分页**摆放：

- 第 1 页（`.c1`）：视频、再往下还有一个视频；
- 第 2 页（`.c2`）：章节测验。

`knowledge/cards` 的 `mArg` **只返回当前页的附件**，所以：
- `get_jobs()` 永远看不到那个 quiz → 从来不会去做；
- 章节剩余任务点一直卡在 1，`finished` 一直是 false。

### 14.2 现在怎么找、怎么做

1. `browser.find_quiz_url()`：打开章节页 → 依次点 `.c1`/`.c2`/… → 每点一次扫一遍 frame 树，
   找到 `doHomeWorkNew?...workId=` 就返回完整地址。
2. `quiz.run_quiz_browser(quiz_url=...)`：**直接打开这个测验页**（题目在主文档里，不用再找 iframe）。
3. 只在「本章确实还剩任务点」时才翻页（否则 146 章每章白等 30 秒）。

### 14.3 测验页的 DOM 和作业不一样

| 位置 | 结构 |
|---|---|
| 选项（单选/多选） | `ul.Zy_ulTop > li`，字母在 `<input value="A">`，正文在 `<a class="fl after">` |
| 判断题 | `ul.Zy_ulBottom > li`，正文是 `对/错`，`input value` 是 `true/false` |
| 答案存放 | **没有** `input#answer{qid}`，答案在 radio 上 → 校验以「点中了」为准 |

### 14.4 字体混淆：DOM 是乱码，屏幕是正常字

实测这一题：

```
DOM 文本：  1999年5月7日午嶦,以美国为首的()悍然嶪嶨嶥5枚制导炸弹… A.嶭约 B.嶮约 C.嶮嶲嶱嶰组嶯
1x 截图 OCR：1999年5月7日午嶦…（仍读错）
2x 截图 OCR：1999年5月7日午夜,以美国为首的()悍然使用了5枚制导炸弹… A 华约 B 北约 C 北美联合组织 D 欧洲共同体
```

所以：`screenshot_question` 改成 **2 倍分辨率**，`ocr_questions` 用 OCR 文本**同时覆盖题干和选项**
（`_split_ocr`）。不这么做，AI 只能从乱码里猜——第一次实测就把「北约」答成了 A（华约）。

### 14.5 实测结果（军事理论 1.8）

| 步骤 | 结果 |
|---|---|
| 翻页找测验 | 第 2 页命中 `workId=56721844` |
| 提取 | 2 题（1 单选 + 1 判断），题干/选项均为 OCR 干净文本 |
| 作答 | 单选 **B（北约）** 0.99、判断 **正确** 0.85，独立复查一致率 100% |
| 填答 | 2/2 |
| 交卷 | 提交成功，**本次成绩 100** |
| 章节 | 剩余任务点 **1 → 0**，`finished = true` |

顺带修掉两个小问题：

- `_clean_ocr` 里删除单字「国」的规则会把「美国/共和国」吃掉（→「美/共和」），已去掉；
- `_extract_score` 之前会把「共1题,50.0分」当成总分，现在优先取「本次成绩：X」。

---

## 15. 验证码手动输入这一段的坑（12-02 修）

用户反馈「手动输入验证码好像有问题」，逐行看下来确实有三处会让人白白输错：

| # | 坑 | 后果 | 现在 |
|---|---|---|---|
| 1 | 手动验证码图片**永远写到同一个 `data/captcha_manual.png`** | Windows 照片/画图对同一路径不刷新，用户看到的是上一张图，照着输必然被拒 | 每次用带毫秒的唯一文件名 `manual-YYYYMMDD-HHMMSS-mmm.png`，每次都是新图 |
| 2 | `_submit` 只看 HTTP 状态码 | 服务端「验证码错误」也是 200，日志却打「验证码通过」，紧接着接口又被拦，看着像"输入了没用" | 读响应体里的失败字样（验证码错误/已失效/`"status":false` 等）才判失败，并把服务端原话打出来 |
| 3 | 抓不到新图就回退 `_last_img` | 服务端已经换图，用户照着旧图输入 → 必错 | 只重试抓图（3 次），不再用旧图凑数 |
| 4 | 手动输入硬性要求 4 位 | 多打一个空格/标点就判"不是 4 位"，白白消耗两次机会 | 先清洗（去空格标点），接受 3~6 位 |
| 5 | 非交互终端里 `input()` 直接 EOF | 只打一行「未输入验证码」，用户不知道发生了什么 | 先判断 `stdin.isatty()`，明确提示「请在命令行窗口运行 run.bat」 |

登录验证码（`/num/code`）同样改了：文件名带毫秒 + 非交互环境明确报错。

提示语也改了，现在会写清楚「每次都会刷新成新图，看不清直接回车换一张」。

### 15.1 实机日志里的 404：不是输错，是「验证码过期」

用户日志（12-02）：

```
13:49:23 播放页被风控拦截 -> 进入手动验证码提示
16:46:43 验证码 tEFX 提交 -> 404        ← 距离提示已经过去 2 小时 57 分
16:47:14 验证码 IEFX 提交 -> 404
16:47:15 人工输入也未通过，放弃
```

自动阶段同一天 13:47:48 提交是 **302（通过）**，手动阶段却是 **404** ——
说明不是码认错了，而是**这张图/这个会话已经失效**。手动提示用的是普通 `input()`，
程序会一直挂着，用户离开多久它就等多久，回来输入的必然是过期验证码。

修法：

| 改动 | 效果 |
|---|---|
| 手动输入改为**带 180 秒超时**（Windows 用 `msvcrt` 轮询，其它平台 `select`） | 不再无限挂起 |
| 超时后**自动换一张新图** | 拿到的永远是新鲜验证码 |
| **连续两次超时直接停**（并提示「人在电脑前时重跑」） | 人不在时不会在后台空转十几分钟 |
| `_post_code` 区分 `ok / rejected / expired / error` | 404/410 判为「过期」，**不计入输错次数**，直接换图重来 |
| 只有 `rejected`（200/302 带「验证码错误」）才算输错 | 两次机会留给真的输错 |

实测控制流（单元测试 + 桩）：

```
404 循环 5 次 -> 停止（错误次数 0）         ✅
「验证码错误」-> 2 次后停止                 ✅
两次超时 -> 1.4s 内停止                     ✅
302 -> ok / 404 -> expired / 500 -> error   ✅
```

### 13.5 「1.0x 重播」只有 57 秒就报完成是怎么回事

实机日志（12-02 17:52）：

```
17:51:38 播放完成 615/617s @2.0x      -> 服务端没认
17:52:12 浏览器播放: 格式工厂1.13改3.mp4 (616s, 1.0x)
17:53:09 播放完成 615/617s @1.0x      -> 只花了 57 秒！
```

616 秒的视频在 1.0x 下不可能 57 秒播完。原因是**播放器把进度恢复到了 615s**：
页面加载时播放器读取服务端 `playTime` 直接 seek 到结尾，我们只"看"了最后 1 秒。

而上一版 seek 逻辑有个时序漏洞：

```js
if(loaded && v.currentTime <= 5) { v.__fromZero = true; }   // 加载瞬间 t=0
```

加载那一瞬间 `currentTime` 本来就是 0，于是被误判成"已经在开头"，**永久关闭了拉回 0 的动作**，
随后播放器再恢复进度也没人管 —— 于是几秒"播完"，服务端什么新进度都没收到。

现在改成两条更硬的判据：

1. 必须等 `duration > 0 && readyState >= 1` 才判断，加载瞬间不算；
2. 完成时校验**推进模式**：真播是一路小步推进（`steps` 多、`jumps` 为 0），
   恢复进度是一次大跳变。`jumps > 0` 或 `steps < 5` 时判定「重播没有真正从 0 播放」，
   `ok=False` 并停止继续降速重播，不再假报"播放完成"。

修后实测这条视频：`playTime` 从 616000 重新从 0 增长，服务端在 **563/616s（91%）** 就把
`isPassed` 置为 true —— 说明这个视频的通过线不在 100%，而是在中途某次上报。
（中途撞到风控页，是这次连续测试太密导致的。）

---

## 16. 验证码是否还会「只试一次」（12-02 复查）

用户提到旧版「自动识别只试一次就弹人工」。逐条核对现在的代码：

| 位置 | 现状 | 结论 |
|---|---|---|
| `captcha.solve()`（9010 风控码） | 循环 `max_auto=8`，每轮抓**新图** → OCR → 提交 | ✅ 实测桩：OCR 有结果时**提交 8 次**，不是 1 次 |
| `captcha.recognize()` | 同一张图试 2 次（ddddocr 确定性，实际只算 1 次有效） | 已确认：真正决定重试次数的是外层 8 轮 |
| `browser.inline_captcha()`（章节页 `.zc_table` 弹窗） | **原来是只 OCR 一次、失败就放弃、没有人工兜底** | ❌ 真·只试一次 → 已重写 |
| `login._solve_captcha()`（登录验证码） | **原来完全没有自动识别，直接弹人工，且失败会无限递归** | ❌ 已重写 |

### 16.1 页面内验证码（`.zc_table`）

一个章节页弹这个框时，卡片 iframe 根本不加载，表现成「视频没找到 / 文档读了不计数」。
以前只截一次图 OCR，识别失败就默默返回 False。现在：

1. 截图（2 倍分辨率）→ OCR → 填 → 点确定 → 复查弹窗是否消失；
2. 失败就点「看不清」**换一张图**再试，最多 3 次；
3. 3 次都不行才转人工：保存图片 + 带 **120 秒超时**的输入 → 填入 → 确定。

### 16.2 登录验证码（`/num/code`）

以前是「直接让你输，输错就失败」，而且 `_fanyalogin` 在「验证码错误」时会递归调用自己，
没有轮次上限——理论上可以无限递归下去。现在：

1. 先本地 ddddocr 自动识别，识别出来直接用（实测 `AB12` → 0.0s 返回，不打扰你）；
2. 识别失败 → 换图 → 人工输入（120 秒超时）；
3. 最多 2 轮（`_captcha_rounds` 保护），第 2 轮直接走人工，不会再递归爆炸。

### 16.3 一个设计取舍

OCR **完全读不出**时，程序不会把乱码提交上去（那样只会白白消耗服务端重试次数），
而是直接换图；8 轮都读不出才转人工。日志里会看到连续的「验证码识别失败（第 n/8 次）」，
这不是"只试一次"，是每轮都没读出字。

---

## 17. 风控升级时「越撞越狠」的问题（12-02 20:30 实机）

### 17.1 现象

连续刷了十几个小时后，每个视频都在 50 秒左右被弹回验证页：

```
20:31:06 页面被风控拦到验证页（需要先过验证码）
20:31:26 第 1 张验证码图没抓到，稍后重试
...（连续 5 次）
20:31:43 人工输入也未通过，放弃本次验证
```

注意：**自动阶段一行日志都没有** —— 因为抓图失败只打了 `debug`。
真相是 `/processVerifyPng.ac` 这个验证码图接口已经不给图了（会话被挡在外面），
而程序还在每章重复：开视频 → 被拦 → 抓图失败 → 放弃 → 下一章。越撞评分越高。

### 17.2 改了什么

| 位置 | 原来 | 现在 |
|---|---|---|
| `captcha.solve()` 自动阶段 | 抓不到图也照样循环 8 轮（每轮 3 次请求） | **连续 3 次抓不到图就停**，并明确提示「疑似被临时封禁，休息 30~60 分钟」 |
| 人工阶段 | 抓图失败也继续换 5 次 | 失败 ≥3 次直接停 |
| `tasks.play_video` | 验证码没过 → 记一个失败任务点，继续下一章 | 抛 `CaptchaBlocked` |
| `tasks.run_chapter` | 把异常吞成单点失败 | `CaptchaBlocked` **向上抛** |
| `runner` | 记一条课程失败，继续下一门 | **整轮停止**，打印「休息 30~60 分钟 / 换网络后再跑」 |

实测：验证码图接口不可用时，`solve()` 从 40 多秒空转降到 **4.0 秒**停下；
`run_chapter` 抛出的 `CaptchaBlocked` 能一路传到 runner 并终止整轮。

### 17.3 使用建议

- 单次连续刷 **5~8 章**就歇一会儿，别一口气跑十几个小时；
- 被风控后不要立刻重跑，等 30~60 分钟，或换网络（手机热点）；
- 重跑前先在浏览器里打开一次课程页，确认没有验证码拦截；
- 如果一连几天都被拦，说明这个账号/出口 IP 已经被标记，换网络比换代码有效。

---

## 18. 多泳道并行（12-02 实现）

### 18.1 为什么慢：时间根本不在"播放"上

今晚真实日志（21 章 / 159 分钟）按环节归因：

| 环节 | 耗时 | 占比 |
|---|---|---|
| 文档（58 份 ×（12s 导航 + 60s 停留）） | 71 分钟 | 45% |
| 视频播放 | 18 分钟 | 11% |
| 验证码处理 | 9 分钟 | 6% |
| 空档（人不在） | 41 分钟 | 26% |
| 复查/换页/sleep | 约 15 分钟 | 9% |

结论：**瓶颈是"文档一份一份串行读"**，不是解码/计算，所以用 C++/Rust 重写没有意义（收益接近 0）。

### 18.2 架构：一个 Chrome + 四条泳道

```
Chrome（1 个进程）
├─ tab:video   视频（主线程，始终 1 路）
├─ tab:doc     文档 / 音频
├─ tab:quiz    章节测验（含翻页找第二页的章测）
└─ tab:hw      作业
```

- 任务点清单由主线程用 requests 扫（便宜），按类型塞进三条队列；
- 三条工作线程各自消费，**可以跑到视频前面**（视频在 1.2，文档已经去做 1.3/1.4）；
- 作业泳道课程一开始就去刷，不再等所有章节跑完；
- 全部收工后统一复查一次「服务端剩余任务点」。

### 18.3 实测踩到的三个坑（都已修）

| 现象 | 原因 | 处理 |
|---|---|---|
| 4 个浏览器实例并行时，视频连续「video 元素消失（重试 20 次仍无）」；单独 1 个浏览器同一条视频能过 | 同账号多浏览器实例互相干扰（播放器被顶掉） | 改成**单浏览器多标签页**；实测后台标签页播放正常、服务端 playTime 正常增长 |
| 第一次运行直接卡死，只有「泳道已启动」 | `TabPool.tab()` 持锁又调 `host()`，非重入锁死锁 | 改 `RLock` |
| 各泳道 `activate()` 抢焦点，视频泳道在"等 video 出现"时被抢走 → 找不到 video | 激活发生在拿锁之前 | 加**启动焦点锁**：导航→等 video 就绪这段独占前台，`activate()` 放在锁内；播放开始后立即释放 |

### 18.4 实测效果

以《军事理论》1.20 为例（视频 889s + 2 份文档 + 1 份章测）：

```
22:08:40  视频开始播放（2x）
22:09     章测发现并交卷（提交=True）
22:11:17  文档 1 读完
22:12:39  文档 2 读完
22:23     视频结束
=> 章节剩余 0，finished=True
```

文档和章测的时间完全被视频盖住。按样本外推：**159 分钟 → 约 85~105 分钟（1.5~1.9 倍）**，
视频越多的课收益越小（视频是单路瓶颈），文档/章测越多收益越大。

### 18.5 开关

```ini
[runtime]
parallel = true    ; false = 回到原来的单线程串行
```

注意事项：
- 视频固定 1 路，`[video] concurrency` 在并行模式下不生效；
- 一个 Chrome + 4 个标签页，内存约 1~1.5GB；
- 风控逻辑不变：任何泳道命中风控都会 `CaptchaBlocked` → 整轮停止。

---

## 19. 并行模式的控制台界面（12-02）

并行之后四条泳道的日志会和视频进度条抢同一行，完全看不清。现在加了 rich 仪表盘：

```
┌──────────── 课程：军事理论 [215212547:156636820] ────────────┐
│ ┌─ 视频 ──────────┐┌─ 文档 ──────────┐┌─ 章节测验 ─────┐┌─ 作业 ────┐ │
│ │ 1.16改3.mp4     ││ document:8dae…  ││ 中国古代国防…  ││ 军事理论  │ │
│ │  15.0% 完成0 失败0││  0.0% 完成3 失败0││  0.0% 完成2 失败0││ 已交 0    │ │
│ │ 127/846s 2.0x   ││ 文档停留 63s    ││ 本次成绩 100   ││ 无作业    │ │
│ └─────────────────┘└─────────────────┘└────────────────┘└──────────┘ │
├──────────────────────── 日志 ────────────────────────────────────┤
│ 22:50:17 提交=True；页面=已完成 本次成绩：100                      │
└──────────────────────────────────────────────────────────────────┘
```

要点：

- 进度条不再往 stdout 刷，而是画进「视频」那一栏（`_ProgressLine` 检测到仪表盘就改走 `ui.progress`）；
- 日志原来走 RichHandler，仪表盘模式下换成 `_UiHandler` 推进下方日志区，**文件日志照常写**（`data/logs/` 里仍然是完整记录）；
- 仪表盘只在并行模式下启用；`[runtime] color = false` 或 `parallel = false` 时退回原来的普通输出。

---

## 20. 图书任务点（insertbook）自动完成（12-03）

### 20.1 以前为什么永远差一个

`insertbook` 的附件长这样（没有 objectId）：

```
module: insertbook, jobid: 1584532088116190, jtoken: b200697b…, job: True
property: {bookname: 古代中国政治制度十六讲, start: 1, end: 277}
```

旧代码里它既没有 `objectid`、也不匹配任何 module 分支，落到 `kind="unknown"` 被 `continue` 掉——
**任务点根本没进队列**，所以章节永远差 1，日志里也看不出原因。

### 20.2 阅读器的完成条件

`ananas/modules/innerbook/index.html` 里的逻辑：

```js
window.onchangepage = function (p) {
  ...
  if (jobid && p && end && p == end) {          // 翻到最后一页
    Ext.Ajax.request({ url: "/mooc-ans/job/book?jobid=…&knowledgeid=…",
                       success: greenligth });  // 打上 ans-job-finished
  }
};
```

阅读器本体是图片/canvas 渲染，DOM 里只有一个 fullscreen 按钮，没有可点的翻页控件，
所以改成**按同样的语义直接上报**：

```
GET /mooc-ans/job/book?jobid={jobid}&knowledgeid={kid}&courseid={cid}
    &clazzid={clazzid}&jtoken={jtoken}&checkMicroTopic=true&microTopicId=
```

返回 `{"msg":"添加考核点成功","status":true}` 即完成；幂等，重复调用无副作用。

### 20.3 实现与验证

- `api._parse_marg_jobs`：`insertbook` → `kind="book"`，并把 `jtoken / end / start / bookname` 带进 `Job.extra`；
- `tasks.read_book()`：按上面语义上报，`dry_run` 时只打印；
- 并行模式下图书任务点进**文档泳道**（纯 HTTP，不占浏览器）。

实测：

```
1.11 《古代中国政治制度十六讲》277 页 → 剩余 1 → 0，finished=True
1.16 《中国的抗日战争》293 页        → 剩余 1 → 0，finished=True
1.18 185 页                          → 剩余 1 → 0，finished=True
```

### 20.4 顺带修掉的"读正文附件"

`insertdoc / insertimage / insertppt` 里**没有 job=True、也没有 jobid** 的，是正文里的插图/PDF，不是任务点。
旧代码把它们也当任务点读，每份 72 秒；而且这类图在多个章节共用同一批 objectId，
抽样 40 个未完成章节就有 117 次无效阅读（约 2.3 小时）。现在统一跳过。

---

## 21. 泳道解耦：扫描独立成线程（12-03）

### 21.1 问题

第一版并行的"生产者"和"播放者"是同一条线程：

```python
for ch in pending:            # 主线程
    jobs = get_jobs(ch)
    q_doc.put(...); q_quiz.put(...)     # 喂完
    play_video(ch 的视频)                # 然后自己去播 5~10 分钟
```

结果：文档/章测把手上的活干完就只能等——**要等视频播完、主线程走到下一章才喂新的**，
完全违背并行初衷。

### 21.2 改法

```
lane-scan  ──扫描所有章节──►  q_video / q_doc / q_quiz
                                  │        │        │
主线程(视频) ◄────────────────────┘        │        │
lane-doc    ◄─────────────────────────────┘        │
lane-quiz   ◄──────────────────────────────────────┘
```

- `_scanner()` 一路往后扫（只是 HTTP，约 0.8s/章），把所有任务点铺进队列；
- 视频泳道只从 `q_video` 取活，不再负责扫描；
- 文档/章测可以跑到任何一章去，不再受视频进度限制。

### 21.3 验证（打桩测调度）

```
0.7s  video 3.5
1.7s  quiz  3.5
6.4s  quiz  3.6   ← 视频还停在 3.5
12.3s quiz  3.7
17.1s quiz  3.8   ← 四章章测全部做完，视频才进到 3.6
18.4s video 3.6
```

### 21.4 顺带

- 章测/文档泳道打开章节页后调用 `stop_media()`，把页里的 `<video>` 静音暂停，
  避免抢带宽导致视频泳道"长时间无进展"；
- 仪表盘每栏增加「待办 N」，标题增加「章节 x/y」——`待办 0` 表示真没活，
  `待办 > 0` 长时间不动才是卡住。

---

## 22. 版本号 / 标题 / Ctrl+C（12-03）

### 22.1 版本号规则

`superstar/__init__.py`：

```python
VERSION = "1.20"      # 主版本.次版本，次版本到 36 进位：1.36 → 2.1 → … → 2.36 → 3.1
def version_label() -> str:
    return f"Kanade-{VERSION} version"
```

**每次改代码都要 +1**，界面标题末尾显示 `Kanade-1.20 version`。

### 22.2 标题带账号名

```
谭建宇  课程：军事理论  [215212547:156636820]  章节 117/117  Kanade-1.20 version
```

用户名在 `Login` 里写入 `session.user_name`，仪表盘通过 `ui.set_course(title, user=...)` 使用；
非仪表盘模式的横幅也会带上版本号。

### 22.3 Ctrl+C 卡死

两个原因：

1. `for t in threads: t.join()` **没有超时**——主线程中断后仍会等一个正在播视频的工作线程（可能几分钟）；
2. 仪表盘 `Live(screen=True)` 占着备用屏幕，中断后终端没恢复，看起来像"没反应"。

修法：

- `finally` 里**先 `dash.stop()` + 恢复控制台**，再清队列；
- `t.join(timeout=3)`，工作线程本来就是 daemon，超时就放弃；
- `cli.main` 的 `KeyboardInterrupt` 分支关闭浏览器并返回 130。

实测：触发 SIGINT 后 **4.0 秒**退出，并打印「收到 Ctrl+C，正在停止并行泳道…」。
