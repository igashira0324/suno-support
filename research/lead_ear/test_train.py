"""学習の計算の試験 (yue2/.venv-sheetsage2、CPU、数秒)。  python research/lead_ear/test_train.py"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import torch  # noqa: E402
import torch.nn.functional as F  # noqa: E402
from train import _told  # noqa: E402

FIRST, WORDS = 200, 400                                            # 高さの記号は 200〜327


class Octave(unittest.TestCase):
    def setUp(self):
        torch.manual_seed(1)
        self.table, self.goal = torch.randn(WORDS, 16), torch.tensor([FIRST + 69, 5, FIRST + 60, 350])
        self.hidden = torch.randn(4, 16, requires_grad=True)

    def test_plain(self):
        """オクターブも教えるときは、ふつうの差"""
        each, _ = _told(self.hidden, self.table, self.goal, self.hidden.detach(), self.table, 0)
        self.assertTrue(torch.allclose(each, F.cross_entropy(self.hidden @ self.table.T, self.goal, reduction="none"), atol=1e-4))

    def test_same_as_before(self):
        """元の AI と同じなら、高さの差は「その音の名前を書く確からしさ」だけで決まる"""
        each, _ = _told(self.hidden, self.table, self.goal, self.hidden.detach(), self.table, FIRST)
        share = F.softmax(self.hidden @ self.table.T, -1)
        for row, tone in ((0, 69), (2, 60)):
            named = sum(share[row, FIRST + p] for p in range(tone % 12, 128, 12))
            self.assertAlmostEqual(each[row].item(), -named.log().item(), places=3)
        plain = F.cross_entropy(self.hidden @ self.table.T, self.goal, reduction="none")
        self.assertTrue(torch.allclose(each[[1, 3]], plain[[1, 3]], atol=1e-4))                 # 高さ以外の記号は、これまでどおり

    def test_octave_follows_the_original(self):
        """答えと違うオクターブでも、元の AI がそう書くなら、差は小さい。答えのオクターブへは引っぱらない"""
        table = torch.eye(WORDS)
        older = torch.zeros(1, WORDS)
        older[0, FIRST + 81] = 20.0                                 # 元の AI は、答え (69) の 1 オクターブ上を書く
        goal = torch.tensor([FIRST + 69])
        cost = lambda p: _told(F.one_hot(torch.tensor([FIRST + p]), WORDS).float() * 20.0, table, goal, older, table, FIRST)  # noqa: E731
        (above, hit), (same, _), (wrong, miss) = cost(81), cost(69), cost(70)
        self.assertLess(above.item(), 0.01)
        self.assertGreater(same.item(), 5.0)
        self.assertGreater(wrong.item(), 5.0)
        self.assertEqual((hit.item(), miss.item()), (1.0, 0.0))

    def test_gradient(self):
        each, _ = _told(self.hidden, self.table, self.goal, torch.randn(4, 16), self.table, FIRST)
        each.sum().backward()
        self.assertTrue(torch.isfinite(self.hidden.grad).all())


if __name__ == "__main__":
    unittest.main()
