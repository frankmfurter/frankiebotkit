import re

REPLACEMENTS = {
    "я": "ты",
    "мне": "тебе",
    "меня": "тебя",
    "мной": "тобой",
    "мы": "вы"
}
MATCH_STRING = r"\b(я|мне|меня|мной|мой|моего|моему|моим|моём|моем|моя|моей|мои|моих|моим|моими|" \
               r"мы|наш|нашего|нашему|нашим|нашем|наша|нашей|наше|наши|наших|нашим|нашими|нам|нами|нас)\b"
MATCH = re.compile(MATCH_STRING)


def replace_single_match(match_obj: re.Match):
    full_text = match_obj.group(0)
    if full_text in REPLACEMENTS:
        return REPLACEMENTS[full_text]

    new_text, num = re.subn('н', 'в', full_text, 1)
    if num:
        return new_text

    return re.sub('м', 'тв', new_text, 1)


def replace_pronouns(text):
    return MATCH.sub(replace_single_match, text)
