import json
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

COMMANDS = {"/define": "dictionary", "/dictionary": "dictionary",
            "/thesaurus": "thesaurus", "/rhyme": "rhyme", "/rhymes": "rhyme"}
HELP = ("Word tools\n\n/define hello · Meanings and pronunciation\n"
        "/thesaurus elegant · Synonyms and antonyms\n/rhyme time · Rhyming words\n\n"
        "Replace the example with your word. Use /quiz to start or resume.")


def request_data(source, word):
    if source == "free":
        request = Request("https://api.dictionaryapi.dev/api/v2/entries/en/" + quote(word, safe=""))
    elif source == "datamuse":
        query = urlencode({"rel_rhy": word, "max": 60})
        request = Request("https://api.datamuse.com/words?" + query)
    else:
        url = "https://api.api-ninjas.com/v1/" + source + "?" + urlencode({"word": word})
        request = Request(url, headers={
            "Referer": "https://api-ninjas.com/",
            "Origin": "https://api-ninjas.com",
            "Accept": "*/*",
            "Accept-Language": "en-US,en;q=0.9",
            "User-Agent": "QuizBot/1.0",
        })
    with urlopen(request, timeout=5) as response:
        data = json.load(response)
    if source == "datamuse":
        return [item["word"] for item in data]
    return data


def unique(words):
    return ", ".join(dict.fromkeys(w.strip() for w in words if isinstance(w, str) and w.strip()))


def format_result(data, kind):
    if kind == "rhyme":
        return unique(data) if isinstance(data, list) else ""
    if isinstance(data, dict) and kind == "dictionary":
        return data.get("definition", "") if data.get("valid") else ""
    if isinstance(data, list):
        if not data:
            return ""
        meanings = [m for entry in data for m in entry.get("meanings", [])]
        if kind == "dictionary":
            entry = data[0]
            sounds = entry.get("phonetics", [])
            ipa = unique([entry.get("phonetic")] + [s.get("text") for s in sounds])
            audio = next((s["audio"] for s in sounds if s.get("audio")), "")
            if audio.startswith("//"):
                audio = "https:" + audio
            lines = [ipa] if ipa else []
            if audio.startswith("https://"):
                lines.append("Listen · " + audio)
            if entry.get("origin"):
                lines.append("Origin · " + entry["origin"])
            definitions = []
            for meaning in meanings:
                for item in meaning.get("definitions", [])[:2]:
                    if item.get("definition"):
                        line = meaning.get("partOfSpeech", "") + " · " + item["definition"]
                        if item.get("example"):
                            line += '\n“' + item["example"] + '”'
                        definitions.append(line)
            return "\n\n".join(lines + definitions) if definitions else ""
        groups = meanings + [d for m in meanings for d in m.get("definitions", [])]
    else:
        groups = [data]
    lines = []
    for field in ("synonyms", "antonyms"):
        words = unique(w for group in groups for w in group.get(field, []))
        if words:
            lines.append(field.title() + "\n" + words[:1600])
    return "\n\n".join(lines)


def lookup(command, word):
    if not word:
        return HELP
    if len(word) > 80 or not any(c.isalpha() for c in word) or any(
            not c.isalpha() and c not in " -'’" for c in word):
        return "Enter a word or short phrase, for example /define hello"
    kind = COMMANDS[command]
    sources = {
        "dictionary": ("free", "dictionary"),
        "thesaurus": ("thesaurus", "free"),
        "rhyme": ("rhyme", "datamuse"),
    }[kind]
    failed = False
    for source in sources:
        try:
            data = request_data(source, word)
            if kind == "dictionary" and isinstance(data, dict) and data.get("valid") is False:
                return f"“{word}” isn’t listed in this dictionary."
            result = format_result(data, kind)
            if result:
                return f"{word}\n\n{result[:3800]}" + ("…" if len(result) > 3800 else "")
        except HTTPError as error:
            failed |= error.code != 404
        except (OSError, ValueError, AttributeError, TypeError, KeyError):
            failed = True
    return "Lookup unavailable. Please try again later." if failed else f"No results for “{word}”."
