import learning
import storage
import vocabulary
from datetime import datetime
from threading import Thread, Lock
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
AREAS = {
    "overall": ("Mixed vocabulary", "A mix of school and exam vocabulary"),
    "es": ("Elementary school", "Basic everyday vocabulary"),
    "ms": ("Middle school", "Intermediate school vocabulary"),
    "hs": ("High school", "Advanced school vocabulary"),
    "ksat": ("KSAT · Korean college entry", "Korean college entrance exam vocabulary"),
    "sat": ("SAT · US college entry", "US college admissions vocabulary"),
    "gre": ("GRE · Graduate school", "Graduate Record Examinations"),
    "gmat": ("GMAT · Business school", "Graduate Management Admission Test"),
    "toeic": ("TOEIC · Workplace English", "Test of English for International Communication"),
    "toefl": ("TOEFL · Academic English", "Test of English as a Foreign Language"),
    "ielts": ("IELTS · Study and migration", "International English Language Testing System"),
    "teps": ("TEPS · English proficiency", "Test of English Proficiency by Seoul National University"),
}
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


def dashboard(db, user):
    total, right, saved, pending, active = db.execute("""
        SELECT count(*), coalesce(sum(a.correct),0),
            (SELECT count(*) FROM cards WHERE user=? AND saved=1),
            (SELECT count(*) FROM mistakes WHERE user=?),
            (SELECT id FROM rounds WHERE user=? AND state='active')
        FROM answers a JOIN rounds r ON r.id=a.round_id WHERE r.user=?
    """, (user, user, user, user)).fetchone()
    percent = f"{right/total:.0%}" if total else "—"
    text = (
        "👋 Welcome to Vocabulary Bot!\n\n"
        "Send any English word to look up its meaning, or choose an activity below.\n\n"
        f"📊 Accuracy · {percent}    ⭐ Saved · {saved}\n"
        f"🔄 Words to review · {pending}"
    )
    rows = [
        [("🎯 Resume quiz" if active else "🎯 Start quiz", "/quiz"), ("📖 Dictionary", "/words")],
        [("🌞 Today’s word", "/today"), ("⭐ Saved words", "/saved")],
        [("🔄 Revise mistakes", "/revise"), ("❌ My mistakes", "/mistakes")],
        [("📊 My stats", "/stats"), ("📜 Quiz history", "/history")],
        [("⚙️ Settings", "/settings"), ("❓ Help", "/help")],
    ]
    footer = [("Close menu", "close:dashboard")]
    if active:
        footer.insert(0, ("Cancel quiz", f"cancel:{active}"))
    return track_screen(db, user, "dashboard", text, rows + [footer])


def settings(db, user):
    row = db.execute("SELECT enabled FROM members WHERE user=?", (user,)).fetchone()
    enabled = not row or row[0]
    status = "On" if enabled else "Paused"
    toggle = ("Pause daily words", "notify:off") if enabled else ("Enable daily words", "notify:on")
    return (f"⚙️ Settings\n\nDaily word · {status}\n"
            "Delivery starts at 9 AM India time and waits while you’re busy. "
            "Use /today anytime, even when notifications are paused."), [[toggle]]


def course_menu():
    text = (
        "Choose your vocabulary quiz\n\n"
        "Pick a school level or an exam to practise its vocabulary. "
        "Next, choose a difficulty and match three clues to one word.\n\n"
        "Unsure where to start? Try Mixed vocabulary or take five short "
        "definition questions in Quick practice.\n\n"
        "Use /quiz to resume an unfinished attempt."
    )
    items = [(label, "area:" + code) for code, (label, _) in AREAS.items()]
    items.insert(1, ("⚡ Quick practice", "practice"))
    return text, buttons(items) + [[("Main menu", "home:menu"), ("Cancel", "close")]]


def active_controls(rid):
    return [("Resume quiz", "/quiz"), ("Cancel quiz", f"cancel:{rid}"), ("Back", "/start")]


def with_exit(message, rows):
    # Side tools and daily quizzes never cancel a separate active round.
    if any(data in ("close", "/today") or data.startswith("cancel:") for row in rows for _, data in row):
        return message, rows
    return message, rows + [[("Close", "close")]]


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
    if action.startswith("home:"):
        db.execute("DELETE FROM open_operations WHERE user=? AND scope=?",
                   (user, action.partition(":")[2]))
        action = "/start"
    if action == "/start":
        return dashboard(db, user)
    if action in ("/quiz", "/words", "/today", "/saved", "/revise", "/mistakes",
                  "/stats", "/history", "/settings", "/help") or action.startswith("cancel:"):
        db.execute("DELETE FROM open_operations WHERE user=? AND scope='dashboard'", (user,))
    if action in ("notify:on", "notify:off"):
        route(db, user, "/subscribe" if action == "notify:on" else "/stop")
        action = "/settings"
    if action == "close" or action.startswith("close:"):
        if action.startswith("close:"):
            db.execute("DELETE FROM open_operations WHERE user=? AND scope=?",
                       (user, action.partition(":")[2]))
        else:
            db.execute("DELETE FROM open_operations WHERE user=?", (user,))
        return "Closed. Use /start for the menu or /quiz to resume.", [[("Main menu", "/start")]]

    message, rows = with_exit(*route(db, user, action))
    if action in ("/subscribe", "/stop"):
        return message, scoped_close(rows, "/settings")
    if action == "/cancel":
        db.execute("DELETE FROM open_operations WHERE user=?", (user,))
    elif action.startswith("cancel:"):
        db.execute("DELETE FROM open_operations WHERE user=? AND scope='menu'", (user,))
    elif action == "/today" or action.startswith("daily:"):
        if action.startswith("daily:") and action.split(":")[-1].isdigit():
            db.execute("DELETE FROM open_operations WHERE user=? AND scope='daily'", (user,))
        else:
            return track_screen(db, user, "daily", message, rows)
    elif action.startswith("answer:") or any(
            d.startswith("cancel:") for row in rows for _, d in row):
        # The active round itself protects the quiz, including across restarts.
        db.execute("DELETE FROM open_operations WHERE user=? AND scope='menu'", (user,))
    elif any(d.startswith(("area:", "play:")) for row in rows for _, d in row):
        return track_screen(db, user, "menu", message, rows)
    else:
        command = action.partition(" ")[0]
        scope = "dictionary" if command.startswith("card:") or command == "/words" or command in vocabulary.COMMANDS else command
        return track_screen(db, user, scope, message, rows)
    return message, scoped_close(rows, "menu")


def scoped_close(rows, scope):
    result = []
    for row in rows:
        if row == [("Close", "close")]:
            result.append([("Back to menu", "home:"+scope), ("Cancel", "close:"+scope)])
        else:
            result.append([(label, "close:"+scope if data == "close" else data)
                           for label, data in row])
    return result


def track_screen(db, user, scope, message, rows):
    db.execute("INSERT OR IGNORE INTO open_operations(user,scope) VALUES(?,?)", (user,scope))
    return message, scoped_close(rows, scope)


def route(db, user, action):
    command, _, word = action.partition(" ")
    custom = None
    if action == "/settings":
        return settings(db, user)
    if action == "/help":
        return (
            "❓ How to use Vocabulary Bot\n\n"
            "Send a word like elegant to see its definition. Tap Save to keep it in /saved.\n\n"
            "/quiz · Choose a course and difficulty, or resume a quiz.\n"
            "/cancel · End your current quiz and keep submitted answers.\n"
            "/today · Read and practise today’s word.\n"
            "/mistakes · See missed words. Use /revise to retest them.\n"
            "/stats · Check accuracy. Use /history for recent attempts.\n"
            "/settings · Manage daily messages.\n"
            "/start · Return to your dashboard."
        ), []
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
    if action == "/cancel" or action.startswith("cancel:"):
        if row and action in ("/cancel", f"cancel:{row[0]}"):
            db.execute("UPDATE rounds SET state='cancelled' WHERE id=? AND user=? AND state='active'",
                       (row[0], user))
            text, rows = course_menu()
            return "Quiz cancelled. Your answers are saved.\n\n" + text, rows
        if row:
            return "That quiz already ended. Your current quiz is still active.", [active_controls(row[0])]
        return course_menu()
    if row and (custom or action in ("/revise", "menu")):
        return f"{row[1]} is in progress. Resume it or cancel to choose another test.", [active_controls(row[0])]
    feedback = ""
    if not row:
        parts = action.split(":")
        if len(parts) == 2 and parts[0] == "area" and parts[1] in AREAS:
            label, description = AREAS[parts[1]]
            text = f"{label}\n{description}\n\nChoose difficulty · 1 is easiest, 10 is hardest."
            levels = buttons([(n, f"play:{parts[1]}:{n}") for n in LEVELS], 5)
            return text, levels + [[("Back to tests", "menu"), ("Cancel", "close")]]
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
                    [("Retry", action), ("Practice", "practice")],
                    [("Back to tests", "menu"), ("Cancel", "close")]]
        else:
            return course_menu()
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
        right = int(choice == correct)
        db.execute("INSERT INTO answers(round_id,position,choice,correct) VALUES(?,?,?,?)",
                   (rid, pos, choice, right))
        score += right
        pos += 1
        feedback = "Correct!\n\n" if right else f"Incorrect. The answer was {options[correct]} · Review with /revise\n\n"
        if pos == len(questions):
            return feedback + f"{title}\nFinal score · {score}/{pos}", [[("New quiz", "menu")]]
        clue, options, correct = questions[pos]
    if title not in ("Practice", "Word quiz", "Revision"):
        clue = f"Tap the word most closely related to all three clues.\n\n{clue}"
    code = title.partition(" · ")[0].lower()
    display = title.replace(code.upper(), AREAS[code][0], 1) if code in AREAS else title
    rows = [[(label, f"answer:{rid}:{pos}:{i}")] for i,label in enumerate(options)]
    rows.append([("Cancel quiz", f"cancel:{rid}"), ("Main menu", "/start")])
    return feedback + f"{display} · {pos+1}/{len(questions)}\n\n{clue}", rows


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


# Serialize a user's replies with the last eligibility check and delivery.
# A fixed pool keeps lock storage bounded as membership grows.
DELIVERY_LOCKS = [Lock() for _ in range(256)]


def delivery_lock(user):
    return DELIVERY_LOCKS[user % len(DELIVERY_LOCKS)]


IDLE_RECIPIENTS = """
    SELECT m.user FROM members m WHERE m.enabled=1 AND m.sent<?
    AND NOT EXISTS (SELECT 1 FROM rounds r WHERE r.user=m.user AND r.state IN ('active','pending'))
    AND NOT EXISTS (SELECT 1 FROM open_operations o WHERE o.user=m.user)
    AND NOT EXISTS (SELECT 1 FROM rounds r WHERE r.user=m.user AND r.title='Daily ' || ?1)
"""


def announce(db, api, now):
    if now.hour < 9:
        return
    day = now.date().isoformat()
    members = db.execute(IDLE_RECIPIENTS + " ORDER BY m.user", (day,))
    for user, in members:
        message, rows = with_exit(*learning.today(db,user,"/today",day))
        rows = scoped_close(rows, "daily")
        keyboard = [[dict(text=t,callback_data=d) for t,d in row] for row in rows]
        with delivery_lock(user):
            if not db.execute(IDLE_RECIPIENTS + " AND m.user=?", (day,user)).fetchone():
                continue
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
            with delivery_lock(user):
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
                    message, rows = with_exit("Couldn’t load progress. Please retry.", [])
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
