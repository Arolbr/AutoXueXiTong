# AutoXueXiTong · 学习通自动化

自动完成学习通的**课程任务点（视频/文档/音频）、章节测验、作业**。
所有可变参数集中在 **`config.ini`**，改配置不用动代码。因为**`config.ini`**包含敏感信息, 所以我只上传了**`config.example.ini`** **如果遇到问题请在Github提交Issues, 提交Issues时请描述清楚问题并且附带日志以便处理** 

#### 网页端已开源, 地址: [Arolbr/AutoXueXiTongWeb: 配合另一个项目(AutoXueXiTong)的一个网页端控制台, 包括前后端](https://github.com/Arolbr/AutoXueXiTongWeb)

---

## 1. 快速开始(配置文件是config.ini, 项目拉取后请将config.example.ini修改为config.ini)

```bat
克隆仓库: git clone https://github.com/Arolbr/AutoXueXiTong.git

1. 首先将项目拉取到自己喜欢的位置后把 config.example.ini 这个文件的文件名修改为 config.ini

2. 双击打开 config.ini 进行账号, 密码, 课程以及 AI 的 api_key 配置

3. 课程配置需要遵循 courseid : clazzid 的格式

4. courseid 和 clazzid 可以浏览器中打开学习通网页版登录后点击需要刷的课程, 然后在浏览器上方的地址栏中即可找到 courseid 和 clazzid

5. 视频倍数档位有 16x 8x 4x 2x 默认配置是 2x 也可以自行设定更快的倍数, 但是更快的倍数更容易被服务器驳回, 经过大量测试, 2x 是最稳定的倍数, 所以默认配置是 2x

6. AI 配置中有两个, 一个是 AI 版本的 AI 配置, 这是答题 AI 的配置, 不具备识图功能, 默认使用 DeepSeek 进行答题, 对于识图部分的 AI 配置又是一个独立的 AI 配置, 用于识别图片题目(例如: 图中是什么植物)

7. 所有配置完成后在项目根目录双击 run.bat 即可开始  update.bat 是更新脚本, 用于拉取GitHub 的代码更新

8. 以上便是基础食用方法, 更进阶的使用方法请自行向下查看文档学习
```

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

---

## 6. 文档索引

| 文档 | 内容 |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | 模块职责、任务执行引擎、异常体系、日志与数据模型 |
| [docs/CHANGELOG.md](docs/CHANGELOG.md) | 版本历史（按版本号） |
| [docs/DEVLOG.md](docs/DEVLOG.md) | 实测记录、踩坑过程、站点改版应对（本文件原先塞在 README 里） |
| [docs/TESTING.md](docs/TESTING.md) | 自动化测试与 CI |
| [config.example.ini](config.example.ini) | 全部配置项的样例（复制成 config.ini 再改） |

## 7. 常见问题（一句话版）

| 问题 | 去哪看 |
|---|---|
| 视频播完不通过 | docs/DEVLOG.md §8.5「倍速不是都能被服务端承认」 |
| 章节测验找不到 | docs/DEVLOG.md §11 章测在第二页卡片 |
| 题目是乱码 | docs/DEVLOG.md 字体混淆；`[ai] ocr_enabled` 要开 |
| 验证码弹出来 | docs/DEVLOG.md 风控与验证码；接口改版见最近一条 |
| 作业识别不到 | docs/DEVLOG.md 作业板块（新版是 stuActiveList） |
| 想加自己的任务类型 | docs/ARCHITECTURE.md「任务执行引擎」 |
