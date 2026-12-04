"""异常体系：错误码稳定、fatal/retryable 语义。"""
import unittest

from superstar import errors


class ErrorTest(unittest.TestCase):
    def test_codes_are_unique(self):
        codes = [c.code for c in (errors.ConfigError, errors.AuthExpired,
                                  errors.CaptchaBlocked, errors.NetworkError,
                                  errors.ParseError, errors.TaskFailed, errors.DataError)]
        self.assertEqual(len(codes), len(set(codes)))

    def test_fatal_flags(self):
        self.assertTrue(errors.CaptchaBlocked("x").fatal)
        self.assertTrue(errors.ConfigError("x").fatal)
        self.assertFalse(errors.NetworkError("x").fatal)
        self.assertTrue(errors.NetworkError("x").retryable)

    def test_str_contains_code_and_task(self):
        e = errors.TaskFailed("超时", task_id="abc123")
        self.assertIn("E4001", str(e))
        self.assertIn("task=abc123", str(e))


if __name__ == "__main__":
    unittest.main()
