"""复查投票：过半即停、上限 10 轮、平票取更早。"""
import types
import unittest

from superstar.review import ReviewService


class SeqAI:
    def __init__(self, seq):
        self.seq = list(seq)
        self.i = 0

    def answer(self, q, allow_db=True, image_b64=""):
        v = self.seq[min(self.i, len(self.seq) - 1)]
        self.i += 1
        return types.SimpleNamespace(question=q, value=v, confidence=0.8,
                                     source="ai", accepted=True)


Q = types.SimpleNamespace(qid="1", qtype="single", stem="题", options=[],
                          has_image=False, images=[], raw={})


def vote(seq, first="A", cap=10):
    svc = ReviewService(SeqAI(seq), max_rounds=cap)
    return svc._vote(Q, first)


class ReviewVoteTest(unittest.TestCase):
    def test_agree_stops_at_one(self):
        w, votes, maj = vote(["A"])
        self.assertEqual(w, "A")
        self.assertTrue(maj)
        self.assertEqual(len(votes), 2)

    def test_second_vote_overrides(self):
        w, votes, maj = vote(["B", "B"])
        self.assertEqual(w, "B")
        self.assertTrue(maj)

    def test_back_to_first(self):
        w, _, maj = vote(["B", "A"])
        self.assertEqual(w, "A")
        self.assertTrue(maj)

    def test_all_different_hits_cap(self):
        seq = list("BCDEFGHIJKL")
        w, votes, maj = vote(seq, cap=10)
        self.assertFalse(maj)
        self.assertEqual(len(votes), 11)   # 首答 + 10 轮
        self.assertEqual(w, "A")           # 平票取更早

    def test_subjective_skipped(self):
        svc = ReviewService(SeqAI(["A"]))
        q = types.SimpleNamespace(qid="2", qtype="short", stem="论述", options=[],
                                  has_image=False, images=[], raw={})
        fut = svc.check_async(q, None)
        self.assertIsNone(fut.result(timeout=1))


if __name__ == "__main__":
    unittest.main()
