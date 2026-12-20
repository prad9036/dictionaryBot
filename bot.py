import vocabulary
import json
import os
import random
import sqlite3
import time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
AREAS = "es ms hs ksat toeic toefl teps sat ielts gre gmat overall".split()
LEVELS = list(map(str, range(1, 11)))
WORDS = {
    "brief": "short in duration", "scarce": "hard to find",
    "vivid": "bright and clear", "reluctant": "unwilling or hesitant",
    "fragile": "easily broken", "swift": "moving quickly",
    "ancient": "very old", "candid": "honest and direct",
    "adapt": "adjust to new conditions", "predict": "say what will happen",
}


def practice():
    questions = []
    for word in random.sample(list(WORDS), 5):
        choices = random.sample(sorted(WORDS.keys() - {word}), 3) + [word]
        random.shuffle(choices)
        questions.append(["Which word means “" + WORDS[word] + "”?", choices, choices.index(word)])
    return questions


def parse(data):
    result = []
    for item in data.get("quizlist", data.get("questions", [])):
        clue = item.get("quiz", item.get("question"))
        if isinstance(clue, list):
            clue = ", ".join(clue)
        options = item.get("option", item.get("options"))
        answer = item.get("correct", item.get("answer"))
        if not isinstance(clue, str) or not clue.strip() or len(clue) > 2500:
            continue
        if not isinstance(options, list) or not 2 <= len(options) <= 10:
            continue
        if not all(isinstance(x, str) and x.strip() and len(x) <= 80 for x in options):
            continue
        if len(set(options)) != len(options):
            continue
        if answer in options:
            index = options.index(answer)
        elif str(answer) in LEVELS and int(answer) <= len(options):
            index = int(answer) - 1
        else:
            continue
        result.append([clue, options, index])
    if not result:
        raise ValueError("No usable questions")
    return result[:10]


def fetch(area, level):
    body = urlencode({"area": area, "level": level}).encode()
    request = Request("https://api.twinword.com/api/quiz/type1/latest/", body,
                      {"Accept": "application/json", "Origin": "https://www.twinword.com"})
    with urlopen(request, timeout=8) as response:
        return parse(json.load(response))


def connect(path):
    db = sqlite3.connect(path)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS rounds(
            id INTEGER PRIMARY KEY, user INTEGER NOT NULL, title TEXT NOT NULL,
            questions TEXT NOT NULL, state TEXT DEFAULT 'active',
            started TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE UNIQUE INDEX IF NOT EXISTS current_round ON rounds(user) WHERE state='active';
        CREATE TABLE IF NOT EXISTS answers(
            round_id INTEGER REFERENCES rounds(id), position INTEGER, choice INTEGER,
            correct INTEGER, answered TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(round_id, position));
    """)
    return db


def buttons(items, width=2):
    return [items[i:i+width] for i in range(0, len(items), width)]


def menu():
    return "Choose a vocabulary test\n\n/words · Dictionary, thesaurus and rhymes\n/stats · Your progress\n/history · Recent attempts\n/quiz · Start or resume", buttons([(a.upper(), "area:"+a) for a in AREAS], 3) + [
        [("Practice · 5 questions", "practice")]]


def accuracy(right, total):
    return f"{right}/{total} ({right/total:.0%})" if total else "0/0"


def stats(db, user):
    states = dict(db.execute("SELECT state, count(*) FROM rounds WHERE user=? GROUP BY state",
                             (user,)))
    rows = db.execute("""
        SELECT r.title, count(*), sum(a.correct),
               sum(a.answered >= datetime('now', '-7 days')),
               sum(a.correct AND a.answered >= datetime('now', '-7 days'))
        FROM rounds r JOIN answers a ON r.id=a.round_id
        WHERE r.user=? GROUP BY r.title ORDER BY r.title
    """, (user,))
    total = right = recent = recent_right = 0
    tests, levels = {}, {}
    for title, count, score, week, week_score in rows:
        total += count
        right += score
        recent += week
        recent_right += week_score
        test, _, level = title.partition(" · Level ")
        for group, key in ((tests, test), (levels, level)):
            if key:
                hits, attempts = group.get(key, (0, 0))
                group[key] = hits + score, attempts + count

    lines = ["Your progress",
             f"{states.get('finished', 0)} completed · {states.get('active', 0)} active · "
             f"{states.get('cancelled', 0)} cancelled",
             "", f"All attempts · {accuracy(right, total)} correct"]
    if not total:
        return "\n".join(lines + ["Answer a question with /quiz to see your accuracy."]), []
    lines.extend([f"{total-right} incorrect",
                  "Last 7 days · " + (accuracy(recent_right, recent) if recent else "No answers"),
                  "", "By test"])
    lines.extend(f"{name} · {accuracy(*counts)}" for name, counts in tests.items())
    if levels:
        lines.extend(["", "By difficulty · tests only"])
        lines.extend(f"Level {n} · {accuracy(*levels[n])}" for n in LEVELS if n in levels)
    lines.extend(["", "/history · Recent attempts"])
    return "\n".join(lines), []


def history(db, user):
    query = """FROM rounds r LEFT JOIN answers a ON r.id=a.round_id WHERE r.user=?"""
    rows = db.execute("SELECT started,title,state,coalesce(sum(correct),0),count(choice) " +
                      query + " GROUP BY r.id ORDER BY r.id DESC LIMIT 10", (user,))
    return "\n".join(f"{date[:16]} UTC · {title} · {state} · {score}/{n} answered"
                     for date,title,state,score,n in rows) or "No attempts yet. Try /quiz", []


def handle(db, user, action):
    command, _, word = action.partition(" ")
    if command == "/words":
        return vocabulary.HELP, []
    if command in vocabulary.COMMANDS:
        return vocabulary.lookup(command, word.strip()), []
    if action == "/stats":
        return stats(db, user)
    if action == "/history":
        return history(db, user)
    row = db.execute("""SELECT id,title,questions FROM rounds
                        WHERE user=? AND state='active'""", (user,)).fetchone()
    if action == "/cancel":
        if row:
            db.execute("UPDATE rounds SET state='cancelled' WHERE id=?", (row[0],))
        return menu()
    feedback = ""
    if not row:
        parts = action.split(":")
        if len(parts) == 2 and parts[0] == "area" and parts[1] in AREAS:
            return parts[1].upper()+" · Choose difficulty", buttons(
                [(n, f"play:{parts[1]}:{n}") for n in LEVELS], 5)
        if action == "practice":
            title, questions = "Practice", practice()
        elif len(parts) == 3 and parts[0] == "play" and parts[1] in AREAS and parts[2] in LEVELS:
            title = f"{parts[1].upper()} · Level {parts[2]}"
            try:
                questions = fetch(*parts[1:])
            except (OSError, ValueError, TypeError, AttributeError, KeyError) as error:
                print("Twinword failed", type(error).__name__, flush=True)
                return "Couldn’t load this test. Retry or use the local practice set.", [
                    [("Retry", action), ("Practice", "practice")]]
        else:
            return menu()
        rid = db.execute("INSERT INTO rounds(user,title,questions) VALUES(?,?,?)",
                         (user, title, json.dumps(questions))).lastrowid
    else:
        rid, title, raw = row
        questions = json.loads(raw)
    pos, score = db.execute("SELECT count(*),coalesce(sum(correct),0) FROM answers WHERE round_id=?",
                            (rid,)).fetchone()
    clue, options, correct = questions[pos]
    prefix = f"answer:{rid}:{pos}:"
    if action in [prefix+str(i) for i in range(len(options))]:
        choice = int(action[len(prefix):])
        right = choice == correct
        db.execute("INSERT INTO answers(round_id,position,choice,correct) VALUES(?,?,?,?)",
                   (rid, pos, choice, right))
        score += right
        pos += 1
        feedback = "Correct!\n\n" if right else f"Correct answer · {options[correct]}\n\n"
        if pos == len(questions):
            db.execute("UPDATE rounds SET state='finished' WHERE id=?", (rid,))
            return feedback + f"{title}\nFinal score · {score}/{pos}", [[("New quiz", "menu")]]
        clue, options, correct = questions[pos]
    if title != "Practice":
        clue = f"Tap the word most closely related to all three clues.\n\n{clue}"
    return (feedback + f"{title} · {pos+1}/{len(questions)}\n\n{clue}\n\n/cancel to change test",
            buttons([(label, f"answer:{rid}:{pos}:{i}") for i,label in enumerate(options)], 1))


def setting(name):
    if os.getenv(name):
        return os.environ[name]
    if (ROOT / ".env").exists():
        for line in (ROOT / ".env").read_text().splitlines():
            key, _, value = line.partition("=")
            if key.strip() == name and value.strip():
                return value.strip().strip("'\"")
    return ""


def token():
    value = setting("BOT_TOKEN")
    if value:
        return value
    raise SystemExit("Set BOT_TOKEN in .env or the environment")


def main():
    base = "https://api.telegram.org/bot" + token() + "/"
    db = connect(ROOT / "quiz.sqlite3")

    def api(method, **payload):
        request = Request(base + method, json.dumps(payload).encode(),
                          {"Content-Type": "application/json"})
        with urlopen(request, timeout=40) as response:
            return json.load(response)["result"]

    offset = 0
    while True:
        try:
            updates = api("getUpdates", offset=offset, timeout=25,
                          allowed_updates=["message", "callback_query"])
        except (OSError, ValueError, KeyError) as error:
            print("Polling failed", type(error).__name__, getattr(error, "code", ""), flush=True)
            time.sleep(5)
            continue
        for update in updates:
            offset = update["update_id"] + 1
            callback = update.get("callback_query")
            msg = (callback or update).get("message", {})
            if msg.get("chat", {}).get("type") != "private":
                continue
            user = msg["chat"]["id"]
            if callback:
                try:
                    api("answerCallbackQuery", callback_query_id=callback["id"])
                except OSError:
                    pass
                action = callback.get("data", "")
            else:
                command, _, argument = msg.get("text", "").partition(" ")
                action = command.partition("@")[0].lower()
                if action in vocabulary.COMMANDS and argument:
                    action += " " + argument
                if not action.startswith("/"):
                    action = "/start"
            with db:
                message, rows = handle(db, user, action)
            keyboard = [[dict(text=t, callback_data=d) for t,d in row] for row in rows]
            payload = dict(chat_id=user, text=message, reply_markup={"inline_keyboard": keyboard})
            try:
                if callback:
                    api("editMessageText", message_id=msg["message_id"], **payload)
                else:
                    api("sendMessage", **payload)
            except (OSError, ValueError, KeyError) as error:
                print("Telegram reply failed", type(error).__name__, flush=True)


if __name__ == "__main__":
    main()
