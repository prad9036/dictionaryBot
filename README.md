# Telegram vocabulary quiz

Run one instance with Python 3.10+ and internet access. No packages are needed.
Set BOT_TOKEN in the environment or put BOT_TOKEN=your-token in .env beside bot.py.
Use a bot configured for polling with no active webhook.

```sh
python3 -m unittest -v
python3 bot.py
```

Keep the process running. Open a private chat with your bot and send /start.
Choose a test and difficulty from example.txt or select Practice for five local
questions. /quiz resumes an active round. /cancel saves a partial attempt and
opens the menu. /history shows the latest ten rounds and /stats counts all
answered questions, including practice and cancelled rounds.

Keep quiz.sqlite3 on persistent storage. It contains Telegram chat IDs, question
snapshots, answers and UTC timestamps. Protect it and .env. Stop the process
before copying the database for backup.

The Twinword adapter posts area and level to the example URL and takes up to
ten questions. The example lacks a response. The parser assumes quizlist or
questions, quiz or question, option or options arrays, and correct or answer
as exact option text or a one-based number. Verify numeric indexing against a
live sample before relying on scores. Failed requests and unrecognized sets
offer retry and local practice.

For vocabulary tests, tap the word most closely related to all three clues.
Practice uses definitions. /stats shows quiz status counts, lifetime and
rolling seven-day accuracy, and results by test and difficulty. Each answer
counts once. Practice contributes to overall accuracy and has its own test
row, but has no difficulty level.

## Word tools

Send /words for examples. Lookups leave the active quiz and scores unchanged.

- /define hello or /dictionary hello shows definitions, examples, origin,
  pronunciation and an audio link when available.
- /thesaurus elegant lists synonyms and antonyms.
- /rhyme time or /rhymes time lists rhyming words.

Word tools require no configured API key. DictionaryAPI.dev handles definitions
first, with API Ninjas as backup. Thesaurus and rhyme requests try API Ninjas
first, then DictionaryAPI.dev and Datamuse respectively. The fallback receives
the same search term if the first service fails or returns no results.
