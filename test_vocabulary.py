import unittest
from unittest.mock import patch

import bot
import vocabulary


class WordTests(unittest.TestCase):
    @patch("vocabulary.request_data")
    def test_during_quiz(self, request):
        db = bot.connect(":memory:")
        self.addCleanup(db.close)
        before = bot.handle(db, 1, "practice")
        request.return_value = [{"meanings": [{"partOfSpeech": "noun", "definitions": [
            {"definition": "a greeting", "example": "Hello!"}]}]}]
        self.assertIn("a greeting", bot.handle(db, 1, "/define hello")[0])
        self.assertEqual(before, bot.handle(db, 1, "/quiz"))

    @patch("vocabulary.request_data")
    def test_fallback(self, request):
        request.side_effect = [TimeoutError(), {"valid": True, "definition": "rules"}]
        self.assertIn("rules", vocabulary.lookup("/define", "code"))
        self.assertEqual(request.call_args.args[0], "dictionary")
        request.side_effect = [{"synonyms": ["fine", "fine"], "antonyms": ["crude"]}]
        result = vocabulary.lookup("/thesaurus", "elegant")
        self.assertEqual(result.count("fine"), 1)
        self.assertIn("crude", result)

    @patch("vocabulary.request_data")
    def test_rhymes(self, request):
        request.return_value = ["lime", "lime", "chime"]
        self.assertIn("lime, chime", vocabulary.lookup("/rhyme", "time"))
        request.assert_called_once_with("rhyme", "time")

    @patch("vocabulary.urlopen")
    def test_request_headers_and_fallback(self, open_url):
        from io import BytesIO
        from urllib.error import HTTPError
        open_url.side_effect = [HTTPError("", 403, "Forbidden", {}, None),
                                BytesIO(b'[{"word":"chime"}]')]
        self.assertIn("chime", vocabulary.lookup("/rhyme", "good time"))
        first, second = [call.args[0] for call in open_url.call_args_list]
        self.assertEqual(first.full_url, "https://api.api-ninjas.com/v1/rhyme?word=good+time")
        self.assertEqual(first.get_header("Referer"), "https://api-ninjas.com/")
        self.assertEqual(first.get_header("Origin"), "https://api-ninjas.com")
        self.assertFalse(first.has_header("X-api-key"))
        self.assertIn("rel_rhy=good+time", second.full_url)

    @patch("vocabulary.request_data")
    def test_dictionary_miss_after_timeout(self, request):
        request.side_effect = [TimeoutError(), {"definition": "", "word": "laptop", "valid": False}]
        self.assertEqual(vocabulary.lookup("/dictionary", "laptop"),
                         "“laptop” isn’t listed in this dictionary.")

    @patch("vocabulary.request_data", side_effect=TimeoutError)
    def test_dictionary_outage(self, request):
        self.assertIn("Lookup unavailable", vocabulary.lookup("/define", "laptop"))
