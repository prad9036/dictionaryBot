import learning
import storage
import vocabulary
from datetime import datetime
from threading import Thread
from urllib.error import HTTPError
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
    return storage.initialize(sqlite3.connect(path))


def database():
    config = [setting(key) for key in ("CF_ACCOUNT_ID", "CF_DATABASE_ID", "CF_API_TOKEN")]
    if not all(config):
        raise SystemExit("Set CF_ACCOUNT_ID, CF_DATABASE_ID and CF_API_TOKEN")
    db = storage.initialize(storage.D1(*config))
    storage.migrate(db, ROOT / "quiz.sqlite3")
    return db


def buttons(items, width=2):
    return [items[i:i+width] for i in range(0, len(items), width)]


def menu():
    return "Send a word to look it up or choose a test.\n/today · Daily word   /revise · Review mistakes\n/mistakes · Missed words   /saved · Saved words\n\n/words · Dictionary, thesaurus and rhymes\n/stats · Your progress\n/history · Recent attempts\n/quiz · Start or resume", buttons([(a.upper(), "area:"+a) for a in AREAS], 3) + [
        [("Practice · 5 questions", "practice")]]


def accuracy(right, total):
    return f"{right}/{total} ({right/total:.0%})" if total else "0/0"


def stats(db, user):
    states = dict(db.execute("SELECT state, count(*) FROM rounds WHERE user=? GROUP BY state",
                             (user,)))
    rows = db.execute("""
        SELECT CASE WHEN r.title LIKE 'Daily %' THEN 'Daily' ELSE r.title END, count(*), sum(a.correct),
               sum(a.answered >= datetime('now', '-7 days')),
               sum(a.correct AND a.answered >= datetime('now', '-7 days'))
        FROM rounds r JOIN answers a ON r.id=a.round_id
        WHERE r.user=? GROUP BY 1 ORDER BY 1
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
    custom = None
    if action in ("/stop", "/subscribe"):
        enabled = int(action == "/subscribe")
        db.execute("""INSERT INTO members(user,enabled) VALUES(?,?)
                      ON CONFLICT(user) DO UPDATE SET enabled=excluded.enabled""", (user,enabled))
        return ("Daily words enabled." if enabled else "Daily words paused. Use /subscribe to resume."), []
    if action == "/today" or action.startswith("daily:"):
        return learning.today(db,user,action)
    if action == "/daily_stats":
        day = datetime.now(learning.ZONE).date().isoformat()
        total, right = db.execute("""SELECT count(*),coalesce(sum(correct),0) FROM answers a
            JOIN rounds r ON a.round_id=r.id WHERE r.title=?""", ("Daily "+day,)).fetchone()
        return f"Daily quiz · {day}\n{total} participants · {accuracy(right,total)} correct", []
    if action == "/saved":
        items = [(w,f"card:{cid}:open") for cid,w in db.execute(
            "SELECT id,word FROM cards WHERE user=? AND saved=1 ORDER BY id DESC LIMIT 50", (user,))]
        return ("Saved words" if items else "Tap Save on a dictionary entry."), buttons(items)
    if action == "/mistakes":
        words = [w for w, in db.execute("SELECT word FROM mistakes WHERE user=? ORDER BY answered", (user,))]
        return ("To review · /revise\n"+", ".join(words)[:3500] if words else "No mistakes to review."), []
    if action.startswith("card:"):
        custom = learning.detail(db,user,action)
        if isinstance(custom, tuple):
            return custom
    if command in ("/define","/dictionary") and word.strip():
        return learning.card(db,user,word.strip())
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
    if row and (custom or action == "/revise"):
        return "Finish your quiz with /quiz or use /cancel first.", []
    feedback = ""
    if not row:
        parts = action.split(":")
        if len(parts) == 2 and parts[0] == "area" and parts[1] in AREAS:
            return parts[1].upper()+" · Choose difficulty", buttons(
                [(n, f"play:{parts[1]}:{n}") for n in LEVELS], 5)
        if action == "/revise":
            title, questions = "Revision", learning.revision(db,user)
            if not questions:
                return "No mistakes to review.", []
        elif custom:
            title, questions = "Word quiz", custom
        elif action == "practice":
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
        rid = db.execute("INSERT INTO rounds(user,title,questions) VALUES(?,?,?) RETURNING id",
                         (user, title, json.dumps(questions))).fetchone()[0]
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
        feedback = "Correct!\n\n" if right else f"Correct answer · {options[correct]} · Review with /revise\n\n"
        if pos == len(questions):
            return feedback + f"{title}\nFinal score · {score}/{pos}", [[("New quiz", "menu")]]
        clue, options, correct = questions[pos]
    if title not in ("Practice", "Word quiz", "Revision"):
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


def parse_message(text):
    text = text.strip()
    if not text:
        return "/start"
    if not text.startswith("/"):
        return "/define " + text
    command, _, argument = text.partition(" ")
    command = command.partition("@")[0].lower()
    return command+" "+argument if command in vocabulary.COMMANDS and argument else command


def announce(db, api, now):
    if now.hour < 9:
        return
    day = now.date().isoformat()
    members = db.execute("SELECT user FROM members WHERE enabled=1 AND sent<? ORDER BY user", (day,))
    for user, in members:
        message, rows = learning.today(db,user,"/today",day)
        keyboard = [[dict(text=t,callback_data=d) for t,d in row] for row in rows]
        try:
            api("sendMessage", chat_id=user, text=message, reply_markup={"inline_keyboard":keyboard})
        except HTTPError as error:
            if error.code == 403:
                db.execute("UPDATE members SET enabled=0 WHERE user=?", (user,))
            if error.code == 429:
                break
            continue
        except OSError:
            continue
        db.execute("UPDATE members SET sent=? WHERE user=?", (day,user))
        time.sleep(0.05)


def scheduler(db, api):
    while True:
        try:
            announce(db, api, datetime.now(learning.ZONE))
        except Exception as error:
            print("Daily delivery failed", type(error).__name__, flush=True)
        time.sleep(60)


def main():
    base = "https://api.telegram.org/bot" + token() + "/"
    try:
        db = database()
    except OSError as error:
        raise SystemExit(f"Cloudflare D1 initialization failed ({type(error).__name__}). Check network and D1 credentials.") from None

    def api(method, **payload):
        request = Request(base + method, json.dumps(payload).encode(),
                          {"Content-Type": "application/json"})
        with urlopen(request, timeout=40) as response:
            return json.load(response)["result"]

    Thread(target=scheduler, args=(db,api), daemon=True).start()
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
                action = parse_message(msg.get("text", ""))
            try:
                db.execute("INSERT OR IGNORE INTO members(user) VALUES(?)", (user,))
                message, rows = handle(db, user, action)
            except (OSError, ValueError, KeyError, RuntimeError, TypeError) as error:
                print("Request failed", type(error).__name__, flush=True)
                message, rows = "Couldn’t load progress. Please retry.", []
            keyboard = [[dict(text=t, callback_data=d) for t,d in row] for row in rows]
            payload = dict(chat_id=user, text=message, reply_markup={"inline_keyboard": keyboard})
            try:
                if callback and action.endswith(":audio") and message.startswith("https://"):
                    try:
                        api("sendAudio", chat_id=user, audio=message)
                    except HTTPError:
                        api("sendMessage", chat_id=user, text="Listen · "+message)
                elif callback and not action.startswith(("card:", "/define ")):
                    api("editMessageText", message_id=msg["message_id"], **payload)
                else:
                    api("sendMessage", **payload)
            except (OSError, ValueError, KeyError) as error:
                print("Telegram reply failed", type(error).__name__, flush=True)


if __name__ == "__main__":
    main()
