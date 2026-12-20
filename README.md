# Telegram vocabulary quiz

Run one instance with Python 3.10+ and internet access. No packages are needed.
Set BOT_TOKEN, CF_ACCOUNT_ID, CF_DATABASE_ID and CF_API_TOKEN in the environment
or in .env beside bot.py. Use a dedicated Cloudflare D1 database and a token
with D1 edit access. The host needs the Asia/Kolkata time zone database.
Use a bot configured for polling with no active webhook.

```sh
python3 -m unittest -v
python3 bot.py
```

Keep the process running. Open a private chat with your bot and send /start.
Tap Start quiz or send /quiz. Choose a test and difficulty or Quick practice for five local
questions. /quiz resumes an active round. /cancel saves a partial attempt and
opens the menu. /history shows the latest ten rounds and /stats counts all
answered questions, including practice and cancelled rounds.

## Storage and daily delivery

The bot initializes D1 at startup. For the first launch keep the old quiz.sqlite3
beside bot.py to import its rounds and answers once. Conflicting records stop
the import. Back up the local file and keep it and .env private. Subsequent
writes go to D1. A D1 outage stops startup to avoid splitting the records.

The polling process checks every minute from 09:00 Asia/Kolkata until midnight.
It sends the daily card to private chat users, including users with imported
rounds. Earlier dictionary-only users must interact once to become known.
Use /stop to pause and /subscribe to resume. Keep one process online.
Delivery is retried until recorded, so a crash between sending and recording
can cause a duplicate. No past dates are broadcast.

- /today reopens the word and its recall quiz. A rotating bank of 31 words
  supplies the word, with a DictionaryAPI definition when available and a
  built-in fallback. The first answer counts. /daily_stats shows group results.
- /mistakes lists missed target words across quiz types. /revise retests up
  to ten at a time with shuffled choices. A correct revision clears the word
  until another miss. Previous scores stay intact.
- Send a word directly for a dictionary card. Buttons play available audio,
  show examples, origin, synonyms or antonyms, translate to Hindi via MyMemory,
  save the word, or make a definition quiz. /saved shows up to 50 saved words.
  Successful dictionary card lookups store the word and user ID in D1.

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

## Navigation

/start opens the dashboard with your accuracy, saved word count and number
of words to review. Use Settings (/settings) to pause or resume daily words
and Help (/help) for command examples. Returning to the dashboard during a
quiz keeps your place. Tap Resume quiz or send /quiz to continue.

With no active round, /quiz opens the course list. Choose a school level, exam or Mixed
vocabulary, then select a difficulty from 1 (easiest) to 10 (hardest).
Back to tests changes the selection. Cancel quiz ends that specific attempt
and preserves submitted answers. /cancel ends the current regular quiz.
Cancel dismisses a tool without affecting a quiz in progress. Cancel daily
quiz returns to the daily word without submitting an answer.

## Quiet delivery

Automatic daily messages wait while a quiz, course selector, daily activity,
dictionary or other tool is open. These checks survive restarts. Close the dashboard or cancel
each open tool, finish the quiz, or use /cancel to end the current quiz
and clear open operations. There is no inactivity timeout. The scheduler
retries on its next pass that day and skips days already answered. Explicit
requests such as /today remain available throughout.
