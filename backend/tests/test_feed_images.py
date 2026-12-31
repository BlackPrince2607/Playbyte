"""Image metadata, matching, processing, serialization and cleanup regressions."""

from __future__ import annotations

import importlib.util
import io
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from PIL import Image

from app.api.v1.admin import MomentCreateIn
from app.modules.content import media
from app.modules.content.feed_health import summarize_cards, summarize_runs
from app.modules.content.grounded_plan import encode_notes
from app.modules.feed.service import media_url, serialize_moment
from scripts.content_gen import feed_images as fi
from scripts.content_gen import grounded as g
from scripts.content_gen import grounded_run as gr

KEY = "feed/cricket/Q1-abc.jpg"
META = {"key": KEY, "subject": "Gautam Gambhir", "subjectId": "Q1", "alt": "Gautam Gambhir", "credit": "A. P.",
        "license": "CC BY-SA 4.0", "sourceUrl": "https://commons.wikimedia.org/wiki/File:G.jpg", "width": 960,
        "height": 400, "sha256": "f" * 64, "focusY": 0.5}


def picture(size=(600, 800), extent=(-2, -1.5, 1, 1.5)):
    out = io.BytesIO()
    Image.effect_mandelbrot(size, extent, 40).convert("RGB").save(out, "JPEG")
    return out.getvalue()


def info(**over):
    return {"file": "G.jpg", "url": "https://upload.wikimedia.org/a/G.jpg", "page": "https://commons.wikimedia.org/wiki/File:G.jpg",
            "width": 600, "height": 800, "mime": "image/jpeg", "license": "CC BY 4.0", "credit": "A. P.", **over}


def page(title="Gautam Gambhir", qid="Q1", description="Indian cricketer (born 1981)"):
    return {"title": title, "requested": title, "wikidata": qid, "description": description, "file": "G.jpg", "hindi": ""}


def subject(title="Gautam Gambhir", qid="Q1", pictured=None, description="Indian cricketer (born 1981)"):
    p = page(title, qid, description)
    return g.Subject("S1", title, "https://en.wikipedia.org/wiki/X", description, p, pictured or p, info(), [], "")


def card(prompt, labels=("A", "B", "C", "D"), subj=None, kind="quiz", **kw):
    return g.Card(kind=kind, prompt=prompt, labels=list(labels), prompt_en=prompt, labels_en=list(labels),
                  correct=0 if kind == "quiz" else -1, subject=subj or subject(), content_format=kind, **kw)


def body(**over):
    return MomentCreateIn(**{"type": "pulse", "categoryId": str(uuid4()), "prompt": "Which one?", "contentFormat": "poll",
                             "options": [{"label": "A"}, {"label": "B"}], **over})


def moment(details, key=KEY, option_key=None):
    return SimpleNamespace(
        id=uuid4(), type="pulse", prompt="Pick one", prompt_hi=None, content_lang="en", prompt_image_key=key,
        scoring_mode="none", category=SimpleNamespace(slug="cricket", name="Cricket"), status="live",
        starts_at=datetime.now(UTC), ends_at=None, quality_details=details, content_format="poll",
        options=[SimpleNamespace(id=uuid4(), label="A", label_hi=None, sort_order=0, image_key=option_key, is_correct=False),
                 SimpleNamespace(id=uuid4(), label="B", label_hi=None, sort_order=1, image_key=None, is_correct=False)])


# ------------------------------------------------------------------ metadata


def test_metadata_is_validated():
    clean = media.clean_image_meta(META, KEY)
    assert clean["aspectRatio"] == 2.4 and clean["fit"] == "cover"
    for bad in ({"license": "CC BY-NC 4.0"}, {"license": "Fair use"}, {"credit": ""}, {"width": 10},
                {"key": "other.jpg"}, {"subject": ""}):
        assert media.clean_image_meta({**META, **bad}, KEY) is None


def test_media_keys():
    assert media.normalize_media_key(f"https://x.supabase.co/storage/v1/object/public/moment-media/{KEY}") == KEY
    for bad in ("../x.jpg", "https://evil.test/x.jpg", "a b.jpg"):
        with pytest.raises(ValueError):
            media.normalize_media_key(bad)
    assert media_url("../x.jpg") is None
    assert body(prompt_image_key=KEY).promptImageKey == KEY


def test_requirements():
    assert media.image_requirement("cricket", "poll") == "optional"
    assert media.image_requirement("boys-girls", "poll") == "none"
    assert media.image_requirement("cricket", "quiz", "image_guess") == "required"


def test_media_record_states():
    record, problems = media.build_media_record(body(promptImageKey=KEY, imageMeta={"prompt": META}), "cricket")
    assert record["status"] == "attached" and not problems
    record, problems = media.build_media_record(
        body(promptImageKey=KEY, imageMeta={"prompt": {**META, "license": "Fair use"}}), "cricket")
    assert record["status"] == "fallback" and problems == ["invalid-prompt-image-metadata"]
    assert media.build_media_record(body(imageMeta={}), "boys-girls")[0]["status"] == "not-eligible"
    assert media.build_media_record(body(), "cricket") == (None, [])


@pytest.fixture
def credits_client():
    token = media.client_shows_credits.set(True)
    yield
    media.client_shows_credits.reset(token)


def test_licensed_images_need_a_client_that_shows_credits():
    free = {**META, "license": "Public domain"}
    record, _ = media.build_media_record(body(
        promptImageKey=KEY, imageMeta={"prompt": META, "options": {"0": META}},
        options=[{"label": "A", "imageKey": KEY, "sortOrder": 0}, {"label": "B", "sortOrder": 1}]), "cricket")
    out = serialize_moment(moment({"media": record}, option_key=KEY), None, None)
    assert out["promptImageUrl"] is None and out["promptImage"] is None and out["imageStatus"] == "fallback"
    assert out["options"][0]["imageUrl"] is None and "image" not in out["options"][0]
    record, _ = media.build_media_record(body(promptImageKey=KEY, imageMeta={"prompt": free}), "cricket")
    out = serialize_moment(moment({"media": record}), None, None)
    assert out["promptImageUrl"] and out["imageStatus"] == "attached"
    assert serialize_moment(moment(None), None, None)["promptImageUrl"]
    assert all(media.needs_attribution({"license": name}) for name in ("CC BY 3.0", "CC BY-SA 4.0", "GODL-India"))
    assert not any(media.needs_attribution({"license": name}) for name in ("CC0", "Public domain", "generated-by-maja"))


def test_credit_header_reaches_the_serializer():
    from fastapi.testclient import TestClient

    from app.main import create_app

    app = create_app()
    app.add_api_route("/probe-credits", lambda: {"on": media.client_shows_credits.get()})

    async def probe():
        return {"on": media.client_shows_credits.get()}

    app.add_api_route("/probe-credits-async", probe)
    client = TestClient(app)
    for path in ("/probe-credits", "/probe-credits-async"):
        assert client.get(path, headers={media.CREDIT_HEADER: "1"}).json() == {"on": True}
        assert client.get(path).json() == {"on": False}


def test_serialization_preserves_metadata(credits_client):
    record, _ = media.build_media_record(body(
        promptImageKey=KEY, imageMeta={"prompt": META, "options": {"0": META}},
        options=[{"label": "A", "imageKey": KEY, "sortOrder": 0}, {"label": "B", "sortOrder": 1}]), "cricket")
    out = serialize_moment(moment({"media": record}, option_key=KEY), None, None)
    assert out["promptImageUrl"].endswith("Q1-abc.jpg")
    assert out["promptImage"]["credit"] == "A. P." and out["promptImage"]["aspectRatio"] == 2.4
    assert "sha256" not in out["promptImage"] and "key" not in out["promptImage"]
    assert out["imageStatus"] == "attached" and out["imageRequired"] is False
    assert out["options"][0]["image"]["subject"] == "Gautam Gambhir" and "image" not in out["options"][1]


def test_stale_metadata_and_fallback_serialization():
    record, _ = media.build_media_record(body(promptImageKey=KEY, imageMeta={"prompt": META}), "cricket")
    assert serialize_moment(moment({"media": record}, key="other.jpg"), None, None)["promptImage"] is None
    record, _ = media.build_media_record(body(imageMeta={"reason": "x"}), "cricket")
    out = serialize_moment(moment({"media": record}, key=None), None, None)
    assert out["imageStatus"] == "fallback" and out["promptImageUrl"] is None
    assert "imageStatus" not in serialize_moment(moment(None), None, None)


def test_numeric_hindi_labels_survive():
    m = moment(None)
    m.content_lang, m.prompt, m.options[0].label = "hi", "कौन-सा साल?", "2011"
    assert serialize_moment(m, None, None, lang="hi")["options"][0]["label"] == "2011"


# ------------------------------------------------------------------ matching


def test_matching_requires_the_subject():
    assert g.image_plan(card("Which team did Gautam Gambhir join?"))[0][0][0] == "prompt"
    assert g.image_plan(card("Which team did Virat Kohli join?")) == ([], "subject-not-in-question")
    assert not fi.names_subject("Who is Salman Khan?", "Shah Rukh Khan", "person")
    assert not fi.names_subject("Paneer tikka or dal?", "Shahi paneer")


def test_image_never_reveals_answer():
    subj = subject("Shahi paneer", description="Indian dish")
    assert g.image_plan(card("What is served with Shahi paneer?", ("Paneer", "Rice", "Dal", "Roti"), subj))[1] == "image-would-reveal-answer"
    assert g.image_plan(card("Who opened with Gautam Gambhir?", ("X", "Gautam Gambhir", "C", "D")))[1] == "image-matches-an-option"


def test_related_image_rules():
    subj = subject("Barfi!", "Q9", pictured=page("Ranbir Kapoor", "Q5", "Indian actor (born 1982)"), description="2012 film")
    assert g.image_plan(card("In which town was Barfi! filmed?", subj=subj))[0]
    assert g.image_plan(card("Who played Shruti in Barfi!?", subj=subj))[1] == "image-could-mislead"
    assert g.image_plan(card("Who directed Barfi!?", subj=subj))[0]
    crew = subject("Devdas", "Q8", pictured=page("Sanjay Leela Bhansali", "Q7", "Indian film director (born 1963)"), description="2002 film")
    assert g.image_plan(card("Who directed Devdas?", subj=crew))[1] == "image-could-mislead"
    event = subject("2002 FIFA World Cup final", "Q6", pictured=page("Ronaldo", "Q4", "Brazilian footballer (born 1976)"), description="Football match")
    assert g.image_plan(card("Which team won the 2002 FIFA World Cup final?", subj=event))[1] == "image-could-mislead"


def test_versus_uses_option_tiles():
    a, b = subject(), subject("Virender Sehwag", "Q2")
    plan, _ = g.image_plan(card("Who opens better?", ("Gautam Gambhir", "Virender Sehwag"), a, "this_or_that", versus=[a, b]))
    assert [slot for slot, _ in plan] == ["0", "1"]


# ------------------------------------------------------------------ processing


@pytest.mark.parametrize(("over", "reason"), [
    ({"license": "CC BY-ND 2.0"}, "license-not-allowed"), ({"nonFree": True}, "license-not-allowed"),
    ({"credit": ""}, "missing-attribution"), ({"restrictions": "trademarked"}, "restricted-use"),
    ({"mime": "image/svg+xml"}, "unsupported-format"), ({"width": 100}, "image-too-small"),
    ({"url": "https://evil.test/a.jpg"}, "invalid-url"), ({"file": "Team logo.png"}, "unsuitable-image"),
])
def test_unsuitable_sources(over, reason):
    assert fi.image_issue(info(**over)) == reason


def test_credits_are_readable():
    assert fi.clean_credit("Unknown author Unknown author") == "Unknown author"
    assert fi.clean_credit("https://www.bollywoodhungama.com/") == "bollywoodhungama.com"
    assert fi.clean_credit("File:A and B.jpg : Shrinivask") == "Shrinivask"
    assert fi.clean_credit("") == "Wikimedia Commons"
    assert fi.clean_credit("The original uploader was Faizhaider at English Wikipedia .") == "Faizhaider"


def test_broken_images_detected():
    with pytest.raises(ValueError, match="not-an-image"):
        fi.open_image(b"<html>")
    with pytest.raises(ValueError, match="corrupt-image"):
        fi.open_image(picture()[:400])
    blank = io.BytesIO()
    Image.new("RGB", (300, 300), "white").save(blank, "PNG")
    with pytest.raises(ValueError, match="blank-image"):
        fi.open_image(blank.getvalue())
    assert not gr.image_available("file:///etc/passwd")


def test_framing_keeps_exact_size():
    for size in ((400, 700), (900, 500), (500, 500)):
        for frame in (fi.HERO, fi.COMPACT, fi.TILE):
            assert fi.frame_image(Image.new("RGB", size), frame, "person")[0].size == frame
    assert Image.open(io.BytesIO(fi.design_puzzle_image(["3", "30"]))).size == fi.COMPACT


def test_registry_prevents_reuse(monkeypatch):
    data = picture()
    monkeypatch.setattr(fi, "download", lambda *_a, **_k: data)
    reg = fi.ImageRegistry(limit=10)
    args = {"category": "cricket", "size": fi.COMPACT, "alt": "x"}
    made = reg.prepare(page(), info(), language="en", **args)
    assert media.clean_image_meta(made.meta, made.key) and media.sniff_image_type(made.data) == "image/jpeg"
    with pytest.raises(ValueError, match="subject-image-already-used"):
        reg.prepare(page(), info(), language="en", **args)
    reg.prepare(page(), info(), language="hi", **args)
    with pytest.raises(ValueError, match="duplicate-image"):
        reg.prepare(page("Someone Else", "Q2"), info(), language="en", **args)
    with pytest.raises(ValueError, match="image-limit"):
        fi.ImageRegistry(limit=0).prepare(page(), info(), language="en", **args)


def test_download_failure_becomes_fallback(monkeypatch):
    def boom(*_a, **_k):
        raise ValueError("http-404")

    monkeypatch.setattr(fi, "download", boom)
    item = gr.illustrate(card("Which team did Gautam Gambhir join?"), category="cricket", language="en",
                         registry=fi.ImageRegistry(), enabled=True, store=lambda _i: None)
    assert item.failed and not item.images
    sent = gr.moment_body(item, job={"category": "cricket", "language": "en"}, category_id="c", now=datetime.now(UTC), lifetime_days=7)
    assert sent["imageMeta"] == {"eligible": True, "reason": "http-404"}


# ------------------------------------------------------------------ health and lifecycle


def test_health_summary():
    now = datetime.now(UTC)
    base = {"category": "cricket", "language": "en", "scoringMode": "correct_option", "startsAt": now - timedelta(hours=2),
            "prompt": "Who won the final in Mumbai?", "details": {"verification": {"status": "verified", "evidence": [{"source": "https://en.wikipedia.org/wiki/X", "excerpt": "X won."}]}}}
    out = summarize_cards([{**base, "imageKeys": [KEY]}, {**base, "seen": True},
                           {"category": "boys-girls", "language": "hi", "prompt": "कुछ और"}], now=now, broken={KEY})
    assert out["byKind"] == {"quiz": 2, "poll": 1} and out["unseen"] == 2 and out["evidenceBackedRate"] == 1
    assert out["duplicateRate"] == pytest.approx(0.3333) and out["images"]["coverage"] == 0.5
    assert out["images"]["brokenRate"] == 1 and out["images"]["byCategory"]["cricket"]["covered"] == 1
    for weak in ([{}], [{"source": "deterministic:invented", "excerpt": "one answer"}]):
        card = {**base, "details": {"verification": {"status": "verified", "evidence": weak, "verifiedAt": now.isoformat()}}}
        assert summarize_cards([card], now=now)["evidenceBacked"] == 0
    run = SimpleNamespace(category="cricket", status="published", candidates=4, published=2, model_calls=2,
                          estimated_cost_usd=0.002, notes=encode_notes("x", {"tokens": 10, "counts": {"held": 1}, "images": {"failed": 1}}))
    runs = summarize_runs([run])
    assert runs["publicationYield"] == 0.5 and runs["costPerPublishedCard"] == 0.001 and runs["imageProcessing"] == {"failed": 1}


def test_cleanup_keeps_referenced_and_recent():
    path = Path(__file__).resolve().parents[2] / "scripts" / "cleanup_unused_moment_media.py"
    spec = importlib.util.spec_from_file_location("cleanup_media", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    now = datetime(2026, 12, 30, tzinfo=UTC)
    old = "2026-01-01T00:00:00Z"
    created = {"feed/live.jpg": old, "feed/old.jpg": old, "feed/new.jpg": now.isoformat(), "feed/unknown.jpg": None, "x/y.jpg": old}
    _, gone = module.select_deletions(dict.fromkeys(created, 1), {"feed/live.jpg": "live", "feed/old.jpg": "retired"},
                                      created, now=now, prefix="feed/")
    assert gone == ["feed/old.jpg"]
    assert module.media_refs({"u": "https://h/storage/v1/object/public/moment-media/feed/a.jpg"}) == {"feed/a.jpg"}


def test_link_list_credit_and_described_answer():
    assert fi.clean_credit("Image: http://collections.lacma.org/a.jpg Gallery: http://collections.lacma.org/node/1 "
                           "archive copy at the Wayback Machine") == "collections.lacma.org"
    subj = subject("Indra", description="Hindu deity")
    subj.image = {**subj.image, "description": "Indra riding Airavata"}
    assert g.image_plan(card("Which mount does Indra ride?", ("Airavata", "Nandi", "Garuda", "D"), subj))[1] == "image-would-reveal-answer"


def test_possessives_and_later_cast_questions():
    assert fi.names_subject("Who is described as Vayu's son?", "Vayu")
    assert fi.names_subject("Which final was held at Lord's?", "Lord's")
    subj = subject("Barfi!", "Q9", pictured=page("Priyanka Chopra", "Q5", "Indian actress (born 1982)"), description="2012 film")
    assert g.image_plan(card("With which actress did Ranbir Kapoor star in Barfi!?", subj=subj))[1] == "image-could-mislead"
    assert g.image_plan(card("In Barfi!, which leading actress played Jhilmil?", subj=subj))[1] == "image-could-mislead"


def test_group_shots_do_not_stand_in_for_one_person():
    about = "Indian actor (born 1968)"
    group = {"file": "Dilip Joshi, Abhishek Bachchan 'Bol Bachchan' team on the sets 12.jpg"}
    assert fi.shared_portrait(group, "Dilip Joshi", about)
    assert fi.shared_portrait({"file": "Shah Rukh Khan and Kajol at an event.jpg"}, "Kajol", about)
    assert not fi.shared_portrait({"file": "Ranbir Kapoor and Sai Pallavi at event (cropped).jpg"}, "Ranbir Kapoor", about)
    assert not fi.shared_portrait({"file": "Bang Chan of Stray Kids, February 23, 2026 (1).png"}, "Bang Chan", about)
    assert not fi.shared_portrait({"file": "Virat Kohli with Border Gavaskar Trophy.jpg"}, "Virat Kohli", about)
    assert not fi.shared_portrait({"file": "NewJeans, Seoul Arts Center.jpg"}, "NewJeans", "South Korean girl group")


def test_doubtful_licences_and_other_actors_roles():
    assert fi.image_issue(info(license="CC0", credit="Unknown author Unknown author")) == "license-without-rights-holder"
    assert fi.image_issue(info(license="CC0")) is None
    assert fi.image_issue(info(license="Public domain", credit="Unknown author")) is None
    assert fi.image_issue(info(categories="Copyright violations")) == "license-under-review"
    shared = {"file": "Rinku.jpg", "description": "Virat Kohli and Rinku Singh share a moment"}
    assert fi.shared_portrait(shared, "Rinku Singh", "Indian cricketer (born 1997)")
    subj = subject("Karamchand", "Q9", pictured=page("Pankaj Kapur", "Q5", "Indian actor (born 1954)"), description="1985 TV series")
    assert g.image_plan(card("Which role did Sushmita Mukherjee play in Karamchand?", subj=subj))[1] == "image-could-mislead"
    assert g.image_plan(card("Which role did Pankaj Kapur play in Karamchand?", subj=subj))[0]


def test_dish_photo_may_sit_beside_its_place_of_origin():
    subj = subject("Locho", description="Snack food from Gujarat, India")
    subj.image = {**subj.image, "file": "Locho - Gujarati Snack - Surat.jpg"}
    assert g.image_plan(card("Which city did Locho originate in?", ("Surat", "Rajkot", "Vadodara", "Pune"), subj))[0]
    player = subject()
    player.image = {**player.image, "file": "Gambhir in Kolkata.jpg"}
    assert g.image_plan(card("Which city did Gautam Gambhir move to?", ("Kolkata", "B", "C", "D"), player))[1] == "image-would-reveal-answer"


def test_tall_portrait_fills_a_square_tile():
    tall = Image.new("RGB", (400, 700), "red")
    tall.paste((0, 0, 255), (0, 500, 400, 700))
    framed, fit = fi.frame_image(tall, fi.TILE, "person")
    assert fit == "cover" and framed.getpixel((300, 590)) == (255, 0, 0)


def test_prompt_photos_use_the_16_9_frame_and_report_their_content_width(monkeypatch):
    monkeypatch.setattr(fi, "download", lambda *_a, **_k: picture())
    item = gr.illustrate(card("Which team did Gautam Gambhir join?"), category="cricket", language="en",
                         registry=fi.ImageRegistry(), enabled=True, store=lambda _i: None)
    made = item.images["prompt"]
    assert Image.open(io.BytesIO(made.data)).size == (960, 540)
    # A portrait keeps head and shoulders (1:1.05) in the middle of the frame.
    assert made.meta["contentWidth"] == pytest.approx((1 / 1.05) / (16 / 9), abs=0.01)
    stored = media.clean_image_meta(made.meta, made.key)
    assert media.public_prompt_meta({"media": {"prompt": stored}}, made.key)["contentWidth"] == made.meta["contentWidth"]


def test_content_width_matches_the_framed_pixels():
    photo = Image.new("RGB", (500, 500), (255, 255, 255))
    framed, fit = fi.frame_image(photo, fi.HERO, "thing")
    assert fit == "framed"
    sharp = sum(1 for x in range(framed.width) if framed.getpixel((x, 270)) == (255, 255, 255))
    assert fi.content_width(photo, fi.HERO, "thing") == pytest.approx(sharp / framed.width, abs=0.01)
    assert fi.content_width(Image.new("RGB", (1600, 900)), fi.HERO, "thing") == 1.0
    assert fi.content_width(Image.new("RGB", (400, 700)), fi.TILE, "person") == 1.0
    for bad in (0, 1.5, "0.5", True, None):
        assert "contentWidth" not in media.clean_image_meta({**META, "contentWidth": bad}, KEY)


def test_truncated_download_is_retried(monkeypatch):
    good, url = picture(), "https://upload.wikimedia.org/wikipedia/commons/a.jpg"

    class Reply:
        headers = {"Content-Length": str(len(good))}

        def __init__(self, data):
            self.data = data

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def geturl(self):
            return url

        def read(self, _n):
            return self.data

    replies = [Reply(good[:400]), Reply(good)]
    monkeypatch.setattr(fi.urllib.request, "urlopen", lambda *_a, **_k: replies.pop(0))
    monkeypatch.setattr(fi.time, "sleep", lambda _s: None)
    assert fi.download(url) == good

    bodies = [good[:400], good]
    monkeypatch.setattr(fi, "download", lambda *_a, **_k: bodies.pop(0))
    prepared = fi.ImageRegistry().prepare(page(), info(), language="en", category="cricket", size=fi.COMPACT, alt="")
    assert prepared.data and not bodies


def test_wiki_signature_is_stripped_from_credit():
    assert fi.clean_credit("Steindy ( talk ) 23:45, 26 November 2010 (UTC)") == "Steindy"
    assert fi.clean_credit("KittyKaht from Hong Kong, Hong Kong") == "KittyKaht from Hong Kong, Hong Kong"


def test_actor_photo_does_not_give_away_their_character():
    subj = subject("Sacred Games", "Q9", pictured=page("Nawazuddin Siddiqui", "Q5", "Indian actor (born 1974)"), description="2018 TV series")
    subj.text = "Sartaj Singh (Saif Ali Khan) receives a phone call from gangster Ganesh Gaitonde (Nawazuddin Siddiqui)."
    q = "Which gangster warned Sartaj Singh in Sacred Games?"
    assert g.image_plan(card(q, ("Ganesh Gaitonde", "Majid Khan", "Jamil Khan", "Kanta Bai"), subj))[1] == "image-would-reveal-answer"
    assert g.image_plan(card("Which city is Sacred Games set in?", ("Mumbai", "Delhi", "Pune", "Surat"), subj))[0]
