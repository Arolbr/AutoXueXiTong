# 测试与 CI

## 1. 本地怎么跑

```bat
python -m unittest discover -s tests -v
python tools\selftest.py
python tools\selftest_js.py
python tools\check_config.py
```

| 命令 | 覆盖 |
|---|---|
| `unittest discover` | 引擎注册/分发/未知类型、异常码与语义、复查投票、状态文件读写 |
| `tools/selftest.py` | 选项归一、题干清洗、统计口径、验证码语义 |
| `tools/selftest_js.py` | 页面 JS 语法与选择题/判断题取值（需要 node） |
| `tools/check_config.py` | ini 与代码是否对齐、有无凭据泄漏 |

## 2. Mock 约定

- **接口**：`api.s.get` 可用 `unittest.mock.patch` 返回固定 HTML/JSON；
- **浏览器**：`TabPool.tab()` 与 `VideoPlayer` 的方法都可以打桩（返回 dummy 对象），
  调度测试不需要真开 Chrome（见 `tests/test_review.py` 的 SeqAI 写法）；
- **AI**：只要对象有 `answer(q, allow_db=True)` 就能当 answerer 用，方便构造投票序列。

## 3. CI

`.github/workflows/ci.yml`：push / PR 时跑 compileall + unittest + selftest + selftest_js。
CI 不访问学习通，全部用 mock 与本地用例。

## 4. 加一个测试的步骤

1. 在 `tests/` 新建 `test_xxx.py`，用 `unittest.TestCase`；
2. 只依赖纯逻辑（不要真发网络请求）；
3. 本地 `python -m unittest discover -s tests` 通过后再提交。
