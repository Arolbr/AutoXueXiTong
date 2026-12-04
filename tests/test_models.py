"""运行状态：落盘、读回、断点信息。"""
import tempfile
import unittest
from pathlib import Path

from superstar.models import RunState


class StateTest(unittest.TestCase):
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            st = RunState(version="1.30")
            st.mark_chapter("c1", "课程一", "1.1", "绪论", 2, False)
            st.mark_chapter("c1", "课程一", "1.2", "第二节", 0, True)
            st.save(Path(d))

            back = RunState.load(Path(d))
            self.assertEqual(back.version, "1.30")
            self.assertEqual(back.pending_chapters("c1"), ["1.1"])
            self.assertTrue(back.courses["c1"].chapters["1.2"].finished)

    def test_missing_file_is_empty_state(self):
        with tempfile.TemporaryDirectory() as d:
            st = RunState.load(Path(d))
            self.assertEqual(st.courses, {})


if __name__ == "__main__":
    unittest.main()
