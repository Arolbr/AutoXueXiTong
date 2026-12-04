"""任务执行引擎：注册、分发、未知类型报错。"""
import unittest

from superstar import engine


class EngineTest(unittest.TestCase):
    def setUp(self):
        engine.reset()

    def tearDown(self):
        engine.reset()

    def test_register_and_dispatch(self):
        @engine.register("video")
        def _h(x, y):
            return x + y

        task = engine.Task(kind="video", course=None, chapter=None, job=None)
        self.assertEqual(engine.dispatch(task, 1, 2), 3)

    def test_unknown_kind_raises(self):
        task = engine.Task(kind="mystery", course=None, chapter=None, job=None)
        with self.assertRaises(Exception) as ctx:
            engine.dispatch(task)
        self.assertEqual(getattr(ctx.exception, "code", ""), "E4001")

    def test_handler_exception_becomes_task_failed(self):
        @engine.register("document")
        def _boom(*a, **k):
            raise ValueError("坏了")

        task = engine.Task(kind="document", course=None, chapter=None, job=None)
        with self.assertRaises(Exception) as ctx:
            engine.dispatch(task)
        self.assertEqual(getattr(ctx.exception, "code", ""), "E4001")


if __name__ == "__main__":
    unittest.main()
