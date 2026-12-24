"""Category-specific word puzzles for shared English and Hindi inventory.

Puzzles are generated locally so a weak model batch cannot empty a pool.
Each card carries category, language, format, difficulty, prompt, and answer.
"""

from __future__ import annotations

import random
import re
from typing import Any

from app.modules.content.duplicates import token_similarity
from scripts.content_gen.catalog import Card

PUZZLE_FORMATS = (
    "anagrams",
    "missing_letters",
    "word_completion",
    "clues",
    "associations",
    "odd_one_out",
    "hidden_words",
    "riddles",
)

TOPIC_PUZZLE_CATEGORIES = (
    "bollywood",
    "cricket",
    "football",
    "kpop",
    "mythology",
    "indian-foods",
    "tv-serials",
    "general-knowledge",
)

# (answer, clue, association, group)
_BANKS: dict[str, dict[str, list[tuple[str, str, str, str]]]] = {
    "bollywood": {
        "en": [
            ("Sholay", "1975 film with Gabbar Singh", "Gabbar", "film"),
            ("Lagaan", "Aamir Khan tax revolt film", "Bhuvan", "film"),
            ("DDLJ", "Raj and Simran Europe trip film", "Simran", "film"),
            ("Jawan", "Shah Rukh Khan vigilante film", "Vikram", "film"),
            ("Devdas", "Classic tragic lover film", "Paro", "film"),
            ("Omkara", "Shakespeare Othello set in UP", "Othello", "film"),
            ("Barfi", "Ranbir Kapoor silent-hero film", "Ranbir", "film"),
            ("Queen", "Kangana solo honeymoon film", "Kangana", "film"),
            ("Dangal", "Aamir Khan wrestling daughters film", "wrestling", "film"),
            ("PK", "Aamir Khan alien satire film", "alien", "film"),
            ("Gabbar", "Sholay villain known for a cruel laugh", "Sholay", "character"),
            ("Mogambo", "Mr India villain with a famous line", "villain", "character"),
        ],
        "hi": [
            ("शोले", "गब्बर सिंह वाली १९७५ की फ़िल्म", "गब्बर", "film"),
            ("लगान", "आमिर खान की टैक्स वाली फ़िल्म", "भुवन", "film"),
            ("जवान", "शाहरुख़ खान की विजिलेंटे फ़िल्म", "विक्रम", "film"),
            ("देवदास", "पारो और चंद्रमुखी वाली फ़िल्म", "पारो", "film"),
            ("बर्फी", "रणबीर कपूर की खामोश नायक फ़िल्म", "रणबीर", "film"),
            ("क्वीन", "कंगना की अकेली हनीमून फ़िल्म", "कंगना", "film"),
            ("दंगल", "आमिर खान की कुश्ती वाली फ़िल्म", "कुश्ती", "film"),
            ("पीके", "आमिर खान की एलियन वाली फ़िल्म", "एलियन", "film"),
            ("गब्बर", "शोले का क्रूर हँसी वाला खलनायक", "शोले", "character"),
            ("मोगैम्बो", "मिस्टर इंडिया का मशहूर खलनायक", "खलनायक", "character"),
            ("सिमरन", "दिलवाले दुल्हनिया की नायिका", "राहुल", "character"),
            ("भुवन", "लगान के गाँव का नायक", "लगान", "character"),
        ],
    },
    "cricket": {
        "en": [
            ("Cover", "Off-side shot past point", "drive", "shot"),
            ("Sweep", "Shot played down on one knee", "knee", "shot"),
            ("Pull", "Shot against a short rising ball", "short", "shot"),
            ("Yorker", "Ball at the batsman's toes", "toe", "delivery"),
            ("Bouncer", "Short ball aimed above the chest", "short", "delivery"),
            ("Googly", "Leg-spin ball that turns the other way", "spin", "delivery"),
            ("Stumps", "Three wooden posts of a wicket", "bail", "kit"),
            ("Bail", "Small wooden piece on the stumps", "stumps", "kit"),
            ("Maiden", "Over with no runs conceded", "over", "scoring"),
            ("Duck", "Dismissal for zero runs", "zero", "scoring"),
            ("Ashes", "England versus Australia Test series", "urn", "series"),
            ("Slip", "Catching position behind the bat on off side", "catch", "field"),
        ],
        "hi": [
            ("कवर", "पॉइंट के पास वाला ऑफ़-साइड शॉट", "ड्राइव", "shot"),
            ("स्वीप", "एक घुटने पर बैठकर खेला गया शॉट", "घुटना", "shot"),
            ("पुल", "छोटी उछलती गेंद पर खेला गया शॉट", "छोटी", "shot"),
            ("यॉर्कर", "बल्लेबाज़ के पैरों पर गिरती गेंद", "पंजे", "delivery"),
            ("बाउंसर", "सीने से ऊपर जाती छोटी गेंद", "छोटी", "delivery"),
            ("गुगली", "दूसरी तरफ़ घूमने वाली लेग-स्पिन गेंद", "स्पिन", "delivery"),
            ("स्टंप", "विकेट की तीन लकड़ी की डंडियाँ", "बेल", "kit"),
            ("बेल", "स्टंप के ऊपर रखी छोटी लकड़ी", "स्टंप", "kit"),
            ("मेडन", "बिना रन वाला ओवर", "ओवर", "scoring"),
            ("डक", "शून्य रन पर आउट होना", "शून्य", "scoring"),
            ("स्लिप", "बल्ले के पीछे ऑफ़ साइड की कैच जगह", "कैच", "field"),
            ("छक्का", "बिना उछले बाउंड्री के पार", "बाउंड्री", "scoring"),
        ],
    },
    "football": {
        "en": [
            ("Offside", "Attacker beyond the last defender", "line", "rule"),
            ("Penalty", "Kick awarded for a foul in the box", "foul", "rule"),
            ("Corner", "Kick from the goal-line flag", "flag", "rule"),
            ("Nutmeg", "Ball played through an opponent's legs", "legs", "skill"),
            ("Header", "Shot or pass played with the head", "head", "skill"),
            ("Volley", "Strike of a ball before it bounces", "bounce", "skill"),
            ("Derby", "Match between local rival clubs", "rival", "match"),
            ("Keeper", "Player who guards the goal", "goal", "role"),
            ("Striker", "Forward whose main job is to score", "score", "role"),
            ("Cleats", "Studded football boots", "boots", "kit"),
            ("Clean", "Sheet with no goals conceded", "sheet", "result"),
            ("Draw", "Match that ends with equal goals", "equal", "result"),
        ],
        "hi": [
            ("ऑफसाइड", "आख़िरी डिफ़ेंडर से आगे खड़ा हमलावर", "लाइन", "rule"),
            ("पेनल्टी", "बॉक्स के अंदर फाउल पर मिलने वाला किक", "फाउल", "rule"),
            ("कॉर्नर", "गोल रेखा से मिलने वाला किक", "झंडा", "rule"),
            ("हेडर", "सिर से लगाया गया शॉट या पास", "सिर", "skill"),
            ("वॉली", "उछलने से पहले गेंद पर मारा शॉट", "उछाल", "skill"),
            ("डर्बी", "स्थानीय प्रतिद्वंद्वी क्लबों का मैच", "राइवल", "match"),
            ("कीपर", "गोल की रक्षा करने वाला खिलाड़ी", "गोल", "role"),
            ("स्ट्राइकर", "गोल करने वाला आगे का खिलाड़ी", "गोल", "role"),
            ("ड्रॉ", "बराबर गोल पर खत्म मैच", "बराबर", "result"),
            ("फाउल", "नियम तोड़ने वाला खेल", "नियम", "rule"),
            ("गोलकीपर", "गोल बचाने वाला खिलाड़ी", "जाल", "role"),
            ("पास", "साथी खिलाड़ी को दी गई गेंद", "साथी", "skill"),
        ],
    },
    "kpop": {
        "en": [
            ("Comeback", "New album or single release cycle", "album", "release"),
            ("Debut", "First official release of a group", "first", "release"),
            ("Bias", "Favourite member in a group", "stan", "fandom"),
            ("Maknae", "Youngest member of a group", "youngest", "role"),
            ("Leader", "Member who represents the group", "group", "role"),
            ("Lightstick", "Fan light used at concerts", "concert", "fandom"),
            ("Encore", "Extra stage after the main set", "stage", "show"),
            ("Fandom", "Organised fan community of a group", "fans", "fandom"),
            ("Chant", "Fan cheer shouted during a song", "cheer", "fandom"),
            ("Concept", "Visual and story theme of a release", "theme", "release"),
            ("Stage", "Live performance of a title track", "live", "show"),
            ("Idol", "Trained performer in a K-pop group", "group", "role"),
        ],
        "hi": [
            ("कमबैक", "नया एल्बम या सिंगल आने का दौर", "एल्बम", "release"),
            ("डेब्यू", "ग्रुप की पहली आधिकारिक रिलीज़", "पहली", "release"),
            ("बायस", "ग्रुप का सबसे पसंदीदा सदस्य", "फैन", "fandom"),
            ("मकने", "ग्रुप का सबसे छोटा सदस्य", "छोटा", "role"),
            ("लीडर", "ग्रुप का प्रतिनिधित्व करने वाला सदस्य", "ग्रुप", "role"),
            ("लाइटस्टिक", "कॉन्सर्ट में जलने वाली फैन लाइट", "कॉन्सर्ट", "fandom"),
            ("एनकोर", "मुख्य सेट के बाद अतिरिक्त स्टेज", "स्टेज", "show"),
            ("फैंडम", "किसी ग्रुप का संगठित फैन समूह", "फैंस", "fandom"),
            ("कॉन्सेप्ट", "रिलीज़ का विज़ुअल और कहानी थीम", "थीम", "release"),
            ("स्टेज", "टाइटल ट्रैक का लाइव प्रदर्शन", "लाइव", "show"),
            ("आइडल", "के-पॉप ग्रुप का प्रशिक्षित कलाकार", "ग्रुप", "role"),
            ("एल्बम", "गानों का पूरा संकलन", "गाने", "release"),
        ],
    },
    "mythology": {
        "en": [
            ("Ayodhya", "Rama's kingdom in the Ramayana", "Rama", "place"),
            ("Lanka", "Ravana's island kingdom", "Ravana", "place"),
            ("Kurukshetra", "Battlefield of the Mahabharata war", "war", "place"),
            ("Kishkindha", "Vanara kingdom allied with Rama", "Sugriva", "place"),
            ("Garuda", "Vishnu's eagle mount", "Vishnu", "being"),
            ("Hanuman", "Devoted vanara ally of Rama", "Rama", "being"),
            ("Gandiva", "Arjuna's bow", "Arjuna", "object"),
            ("Sudarshan", "Krishna's discus", "Krishna", "object"),
            ("Trishul", "Shiva's three-pointed weapon", "Shiva", "object"),
            ("Sita", "Rama's wife in the Ramayana", "Rama", "being"),
            ("Draupadi", "Wife of the Pandavas", "Pandava", "being"),
            ("Karna", "Warrior known for giving away armour", "armour", "being"),
        ],
        "hi": [
            ("अयोध्या", "रामायण में राम का राज्य", "राम", "place"),
            ("लंका", "रावण का द्वीप राज्य", "रावण", "place"),
            ("कुरुक्षेत्र", "महाभारत युद्ध का मैदान", "युद्ध", "place"),
            ("किष्किंधा", "राम से जुड़े वानरों का राज्य", "सुग्रीव", "place"),
            ("गरुड़", "विष्णु का वाहन पक्षी", "विष्णु", "being"),
            ("हनुमान", "राम के भक्त वानर सहयोगी", "राम", "being"),
            ("गांडीव", "अर्जुन का धनुष", "अर्जुन", "object"),
            ("सुदर्शन", "कृष्ण का चक्र", "कृष्ण", "object"),
            ("त्रिशूल", "शिव का तीन नोक वाला अस्त्र", "शिव", "object"),
            ("सीता", "रामायण में राम की पत्नी", "राम", "being"),
            ("द्रौपदी", "पांडवों की पत्नी", "पांडव", "being"),
            ("कर्ण", "कवच दान करने वाले योद्धा", "कवच", "being"),
        ],
    },
    "indian-foods": {
        "en": [
            ("Dosa", "Crisp fermented rice crepe", "sambar", "dish"),
            ("Idli", "Steamed fermented rice cake", "sambar", "dish"),
            ("Samosa", "Fried pastry with spiced filling", "chutney", "snack"),
            ("Pakora", "Fried gram-flour fritter", "chai", "snack"),
            ("Jeera", "Cumin seeds used in tadka", "tadka", "spice"),
            ("Haldi", "Turmeric used for colour and flavour", "spice", "spice"),
            ("Paneer", "Fresh Indian cottage cheese", "curry", "ingredient"),
            ("Ghee", "Clarified butter used in cooking", "butter", "ingredient"),
            ("Biryani", "Layered spiced rice and meat or veg", "rice", "dish"),
            ("Khichdi", "Comfort rice and lentil dish", "dal", "dish"),
            ("Jalebi", "Crisp orange syrup sweet", "syrup", "sweet"),
            ("Lassi", "Chilled yogurt drink", "yogurt", "drink"),
        ],
        "hi": [
            ("डोसा", "चावल और दाल का कुरकुरा पैनकेक", "सांभर", "dish"),
            ("इडली", "उबली हुई खमीरी चावल टिक्की", "सांभर", "dish"),
            ("समोसा", "मसालेदार भरावन वाली तली पपड़ी", "चटनी", "snack"),
            ("पकोड़ा", "बेसन का तला हुआ पकौड़ा", "चाय", "snack"),
            ("जीरा", "तड़के में पड़ने वाले बीज", "तड़का", "spice"),
            ("हल्दी", "रंग और स्वाद देने वाला मसाला", "मसाला", "spice"),
            ("पनीर", "ताज़ा भारतीय छेना", "सब्ज़ी", "ingredient"),
            ("घी", "खाना पकाने वाला साफ़ मक्खन", "मक्खन", "ingredient"),
            ("बिरयानी", "मसालेदार परतदार चावल", "चावल", "dish"),
            ("खिचड़ी", "चावल और दाल का हल्का भोजन", "दाल", "dish"),
            ("जलेबी", "चाशनी में डूबी कुरकुरी मिठाई", "चाशनी", "sweet"),
            ("लस्सी", "ठंडा दही वाला पेय", "दही", "drink"),
        ],
    },
    "tv-serials": {
        "en": [
            ("Anupama", "StarPlus serial about a homemaker", "Kapadia", "show"),
            ("Saathiya", "StarPlus serial about two sisters", "sister", "show"),
            ("Imlie", "StarPlus serial around a pickle maker", "pickle", "show"),
            ("Kyunki", "Classic saas-bahu serial of the 2000s", "Tulsi", "show"),
            ("Kasautii", "Classic serial about Prerna and Anurag", "Prerna", "show"),
            ("Uttaran", "Serial about Ichha and Tapasya", "Ichha", "show"),
            ("Tulsi", "Lead of the classic Virani family serial", "Virani", "character"),
            ("Parvati", "Lead of a long-running Colors serial", "Colors", "character"),
            ("Anjali", "Classic K serial lead from the 2000s", "lead", "character"),
            ("Prerna", "Kasautii heroine known for silent strength", "Anurag", "character"),
            ("Ichha", "Uttaran character raised across classes", "Tapasya", "character"),
            ("Sai", "Ghum Hai heroine paired with Virat", "Virat", "character"),
        ],
        "hi": [
            ("अनुपमा", "गृहिणी पर बनी स्टार प्लस सीरियल", "कापड़िया", "show"),
            ("साथिया", "दो बहनों वाली स्टार प्लस सीरियल", "बहन", "show"),
            ("इमली", "अचार बनाने वाली स्टार प्लस सीरियल", "अचार", "show"),
            ("क्योंकि", "२००० के दशक की सास-बहू सीरियल", "तुलसी", "show"),
            ("कसौटी", "प्रेरणा और अनुराग वाली क्लासिक सीरियल", "प्रेरणा", "show"),
            ("उतरन", "इच्छा और तपस्या वाली सीरियल", "इच्छा", "show"),
            ("तुलसी", "विराणी परिवार की क्लासिक नायिका", "विराणी", "character"),
            ("पार्वती", "कलर्स की लंबी सीरियल की नायिका", "नायिका", "character"),
            ("अंजलि", "२००० के दशक की जानी-मानी टीवी नायिका", "नायिका", "character"),
            ("प्रेरणा", "कसौटी की शांत ताकत वाली नायिका", "अनुराग", "character"),
            ("इच्छा", "उतरन की वर्ग बदलती नायिका", "तपस्या", "character"),
            ("साई", "घुम है किसी के प्यार में की नायिका", "विराट", "character"),
        ],
    },
    "general-knowledge": {
        "en": [
            ("Nile", "Long river flowing through Egypt", "Egypt", "geo"),
            ("Sahara", "Large hot desert in Africa", "desert", "geo"),
            ("Delhi", "Capital city of India", "India", "geo"),
            ("Pacific", "Largest ocean on Earth", "ocean", "geo"),
            ("Mars", "Planet known as the red planet", "planet", "science"),
            ("Venus", "Hottest planet in the solar system", "planet", "science"),
            ("Oxygen", "Gas humans need to breathe", "breathe", "science"),
            ("Lotus", "National flower of India", "flower", "gk"),
            ("Tiger", "National animal of India", "animal", "gk"),
            ("Peacock", "National bird of India", "bird", "gk"),
            ("Rupee", "Currency unit used in India", "money", "gk"),
            ("Hindi", "Official language of the Indian Union", "language", "gk"),
        ],
        "hi": [
            ("नील", "मिस्र से बहने वाली लंबी नदी", "मिस्र", "geo"),
            ("सहारा", "अफ़्रीका का बड़ा गर्म रेगिस्तान", "रेगिस्तान", "geo"),
            ("दिल्ली", "भारत की राजधानी", "भारत", "geo"),
            ("प्रशांत", "पृथ्वी का सबसे बड़ा महासागर", "महासागर", "geo"),
            ("मंगल", "लाल ग्रह के नाम से जाना जाता है", "ग्रह", "science"),
            ("शुक्र", "सौरमंडल का सबसे गर्म ग्रह", "ग्रह", "science"),
            ("ऑक्सीजन", "साँस लेने के लिए ज़रूरी गैस", "साँस", "science"),
            ("कमल", "भारत का राष्ट्रीय फूल", "फूल", "gk"),
            ("बाघ", "भारत का राष्ट्रीय पशु", "पशु", "gk"),
            ("मोर", "भारत का राष्ट्रीय पक्षी", "पक्षी", "gk"),
            ("रुपया", "भारत में चलने वाली मुद्रा", "मुद्रा", "gk"),
            ("हिंदी", "भारतीय संघ की राजभाषा", "भाषा", "gk"),
        ],
    },
}


_MARKS = re.compile(r"[\u0900-\u0903\u093a-\u094f\u0951-\u0957\u093c]")


def _letters(text: str) -> str:
    return "".join(ch for ch in text if ch.isalnum() or "\u0900" <= ch <= "\u097f")


def _clusters(text: str) -> list[str]:
    clusters: list[str] = []
    for ch in text:
        if clusters and _MARKS.fullmatch(ch):
            clusters[-1] += ch
        elif ch.isalnum() or "\u0900" <= ch <= "\u097f":
            clusters.append(ch)
    return clusters


def _scramble(answer: str, rng: random.Random) -> str:
    chars = _clusters(answer)
    if len(chars) < 2:
        return "".join(chars)
    original = "".join(chars)
    for _ in range(12):
        rng.shuffle(chars)
        scrambled = "".join(chars)
        if scrambled.lower() != original.lower():
            return scrambled
    return "".join(reversed(chars))


def _difficulty(answer: str) -> str:
    size = len(_letters(answer))
    if size <= 4:
        return "easy"
    if size <= 7:
        return "medium"
    return "hard"


def _hide(answer: str) -> str:
    chars = list(answer)
    visible = [
        i
        for i, ch in enumerate(chars)
        if (ch.isalnum() or "\u0900" <= ch <= "\u097f") and not _MARKS.fullmatch(ch)
    ]
    if len(visible) < 3:
        return answer
    chars[visible[len(visible) // 2]] = "_"
    return "".join(chars)


def _stem(answer: str) -> str:
    letters = _letters(answer)
    return letters[: max(2, len(letters) // 2)]


def _unique_labels(answer: str, distractors: list[str]) -> list[str]:
    labels = [answer]
    for item in distractors:
        if item and item not in labels:
            labels.append(item)
        if len(labels) == 4:
            break
    return labels


def _prompt(
    fmt: str,
    answer: str,
    clue: str,
    association: str,
    language: str,
    scrambled: str,
    hidden: str,
    blob: str,
    theme: str,
    labels: list[str],
) -> str:
    hi = language == "hi"
    topic = {
        "bollywood": "बॉलीवुड" if hi else "Bollywood",
        "cricket": "क्रिकेट" if hi else "Cricket",
        "football": "फुटबॉल" if hi else "Football",
        "kpop": "के-पॉप" if hi else "K-pop",
        "mythology": "माइथोलॉजी" if hi else "Mythology",
        "indian-foods": "भारतीय खाना" if hi else "Indian food",
        "tv-serials": "टीवी सीरियल" if hi else "TV serials",
        "general-knowledge": "सामान्य ज्ञान" if hi else "General knowledge",
        "word-puzzles": "शब्द पहेली" if hi else "Word puzzle",
    }.get(theme, theme)
    shown = ", ".join(labels[:4])
    if fmt == "anagrams":
        return (
            f"{topic} में {association} से जुड़े अक्षर जोड़कर शब्द बनाओ: {scrambled}"
            if hi
            else f"{topic} {association} unscramble: {scrambled}"
        )
    if fmt == "missing_letters":
        return (
            f"{topic} में {association} वाला शब्द, खाली जगह भरो: {hidden}"
            if hi
            else f"{topic} {association} complete the word: {hidden}"
        )
    if fmt == "word_completion":
        stem = _stem(answer)
        return (
            f"{topic} में {association} से शब्द पूरा करो: {stem}"
            if hi
            else f"{topic} {association} finish the word: {stem}"
        )
    if fmt == "clues":
        return f"{topic} संकेत: {clue}" if hi else f"{topic} clue: {clue}"
    if fmt == "associations":
        return (
            f"{topic} में {association} से जुड़ा शब्द चुनो।"
            if hi
            else f"{topic}: pick the word linked to {association}."
        )
    if fmt == "odd_one_out":
        return (
            f"{topic} अलग समूह: {shown}"
            if hi
            else f"{topic} different group: {shown}"
        )
    if fmt == "hidden_words":
        return f"{topic} छिपा शब्द ढूँढो: {blob}" if hi else f"{topic} find the hidden word: {blob}"
    return (
        f"{topic} पहेली: मैं {association} से जुड़ा हूँ। मैं कौन हूँ?"
        if hi
        else f"{topic} riddle: I belong with {association}. What am I?"
    )


def puzzle_card(
    category: str,
    language: str,
    fmt: str,
    entry: tuple[str, str, str, str],
    bank: list[tuple[str, str, str, str]],
    rng: random.Random,
) -> Card | None:
    answer, clue, association, group = entry
    others = [row for row in bank if row[0] != answer]
    same = [row[0] for row in others if row[3] == group]
    different = [row for row in others if row[3] != group]
    marked = answer
    if fmt == "odd_one_out":
        if len(same) < 2 or not different:
            return None
        marked = different[0][0]
        labels = _unique_labels(marked, [answer, *same[:2]])
    else:
        labels = _unique_labels(answer, [row[0] for row in others])
    if len(labels) < 4:
        return None
    scrambled = _scramble(marked if fmt != "odd_one_out" else answer, rng)
    hidden = _hide(answer)
    blob = f"{association}·{answer}"
    if fmt == "hidden_words":
        lowered_blob = blob.lower()
        if any(label.lower() in lowered_blob for label in labels if label != answer):
            return None
    theme = category if category != "word-puzzles" else next(
        (slug for slug, rows in _BANKS.items() if any(row[0] == answer for row in rows[language])),
        "word-puzzles",
    )
    prompt = _prompt(fmt, answer, clue, association, language, scrambled, hidden, blob, theme, labels)
    if len(prompt) > 90 or len(prompt.split()) > 20:
        return None
    difficulty = _difficulty(marked)
    options = [{"label": label, "isCorrect": label == marked} for label in labels]
    rng.shuffle(options)
    if sum(1 for opt in options if opt["isCorrect"]) != 1:
        return None
    card = Card(
        type="pulse",
        category_slug=category,
        format="quiz",
        question_type=fmt if fmt in PUZZLE_FORMATS else "anagrams",
        prompt=prompt,
        options=options,
        scoring_mode="correct_option",
        tags=["quiz", "word-puzzle", f"difficulty:{difficulty}"],
        concept_key=f"word-puzzle:{category}:{language}:{fmt}:{marked}",
        topic_name=f"{category} word puzzle",
        content_class="evergreen",
    )
    card.quality_score = 0.92
    return card


def category_word_puzzles(
    category: str,
    language: str,
    need: int,
    *,
    avoid_prompts: list[str] | None = None,
    seed: int | None = None,
) -> list[Card]:
    """Build up to `need` original puzzles for one category and language."""
    lang = "hi" if language == "hi" else "en"
    theme = category if category in _BANKS else None
    themes = [theme] if theme else list(TOPIC_PUZZLE_CATEGORIES)
    avoid = {str(prompt).strip().lower() for prompt in (avoid_prompts or []) if str(prompt).strip()}
    rng = random.Random(seed if seed is not None else f"{category}:{lang}:{need}")
    cards: list[Card] = []
    formats = list(PUZZLE_FORMATS)
    rng.shuffle(formats)
    attempts = 0
    limit = max(need * 16, 24)
    while len(cards) < need and attempts < limit:
        attempts += 1
        slug = themes[attempts % len(themes)]
        bank = list(_BANKS[slug][lang])
        rng.shuffle(bank)
        fmt = formats[attempts % len(formats)]
        entry = bank[attempts % len(bank)]
        if fmt in {"missing_letters", "anagrams", "word_completion"} and (" " in entry[0] or len(_clusters(entry[0])) < 3):
            continue
        publish_slug = "word-puzzles" if category == "word-puzzles" else category
        card = puzzle_card(publish_slug, lang, fmt, entry, bank, rng)
        if card is None:
            continue
        if category == "word-puzzles":
            card.topic_name = f"{slug} word puzzle"
            card.tags = [*card.tags, f"theme:{slug}"]
            card.concept_key = f"word-puzzle:word-puzzles:{lang}:{fmt}:{slug}:{card.concept_key}"
        if card.prompt.lower() in avoid:
            continue
        if any(card.prompt.lower() == existing.prompt.lower() for existing in cards):
            continue
        if any(token_similarity(card.prompt, existing.prompt) >= 0.55 for existing in cards):
            continue
        if any(token_similarity(card.prompt, previous) >= 0.55 for previous in avoid):
            continue
        cards.append(card)
    return cards


def puzzle_metadata(card: Card, language: str) -> dict[str, Any]:
    answer = next((str(opt.get("label") or "") for opt in card.options if opt.get("isCorrect")), "")
    difficulty = next((tag.split(":", 1)[1] for tag in card.tags if tag.startswith("difficulty:")), "medium")
    theme = next((tag.split(":", 1)[1] for tag in card.tags if tag.startswith("theme:")), card.category_slug)
    return {
        "category": card.category_slug,
        "theme": theme,
        "language": "hi" if language == "hi" else "en",
        "format": card.question_type,
        "difficulty": difficulty,
        "prompt": card.prompt,
        "answer": answer,
    }


def looks_like_word_puzzle(prompt: str, content_type: str | None = None, tags: list[str] | None = None) -> bool:
    if (content_type or "") in PUZZLE_FORMATS:
        return True
    if set(tags or []) & {"word-puzzle"}:
        return True
    return bool(
        re.search(
            r"(?i)unscramble|complete the word|finish the word|odd one out|different group|"
            r"hidden word|riddle:|clue:|linked to|अक्षर जोड़कर|खाली जगह|शब्द पूरा|"
            r"पहेली:|संकेत:|छिपा शब्द|अलग समूह|जुड़ा शब्द",
            prompt or "",
        )
    )
