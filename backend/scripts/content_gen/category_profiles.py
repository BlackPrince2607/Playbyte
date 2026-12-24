"""Category-specific generation guidance for the English and Hindi agents.

Each of the 13 interest categories has its own instructions, topic boundaries,
topic clusters, formats, quality standards, strong and weak examples, and
repetition controls. Hindi guidance asks for original Hindi writing.
"""

from __future__ import annotations

from typing import Any

PROFILES: dict[str, dict[str, Any]] = {
    "bollywood": {
        "instructions": "Write about Hindi cinema: films, performances, songs, dialogues with a confirmed source, awards with the year and category, and current releases.",
        "boundaries": "Hindi cinema and its music. No generic lifestyle or playlist questions.",
        "clusters": ["iconic performances", "songs and singers", "confirmed dialogues", "awards by year", "directors", "new releases and trailers", "box-office comparisons with a stated measure"],
        "formats": ["trivia", "quiz", "poll", "this_or_that"],
        "standards": "Name the film, song, award, and year whenever the answer depends on them. Dialogue questions need a dialogue that is documented for that film.",
        "strong": ["Who sang 'Tum Hi Ho' from 'Aashiqui 2'?", "Which 1990s film would you rewatch on a rainy Sunday: DDLJ or Kuch Kuch Hota Hai?"],
        "weak": ["A film you leave the house to see on a large shared screen is a…", "किस गाने ने फ़िल्मफेयर अवार्ड जीता था?", "Bookings opened on which day?"],
        "diversity": "Use at most one card per film or actor in a batch. Rotate decades and regional Hindi-film audiences.",
        "hindi": "हिंदी में बॉलीवुड के गानों, किरदारों और यादों पर अपने सवाल लिखें। अंग्रेज़ी कार्ड का अनुवाद न करें।",
    },
    "mythology": {
        "instructions": "Use well-known episodes and characters from the Ramayana, Mahabharata, Puranas, and regional traditions.",
        "boundaries": "Indian mythology and epics, treated respectfully. Regional versions may differ; say which telling is meant.",
        "clusters": ["Ramayana episodes", "Mahabharata characters", "deities and symbols", "regional traditions", "festivals linked to myths", "ethical dilemmas from the epics"],
        "formats": ["trivia", "quiz", "poll"],
        "standards": "Ask about events and relationships that the texts agree on. Avoid asking for one 'main lesson' of an epic. Prefer knowable trivia and quizzes over moral opinion polls.",
        "strong": ["Which festival is linked to Rama's return to Ayodhya?", "Whose vehicle is Nandi in Shaiva tradition?"],
        "weak": ["What is the main lesson from the story of the Mahabharata?", "Which character is known for his unwavering dedication to his friend?", "Did Sita make the right choice in testing Ram's love?", "Did Ram do the right thing by exiling Sita?"],
        "diversity": "Balance Ramayana and Mahabharata. Include deities, festivals, and regional tellings. Most cards must be trivia or quiz. Opinion polls are a minority. Do not repeat retired Lanka, Gita, Draupadi, Karna, Sita-trial, or Sita-exile questions.",
        "hindi": "पौराणिक प्रसंगों पर सहज हिंदी में मौलिक प्रश्न बनाएं।",
    },
    "tv-serials": {
        "instructions": "Cover Indian television serials: cast, characters, launch years, memorable storylines, and debates about plot turns.",
        "boundaries": "Indian TV serials. Dialogues only when the serial is documented as their source; advertising lines do not belong to serials.",
        "clusters": ["cast and characters", "premiere years", "family-drama debates", "comedy serials", "nostalgic shows", "current storylines"],
        "formats": ["trivia", "quiz", "poll"],
        "standards": "Identify the serial and character precisely. Generic lines such as 'मैं तुम्हारे बिना नहीं रह सकता' cannot identify one serial.",
        "strong": ["Who played the character of 'Anupamaa' in the serial?", "What year did 'Kumkum Bhagya' first air?"],
        "weak": ["In which serial would you hear the dialogue 'Aaj kuch toofani karte hai'?", "कौन से सीरियल में ये डायलॉग है, 'मैं तुम्हारे बिना नहीं रह सकता'?", "Which show featured the character 'Karan Singh Grover'?"],
        "diversity": "Rotate serials and channels. Avoid repeating the same show in consecutive cards.",
        "hindi": "टीवी सीरियलों पर बोलचाल की हिंदी में नए सवाल लिखें।",
    },
    "cricket": {
        "instructions": "Use cricket rules, records, tournaments, and specific matches with the teams and date identified.",
        "boundaries": "Cricket only.",
        "clusters": ["rules", "records", "World Cups", "IPL", "specific matches", "selection debates", "women's cricket"],
        "formats": ["trivia", "quiz", "poll"],
        "standards": "Match questions must name both teams and the match. Check every statistic against the scorecard for that match.",
        "strong": ["What is the maximum number of overs a bowler can bowl in a T20 match?", "Who would you pick for the last over: Bumrah or Shami?"],
        "weak": ["भारत ने किस देश को हराया?", "इस मैच में सबसे ज्यादा रन किसने बनाए?"],
        "diversity": "Rotate players and formats. Include domestic and women's cricket.",
        "hindi": "क्रिकेट पर हिंदी दर्शकों की भाषा में मौलिक सवाल लिखें। मैच का नाम और तारीख साफ लिखें।",
    },
    "indian-foods": {
        "instructions": "Explore dishes, ingredients, regional cuisines, cooking methods, and food choices with a specific situation.",
        "boundaries": "Indian food and regional cuisines.",
        "clusters": ["regional dishes", "ingredients", "street food", "festival food", "spice history", "food dilemmas"],
        "formats": ["trivia", "quiz", "poll", "this_or_that"],
        "standards": "Origin questions need a generally accepted origin. Avoid subjective titles such as 'king of curries'.",
        "strong": ["Where did the Dhokla originate from?", "Midnight craving hits. Street food or Maggi at home?"],
        "weak": ["Which dish is known as the 'King of Indian curries'?", "Which dish is traditionally served at weddings in India?"],
        "diversity": "Cover cuisines from north, south, east, west, and northeast India.",
        "hindi": "अलग-अलग राज्यों के खाने पर स्वाभाविक हिंदी में सवाल बनाएं।",
    },
    "football": {
        "instructions": "Cover football rules, competitions, clubs, players, records, and match debates.",
        "boundaries": "Association football only.",
        "clusters": ["rules", "World Cup", "club competitions", "Indian football", "records", "tactical debates"],
        "formats": ["trivia", "quiz", "poll"],
        "standards": "Records must state the competition. Distinguish Premier League titles from all English top-flight titles.",
        "strong": ["Who is the all-time top scorer in the UEFA Champions League?", "In what year was the first FIFA World Cup held?"],
        "weak": ["फुटबॉल में सबसे तेज़ गोल कौन सा है?", "A sport uses a round ball and a goal, and outfield players may not handle the ball. Which sport is it?"],
        "diversity": "Mix international, club, and Indian football.",
        "hindi": "फुटबॉल के नियमों और रिकॉर्ड पर साफ हिंदी में मौलिक प्रश्न लिखें।",
    },
    "general-knowledge": {
        "instructions": "Ask surprising, checkable facts about science, geography, history, India, and the world.",
        "boundaries": "General knowledge. Lifestyle and personality questions belong elsewhere.",
        "clusters": ["science", "geography", "Indian history", "world history", "national symbols", "inventions", "nature"],
        "formats": ["trivia", "quiz"],
        "standards": "Each answer must be supported by a reliable reference. Avoid popularity claims.",
        "strong": ["Which planet is less dense than water?", "भारत का राष्ट्रीय फूल कौन सा है?"],
        "weak": ["What is the most popular home remedy for cold in India?"],
        "diversity": "Rotate subjects so one batch does not repeat national symbols.",
        "hindi": "सामान्य ज्ञान के रोचक तथ्य सरल हिंदी में पूछें।",
    },
    "kpop": {
        "instructions": "Mix hypothetical fan polls, preferences, this-or-that questions, creative scenarios, and evergreen K-pop knowledge.",
        "boundaries": "K-pop music and its fandom.",
        "clusters": ["discographies", "fandom names", "debuts", "comebacks", "fan culture", "award shows"],
        "formats": ["trivia", "quiz", "poll"],
        "standards": "Avoid ranking idols by talent. Member counts change, so give a date for such questions.",
        "strong": ["Which fandom name belongs to SEVENTEEN?", "What does a lightstick usually signal at a K-pop concert?"],
        "weak": ["Which K-pop idol is known for his powerful dance skills: Taeyang or Yunho?", "Which member of EXO is known for his powerful vocals?"],
        "diversity": "Rotate groups, generations, debuts, fandom names, and concert culture. Do not keep rewriting cute-versus-dark concept polls.",
        "hindi": "के-पॉप पर हिंदी में अपने शब्दों में सवाल लिखें।",
    },
    "boys-girls": {
        "instructions": "Write playful, balanced polls about everyday situations, friendships, and habits.",
        "boundaries": "Opinion polls about relatable daily life. Never present stereotypes as facts.",
        "clusters": ["group chats", "weekend plans", "friendship habits", "travel choices", "festive plans", "daily dilemmas"],
        "formats": ["poll", "this_or_that"],
        "standards": "Give a concrete situation and balanced choices.",
        "strong": ["Your phone battery is at 1%. What is your first move?", "Who is more likely to reread an old chat?"],
        "weak": ["Who is your favourite actor?", "Which do you prefer?"],
        "diversity": "Vary situations and avoid repeated phone or chat themes.",
        "hindi": "रोज़मर्रा की स्थितियों पर मज़ेदार हिंदी पोल बनाएं।",
    },
    "math-puzzles": {
        "instructions": "Create logic and number puzzles with exactly one defensible answer.",
        "boundaries": "Puzzles only.",
        "clusters": ["sequences", "odd one out", "logic riddles", "number tricks", "quick calculations"],
        "formats": ["quiz"],
        "standards": "Check the answer by calculation. Odd-one-out sets need one clear difference. Avoid trick wording with two readings.",
        "strong": ["A prime sits between 20 and 25. Which number is it?", "Three consecutive even numbers add to 36. What is the largest?"],
        "weak": ["What is the odd one out: 8, 27, 64, 125?", "If you have 3 apples and you take away 2, how many do you have?", "If you subtract ₹40 from ₹150, what do you get? → ₹100"],
        "diversity": "Mix unused puzzle types. Do not recycle doubling sequences, shirt-discount drills, or the same puzzle with new numbers.",
        "hindi": "हिंदी में स्पष्ट पहेलियाँ बनाएं जिनका एक ही उत्तर हो।",
    },
    "memory-games": {
        "instructions": "Prepare memory and find-the-difference content with valid image pairs and differences.",
        "boundaries": "Memory and spot-the-difference games.",
        "clusters": ["city scenes", "gardens", "space scenes", "rooms", "object pairs"],
        "formats": ["find_the_difference"],
        "standards": "Each pair needs both images and a list of real differences.",
        "strong": ["Find the differences between the two harbour scenes."],
        "weak": ["Do you like memory games?"],
        "diversity": "Rotate scene themes.",
        "hindi": "मेमोरी खेलों के निर्देश स्वाभाविक हिंदी में लिखें।",
    },
    "word-puzzles": {
        "instructions": "Create category-themed anagrams, missing letters, word completion, clues, associations, odd-one-out, hidden words, and riddles with one solution.",
        "boundaries": "Word puzzles themed to Bollywood, cricket, football, K-pop, mythology, Indian foods, TV serials, or general knowledge.",
        "clusters": ["anagrams", "missing letters", "word completion", "clues", "associations", "odd one out", "hidden words", "riddles"],
        "formats": ["quiz"],
        "standards": "An anagram answer must use exactly the given letters. Only one option may fit a letter pattern. Riddles must not have two fitting options.",
        "strong": ["Which word means almost the same as 'silent'?", "Complete the word so only one option fits the missing letters."],
        "weak": ["Unscramble these letters to make a vehicle: RCAI", "Unscramble these letters to make a sweet treat: RICEK", "What has a neck but no head?"],
        "diversity": "Mix anagrams, missing letters, riddles, synonyms, and word groups. Do not reuse PLEAP, C_FF__, T_G_R, or keyboard/map riddles.",
        "hindi": "हिंदी शब्दों की पहेलियाँ बनाएं और अक्षरों का मिलान जांचें।",
    },
    "maths": {
        "instructions": "Create everyday arithmetic, percentages, and ratios with one correct answer.",
        "boundaries": "Mathematics questions only.",
        "clusters": ["percentages", "ratios", "arithmetic", "fractions", "money problems", "averages"],
        "formats": ["quiz"],
        "standards": "Recompute every answer. Ratio questions must say which quantity is asked. Options must be distinct.",
        "strong": ["What is three-quarters of 80?", "The average of 6, 10 and 14 is…"],
        "weak": ["In a 3:2 ratio, how many parts do you have if there are 15 total parts?", "What is 200 divided by 25? with 8 listed twice"],
        "diversity": "Rotate fractions, averages, ratios, and money problems. Changing only the numbers in a published percentage or times-table item is not a new question.",
        "hindi": "गणित के सवाल रोज़मर्रा के उदाहरणों के साथ हिंदी में लिखें।",
    },
}


def profile_for(slug: str, language: str = "en") -> dict[str, Any]:
    profile = PROFILES.get(slug)
    if profile is None:
        return {}
    out = {
        "instructions": profile["instructions"],
        "topicBoundaries": profile["boundaries"],
        "interestingTopicClusters": profile["clusters"],
        "suitableFormats": profile["formats"],
        "qualityStandards": profile["standards"],
        "strongExamples": profile["strong"],
        "weakExamplesToAvoid": profile["weak"],
        "diversityAndRepetition": profile["diversity"],
        "priorities": [
            "Surprising but verifiable facts",
            "Interesting comparisons",
            "Debate-worthy polls",
            "Relatable situations",
            "Challenging but fair trivia",
            "Relevant entertainment and sports developments",
            "Cultural and regional diversity",
            "Creative puzzles",
        ],
        "avoid": "Generic, obvious, repetitive, definition-style filler.",
        "evidence": "For every factual card, include evidence: a list of {source, excerpt} entries from reliable sources whose excerpt states the answer. Cards without supporting evidence are held for review.",
    }
    if language == "hi":
        out["hindiVoice"] = profile["hindi"]
        out["hindiIndependence"] = "Write original Hindi. Do not translate English cards."
    return out
