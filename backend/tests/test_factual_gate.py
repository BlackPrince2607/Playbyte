from app.modules.content.factual import factual_issue
from app.modules.content.quality import Candidate, evaluate_candidate
from scripts.content_gen.agent import needs_fact_verify
from scripts.content_gen.catalog import Card


def opts(*pairs: tuple[str, bool]) -> list[dict]:
    return [{"label": label, "isCorrect": correct} for label, correct in pairs]


def test_thums_up_tagline_is_not_a_kumkum_bhagya_dialogue() -> None:
    issue = factual_issue(
        "In which serial would you hear the dialogue 'Aaj kuch toofani karte hai'?",
        opts(
            ("Kahaani Ghar Ghar Kii", False),
            ("Kumkum Bhagya", True),
            ("Punar Vivah", False),
            ("Yeh Hai Mohabbatein", False),
        ),
    )
    assert issue == "incorrect-factual-claim"


def test_thums_up_tagline_can_name_its_brand() -> None:
    issue = factual_issue(
        "Which brand uses the tagline 'Aaj kuch toofani karte hai'?",
        opts(("Thums Up", True), ("Pepsi", False), ("Sprite", False), ("Coca-Cola", False)),
    )
    assert issue is None


def test_wrong_answers_and_non_unique_puzzles_are_rejected() -> None:
    cases = [
        (
            "Which player holds the record for the most goals in a single Premier League season?",
            opts(("Mohamed Salah", True), ("Alan Shearer", False), ("Cristiano Ronaldo", False), ("Andy Cole", False)),
        ),
        (
            "कौन सा गाना 'दिलवाले दुल्हनिया ले जाएंगे' का है?",
            opts(
                ("तुम्हारे हाथों में ये चूड़ियाँ", True),
                ("मेरे ख्वाबों में जो आएं", False),
                ("छैया छैया", False),
                ("चुरा लिया है तुमने", False),
            ),
        ),
        (
            "Which song by BLACKPINK features the lyrics 'Don't mess with my love'?",
            opts(("How You Like That", False), ("Lovesick Girls", True), ("Ddu-Du Ddu-Du", False), ("Kill This Love", False)),
        ),
        (
            "If you divide 30 by half and add 10, what do you get?",
            opts(("70", False), ("80", False), ("60", True), ("100", False)),
        ),
        (
            "If you have a dozen apples and eat 3, how many do you have left?",
            opts(("9", False), ("10", False), ("12", True), ("15", False)),
        ),
        (
            "महाभारत को किसने लिखा था?",
            opts(("व्यास", True), ("रामानंद सागर", False), ("वेदव्यास", False), ("कृष्ण दवे", False)),
        ),
        (
            "What has teeth but cannot bite?",
            opts(("Comb", True), ("Saw", False), ("Crocodile", False), ("Shark", False)),
        ),
        (
            "Fill in the blanks: H__ND",
            opts(("HAND", True), ("BAND", False), ("LAND", False), ("FAND", False)),
        ),
        (
            "Unscramble these letters to make a country: INDAA",
            opts(("India", True), ("Bahrain", False), ("Canada", False), ("Japan", False)),
        ),
        (
            "किस खिलाड़ी ने फुटबॉल विश्व कप में सबसे ज्यादा गोल किए हैं?",
            opts(("पेल", False), ("मेसी", False), ("रोनाल्डो", False), ("मीरा भीडिया", True)),
        ),
    ]
    for prompt, options in cases:
        assert factual_issue(prompt, options) is not None, prompt


def test_valid_puzzles_and_arithmetic_still_pass() -> None:
    assert factual_issue(
        "Unscramble these letters to make a fruit: PLEAP",
        opts(("Apple", True), ("Grape", False), ("Mango", False), ("Peach", False)),
    ) is None
    assert factual_issue(
        "Rearrange EARTH to make a body part",
        opts(("Heart", True), ("Ear", False), ("Hair", False), ("Head", False)),
    ) is None
    # "Hater" uses the same letters as EARTH, so that option set has two solutions.
    assert factual_issue(
        "Rearrange EARTH to make a body part",
        opts(("Heart", True), ("Ear", False), ("Hair", False), ("Hater", False)),
    ) == "multiple-solutions"
    assert factual_issue(
        "Fill in the blanks: C_FF__",
        opts(("Coffee", True), ("Castle", False), ("Circus", False), ("Coffer", False)),
    ) == "multiple-solutions"
    assert factual_issue(
        "Complete the word: T_G_R",
        opts(("Tiger", True), ("Tower", False), ("Tutor", False), ("Taper", False)),
    ) is None
    assert factual_issue(
        "If you have a dozen apples and eat 3, how many do you have left?",
        opts(("9", True), ("10", False), ("12", False), ("15", False)),
    ) is None
    assert factual_issue(
        "Who is Sita's husband in the Ramayana?",
        opts(("Ram", True), ("Lakshman", False), ("Bharat", False), ("Ravana", False)),
    ) is None


def test_quality_evaluation_rejects_the_reported_question() -> None:
    result = evaluate_candidate(
        Candidate(
            prompt="In which serial would you hear the dialogue 'Aaj kuch toofani karte hai'?",
            options=opts(
                ("Kahaani Ghar Ghar Kii", False),
                ("Kumkum Bhagya", True),
                ("Punar Vivah", False),
                ("Yeh Hai Mohabbatein", False),
            ),
            category="tv-serials",
            content_format="trivia",
            scoring_mode="correct_option",
            tags=["trivia"],
            verification_status="verified",
        )
    )
    assert result.outcome == "rejected"
    assert "incorrect-factual-claim" in result.rejection_reasons


def test_dialogue_questions_require_fact_verification() -> None:
    card = Card(
        type="pulse",
        category_slug="tv-serials",
        format="trivia",
        question_type="dialogue",
        prompt="In which serial would you hear the dialogue 'Aaj kuch toofani karte hai'?",
        options=opts(("Kumkum Bhagya", True), ("Punar Vivah", False)),
        scoring_mode="correct_option",
        tags=["trivia"],
    )
    assert needs_fact_verify(card)
