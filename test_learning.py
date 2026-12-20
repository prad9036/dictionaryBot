import json
import tempfile
import unittest
from datetime import datetime
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock, patch

import bot
import learning
import storage


class LearningTests(unittest.TestCase):
    def setUp(self):
        self.db = bot.connect(":memory:")
        self.addCleanup(self.db.close)

    def act(self, action, user=8):
        return bot.handle(self.db, user, action)

    @patch("vocabulary.request_data", side_effect=TimeoutError)
    def test_daily_and_revision(self, _):
        original = self.act("practice")
        text, rows = self.act("/today")
        word = text.splitlines()[2]
        _, options = self.act(rows[0][0][1])
        wrong = next(d for [(w,d)] in options if w != word)
        right = next(d for [(w,d)] in options if w == word)
        self.assertIn("Missed", self.act(wrong)[0])
        self.assertIn("Missed", self.act(right)[0])
        self.assertIn("0/1", self.act("/daily_stats")[0])
        self.assertIn("Daily · 0/1", self.act("/stats")[0])
        self.assertIn(word, self.act("/mistakes")[0])
        self.assertNotIn(word, self.act("/mistakes",9)[0])
        self.assertEqual(original, self.act("/quiz"))
        self.act("/cancel")
        _, options = self.act("/revise")
        self.act(next(d for [(w,d)] in options if w != word))
        _, options = self.act("/revise")
        self.act(next(d for [(w,d)] in options if w == word))
        self.assertIn("No mistakes", self.act("/mistakes")[0])

    @patch("bot.time.sleep")
    @patch("vocabulary.request_data", side_effect=TimeoutError)
    def test_broadcast(self, *_):
        self.act("/subscribe")
        self.act("/stop",9)
        send = Mock()
        for hour in (8,9,10):
            bot.announce(self.db,send,datetime(2026,12,20,hour))
        send.assert_called_once()
        self.assertEqual(send.call_args.kwargs["chat_id"],8)

    @patch("vocabulary.request_data")
    def test_card(self, request):
        request.return_value = [{"meanings":[{"partOfSpeech":"noun",
            "definitions":[{"definition":"a greeting","example":"Hello!"}]}]}]
        text, rows = self.act(bot.parse_message("hello"))
        self.assertIn("a greeting",text)
        self.assertEqual(len(rows),5)
        self.act(rows[0][1][1])
        self.assertIn("hello", str(self.act("/saved")))
        self.assertIn("Hello!", self.act(rows[1][0][1])[0])
        _, options = self.act(rows[3][0][1])
        self.act(next(d for [(w,d)] in options if w != "hello"))
        self.assertIn("hello",self.act("/mistakes")[0])

    def d1_query(self, request, timeout):
        payload = json.loads(request.data)
        rows = self.db.execute(payload["sql"], payload["params"]).fetchall()
        return BytesIO(json.dumps({"success": True, "result": [
            {"success": True, "results": {"rows": rows}}]}).encode())

    def test_d1_perfect_practice_score(self):
        with patch("storage.urlopen", self.d1_query):
            db = storage.D1("account", "database", "token")
            _, rows = bot.handle(db, 8, "practice")
            questions = json.loads(db.execute("SELECT questions FROM rounds").fetchone()[0])
            for _, _, correct in questions:
                text, rows = bot.handle(db, 8, rows[correct][0][1])
                self.assertIn("Correct!", text)
            self.assertIn("Final score · 5/5", text)
            self.assertIn("5/5", bot.handle(db, 8, "/history")[0])
            self.assertIn("5/5 (100%)", bot.handle(db, 8, "/stats")[0])

    def test_d1_import(self):
        with tempfile.TemporaryDirectory() as folder, patch("storage.urlopen", self.d1_query):
            path = Path(folder)/"old.db"
            old = bot.connect(path)
            old.execute("INSERT INTO rounds(user,title,questions) VALUES(8,'ES · Level 1',?)",
                        (json.dumps([["community, country, domain",["state","car"],0]]),))
            bot.handle(old,8,"answer:1:0:1")
            old.commit()
            old.close()
            remote = storage.initialize(storage.D1("account","database","token"))
            for _ in range(2):
                storage.migrate(remote,path)
            self.assertIn("state",bot.handle(remote,8,"/mistakes")[0])
            self.assertEqual(remote.execute("SELECT user FROM members").fetchone(),[8])
            _, options = bot.handle(remote,8,"/revise")
            bot.handle(remote,8,next(d for [(w,d)] in options if w=="state"))
            self.assertIn("No mistakes",bot.handle(remote,8,"/revise")[0])

    @patch("bot.time.sleep")
    @patch("vocabulary.request_data", side_effect=TimeoutError)
    def test_defer_until_idle(self, *_):
        send = Mock()
        now = datetime(2026, 12, 20, 9)
        for user in (8, 9, 10):
            self.act("/subscribe", user)
        _, menu = self.act("area:ms")
        _, tools = self.act("/words")
        self.act("practice", 9)
        bot.announce(self.db, send, now)
        self.assertEqual([c.kwargs["chat_id"] for c in send.call_args_list], [10])
        self.act(tools[-1][-1][1])
        bot.announce(self.db, send, now)
        self.assertEqual(send.call_count, 1)
        self.act(menu[-1][-1][1])
        self.act("/cancel", 9)
        bot.announce(self.db, send, now)
        bot.announce(self.db, send, now)
        self.assertEqual([c.kwargs["chat_id"] for c in send.call_args_list], [10,8,9])

    @patch("vocabulary.request_data", side_effect=TimeoutError)
    def test_daily_quiz_and_other_screen(self, _):
        self.act("/subscribe")
        _, rows = self.act("/today")
        self.act(rows[0][0][1])
        _, stats = self.act("/stats")
        self.act(stats[-1][-1][1])
        send = Mock()
        bot.announce(self.db, send, datetime.now(learning.ZONE).replace(hour=10))
        send.assert_not_called()

    def test_activity_during_broadcast(self):
        self.act("/subscribe")
        send = Mock()
        def prepare(*args):
            self.act("/start")
            return "Daily word", []
        with patch("learning.today", side_effect=prepare):
            bot.announce(self.db, send, datetime(2026, 12, 20, 9))
        send.assert_not_called()

    def test_repair_legacy_scores(self):
        with patch("storage.urlopen", self.d1_query):
            db = storage.D1("account", "database", "token")
            db.execute("DELETE FROM imports WHERE name='numeric-scores-v1'")
            questions = [["a greeting", ["hello", "bye"], 0],
                         ["a color", ["blue", "tree"], 0],
                         ["an animal", ["dog", "hat"], 0]]
            db.execute("INSERT INTO rounds(user,title,questions) VALUES(8,'Practice',?)",
                       (json.dumps(questions),))
            for pos, result in enumerate(["True", "False", 1]):
                db.execute("INSERT INTO answers(round_id,position,choice,correct) VALUES(1,?,?,?)",
                           (pos, pos % 2, result))
            storage.initialize(db)
            storage.initialize(db)
            self.assertIn("2/3", bot.handle(db, 8, "/history")[0])
            self.assertIn("2/3 (67%)", bot.handle(db, 8, "/stats")[0])
            self.assertEqual(db.execute("SELECT word FROM mistakes"), [["blue"]])
