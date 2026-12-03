import unittest
from model import Candidates, WORDS


class CandidateTest(unittest.TestCase):
    def test_page_and_commit(self):
        model = Candidates()
        self.assertEqual(model.entries, WORDS[:5])
        model.page(-1)
        self.assertEqual(model.index, 2)
        model.page(1)
        self.assertEqual(model.entries, WORDS[5:])
        self.assertEqual(model.selected, 2)
        model.page(1)
        self.assertEqual(model.index, 7)
        model.choose(4)
        self.assertTrue(model.open)
        result = []
        model.resultChanged.connect(result.append)
        model.choose(3)
        self.assertEqual(model.index, 8)
        self.assertFalse(model.open)
        self.assertEqual(result, ['確定プレビュー: 口承'])
        model.move(-1)
        self.assertEqual(model.index, 8)

    def test_bounds_cancel_reopen(self):
        model = Candidates()
        model.move(-100)
        self.assertEqual(model.index, 0)
        model.move(100)
        self.assertEqual(model.index, len(WORDS) - 1)
        model.cancel()
        self.assertFalse(model.isOpen)
        model.reopen()
        self.assertTrue(model.isOpen)
        self.assertEqual(model.position, '9 / 9')


if __name__ == '__main__':
    unittest.main()
