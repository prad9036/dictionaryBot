import json
import random
from datetime import datetime
from zoneinfo import ZoneInfo
from urllib.parse import urlencode
from urllib.request import urlopen

import vocabulary

ZONE = ZoneInfo("Asia/Kolkata")
BANK = dict(line.split(" ", 1) for line in """resilient able to recover quickly from setbacks
meticulous very careful about small details
elated extremely happy
frugal careful to avoid wasting money
ambiguous open to more than one interpretation
diligent showing steady effort in work
tranquil calm and peaceful
abundant present in large quantities
obsolete no longer in use
empathy understanding another person's feelings
plausible seeming reasonable or believable
tenacious unwilling to give up
concise expressing much in few words
versatile able to perform many different tasks
novice someone new to a skill
subtle difficult to notice
fleeting lasting only a short time
genuine real and authentic
prudent showing good judgment about risks
serene peaceful and untroubled
vigilant alert to possible danger
impartial fair to all sides
tedious boring because of repetition
curious eager to learn
elusive difficult to catch or find
robust strong and sturdy
scarcity a shortage of something
reluctant hesitant or unwilling
lucid easy to understand
audacious willing to take bold risks
benevolent kind and generous""".splitlines())


def question(word, meaning):
    options = random.sample(sorted(BANK.keys() - {word.lower()}), 3) + [word]
    random.shuffle(options)
    return [f"Which word means “{meaning}”?", options, options.index(word)]


def daily_question(db, day):
    row = db.execute("SELECT question FROM daily WHERE day=?", (day,)).fetchone()
    if row:
        return json.loads(row[0])
    word = list(BANK)[datetime.fromisoformat(day).toordinal() % len(BANK)]
    meaning = BANK[word]
    try:
        entries = vocabulary.request_data("free", word)
        definition = entries[0]["meanings"][0]["definitions"][0]["definition"]
        if definition and word not in definition.lower() and len(definition) < 300:
            meaning = definition
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
        pass
    db.execute("INSERT OR IGNORE INTO daily VALUES(?,?)", (day, json.dumps(question(word, meaning))))
    return daily_question(db, day)


def today(db, user, action, day=None):
    day = day or datetime.now(ZONE).date().isoformat()
    title = "Daily " + day
    clue, options, correct = daily_question(db, day)
    word = options[correct]
    prefix = f"daily:{day}:"
    row = db.execute("""SELECT r.id,a.correct FROM rounds r LEFT JOIN answers a ON a.round_id=r.id
                        WHERE r.user=? AND r.title=?""", (user, title)).fetchone()
    if action.startswith("daily:") and not action.startswith(prefix):
        return "That quiz has ended. Use /today for the current word.", []
    if action == prefix+"quiz" and not row:
        choices = [[(w, prefix+str(i))] for i,w in enumerate(options)]
        return clue, choices + [[("Cancel daily quiz", "/today")]]
    if action in [prefix+str(i) for i in range(len(options))] and (not row or row[1] is None):
        db.execute("INSERT OR IGNORE INTO rounds(user,title,questions,state) VALUES(?,?,?,'pending')",
                   (user, title, json.dumps([[clue, options, correct]])))
        db.execute("""INSERT OR IGNORE INTO answers(round_id,position,choice,correct)
                      SELECT id,0,?,? FROM rounds WHERE user=? AND title=?""",
                   (action[-1], int(int(action[-1]) == correct), user, title))
        return today(db, user, "/today", day)
    meaning = clue.removeprefix("Which word means “").removesuffix("”?")
    text = f"🌞 Word of the day · {day}\n\n{word}\n{meaning}"
    rows = [[("Test my recall", prefix+"quiz")]]
    if row and row[1] is not None:
        text += "\n\n" + ("Correct!" if row[1] else "Missed · Review with /revise")
        rows = []
    return text + "\n/daily_stats · Results   /stop · Pause daily words", rows + [[("Explore word", "/define "+word)]]


def revision(db, user):
    rows = db.execute("""SELECT title,question FROM mistakes WHERE user=?
                         ORDER BY answered,word LIMIT 10""", (user,))
    questions = []
    for title, raw in rows:
        clue, choices, index = json.loads(raw)
        if title not in ("Practice", "Revision", "Word quiz") and not title.startswith("Daily "):
            clue = "Which word best matches these clues?\n" + clue
        answer = choices[index]
        random.shuffle(choices)
        questions.append([clue, choices, choices.index(answer)])
    return questions


def card(db, user, word):
    text = vocabulary.lookup("/define", word)
    if not text.startswith(word+"\n\n"):
        return text, []
    cid = db.execute("""INSERT INTO cards(user,word) VALUES(?,?)
                        ON CONFLICT(user,word) DO UPDATE SET word=excluded.word RETURNING id""",
                     (user,word)).fetchone()[0]
    labels = [("🔊 Pronounce","audio"), ("⭐ Save","save"), ("📚 Examples","examples"),
              ("🌐 Translate","translate"), ("Synonyms","synonyms"), ("Antonyms","antonyms"),
              ("🎯 Quiz me","quiz"), ("📜 Origin","origin")]
    items = [(label,f"card:{cid}:{op}") for label,op in labels]
    return "📖 "+text, [items[i:i+2] for i in range(0,len(items),2)]


def detail(db, user, action):
    _, cid, op = action.split(":")
    row = db.execute("SELECT word FROM cards WHERE id=? AND user=?", (cid,user)).fetchone()
    if not row:
        return "Please look up the word again.", []
    word = row[0]
    if op == "save":
        db.execute("UPDATE cards SET saved=1 WHERE id=?", (cid,))
        return f"⭐ Saved {word} to /saved", []
    if op == "open":
        return card(db,user,word)
    try:
        if op == "translate":
            query = urlencode({"q":word, "langpair":"en|hi"})
            with urlopen("https://api.mymemory.translated.net/get?"+query, timeout=5) as response:
                translated = json.load(response)["responseData"]["translatedText"]
            return f"{word} · Hindi\n{translated}", []
        if op in ("synonyms","antonyms"):
            text = vocabulary.lookup("/thesaurus",word)
            for group in text.split("\n\n"):
                if group.startswith(op.title()+"\n"):
                    return group, []
            return f"No {op} found for {word}.", []
        entries = vocabulary.request_data("free", word)
        definitions = [d for e in entries for m in e["meanings"] for d in m["definitions"]]
        if op == "quiz":
            meaning = next(d["definition"] for d in definitions if word.lower() not in d["definition"].lower())
            return [question(word, meaning[:500])]
        if op == "audio":
            audio = next(p["audio"] for e in entries for p in e.get("phonetics", [])
                         if (p.get("audio") or "").startswith(("https://","//")))
            return ("https:"+audio if audio.startswith("//") else audio), []
        if op == "examples":
            result = "\n".join("• "+d["example"] for d in definitions if d.get("example"))
        else:
            result = entries[0].get("origin")
        if result:
            return f"{word}\n{result[:3700]}", []
    except (OSError, ValueError, AttributeError, TypeError, KeyError, IndexError, StopIteration):
        pass
    return f"No {op} available for {word}.", []
