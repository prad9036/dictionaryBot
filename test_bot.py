import tempfile
import unittest
from unittest.mock import patch

import bot


class QuizTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = folder.name + "/test.db"
        self.open_db()

    def open_db(self):
        self.db = bot.connect(self.path)
        self.addCleanup(self.db.close)

    def act(self, action, user=1):
        with self.db:
            return bot.handle(self.db, user, action)

    def test_restart_and_replay(self):
        _, rows = self.act("practice")
        tap = rows[0][0][1]
        self.act(tap)
        self.db.close()
        self.open_db()
        question = self.act("/quiz")
        self.assertIn("2/5", question[0])
        self.assertEqual(question, self.act(tap))
        self.assertIn("0/0", self.act("/stats", 2)[0])
        self.act("/cancel")
        self.assertIn("cancelled", self.act("/history")[0])

    @patch("bot.fetch")
    def test_scoring(self, fetch):
        fetch.return_value = bot.parse({"quizlist": [
            {"quiz": ["large", "big"], "option": ["tiny", "huge"], "correct": 2},
            {"question": "fast", "options": ["quick", "slow"], "answer": "quick"}]})
        _, levels = self.act("area:ms")
        _, rows = self.act(levels[0][2][1])
        fetch.assert_called_once_with("ms", "3")
        _, rows = self.act(rows[1][0][1])
        self.assertIn("1/2", self.act(rows[1][0][1])[0])
        self.assertIn("1 completed", self.act("/stats")[0])
        self.assertIn("finished", self.act("/history")[0])

    @patch("bot.fetch", side_effect=TimeoutError)
    def test_fallback(self, fetch):
        _, rows = self.act("play:sat:3")
        self.assertIn("Practice", self.act(rows[0][1][1])[0])

    @patch("bot.fetch")
    def test_matching_and_stats(self, fetch):
        fetch.return_value = [["community, country, domain", ["state", "car"], 0]] * 2
        question, rows = self.act("play:es:1")
        self.assertIn("most closely related to all three clues", question)
        self.act(rows[0][0][1])
        self.assertIn("all three clues", self.act("/quiz")[0])
        self.act("/cancel")
        self.db.execute("UPDATE answers SET answered=datetime('now', '-8 days')")
        _, rows = self.act("play:es:2")
        self.act(rows[1][0][1])
        report = self.act("/stats")[0]
        for line in ("1 active · 1 cancelled", "ES · 1/2 (50%)", "Level 1 · 1/1 (100%)",
                     "Level 2 · 0/1 (0%)", "Last 7 days · 0/1 (0%)", "1 incorrect"):
            self.assertIn(line, report)
        self.act("/cancel")
        prompt, rows = self.act("practice")
        self.assertNotIn("three clues", prompt)
        self.act(rows[0][0][1])
        self.assertIn("Practice · ", self.act("/stats")[0])

    def test_course_navigation(self):
        text, rows = self.act("/quiz")
        self.assertIn("three clues", text)
        self.assertEqual([len(row) for row in rows], [2] * 6 + [1, 2])
        courses = {data: label for row in rows for label, data in row if data.startswith("area:")}
        self.assertEqual(len(courses), 12)
        for action, label in courses.items():
            self.assertGreater(len(label), 8)
            prompt, levels = self.act(action)
            self.assertIn(label, prompt)
            self.assertIn("10 is hardest", prompt)
            self.assertEqual(self.act(levels[-1][0][1]), (text, rows))
            self.assertIn("Closed", self.act(levels[-1][1][1])[0])
        self.assertEqual(self.db.execute("SELECT count(*) FROM rounds").fetchone()[0], 0)

    def test_scoped_cancel(self):
        quiz = self.act("practice")
        _, tools = self.act("/words")
        self.act(tools[-1][0][1])
        self.assertEqual(self.act("/quiz"), quiz)
        cancel = quiz[1][-1][0][1]
        self.assertIn("Quiz cancelled", self.act(cancel)[0])
        current = self.act("practice")
        self.act(cancel)
        self.assertEqual(self.act("/quiz"), current)
        self.assertEqual(self.act("/start")[1][-1][0][1], current[1][-1][0][1])

    @patch("vocabulary.request_data", side_effect=TimeoutError)
    def test_daily_cancel(self, _):
        quiz = self.act("practice")
        daily = self.act("/today")
        _, choices = self.act(daily[1][0][0][1])
        self.assertEqual(self.act(choices[-1][0][1]), daily)
        self.assertIn("0 participants", self.act("/daily_stats")[0])
        self.assertEqual(self.act("/quiz"), quiz)

    def test_dashboard_navigation_and_settings(self):
        text, rows = self.act("/start")
        self.assertIn("Accuracy · —", text)
        self.assertEqual([len(row) for row in rows[:5]], [2] * 5)
        self.assertEqual({data for row in rows[:5] for _, data in row},
                         {"/quiz", "/words", "/today", "/saved", "/revise",
                          "/mistakes", "/stats", "/history", "/settings", "/help"})
        _, courses = self.act(rows[0][0][1])
        self.assertEqual(self.act(courses[-1][0][1]), (text, rows))
        _, settings = self.act(rows[4][0][1])
        status, settings = self.act(settings[0][0][1])
        self.assertIn("Paused", status)
        self.assertIn("Paused", self.act("/settings")[0])
        self.assertIn("On", self.act(settings[0][0][1])[0])
        _, help_rows = self.act("/help")
        self.assertEqual(self.act(help_rows[-1][0][1]), (text, rows))

    @patch("bot.practice", return_value=[["first", ["x","y"], 1], ["next", ["a","b"], 0]])
    def test_dashboard_summary_and_resume(self, _):
        self.db.execute("INSERT INTO cards(user, word, saved) VALUES(1, 'hello', 1)")
        _, rows = self.act("practice")
        self.act(rows[0][0][1])
        text, dashboard = self.act("/start")
        for item in ("Accuracy · 0%", "Saved · 1", "Words to review · 1"):
            self.assertIn(item, text)
        self.assertIn("Saved · 0", self.act("/start", 2)[0])
        self.assertIn("Resume", dashboard[0][0][0])
        prompt, rows = self.act(dashboard[0][0][1])
        self.assertIn("2/2", prompt)
        self.act(rows[0][0][1])
        self.assertIn("Accuracy · 50%", self.act("/start")[0])
