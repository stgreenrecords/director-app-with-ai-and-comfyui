"""Craft helpers: the decision cards shipped with Director and how they reach the assistant's requests.
No assistant is called.

    .venv/Scripts/python.exe tests/test_helpers.py
"""
import re
import sys
import tempfile
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP / "server"))

import assets  # noqa: E402
import helpers  # noqa: E402
import plans  # noqa: E402
import prompting  # noqa: E402
import story  # noqa: E402
import takes  # noqa: E402

CARD = re.compile(r"^- \*\*([A-Z]{2})(\d+) [^*]+\.\*\* When: .+ Rule: .+ Check: .+ \[[^\]]+\]$")
# How many cards each file holds. A card that is dropped, merged or renumbered shows up here.
COUNTS = {
    "assistant-director/references/decisions.md": ("AD", 19),
    "blocking-and-camera/references/decisions.md": ("BC", 13),
    "blocking-and-camera/references/camera-coverage.md": ("CC", 16),
    "cinematic-lighting/references/decisions.md": ("CL", 20),
    "costume-design/references/decisions.md": ("WD", 16),
    "creature-design/references/decisions.md": ("CD", 20),
    "directing-performance/references/decisions.md": ("DP", 8),
    "effects-previsualization/references/decisions.md": ("FX", 17),
    "horror-direction/references/decisions.md": ("HD", 17),
    "horror-direction/references/horror-setup.md": ("HS", 12),
    "production-design/references/decisions.md": ("PD", 18),
    "script-supervision/references/decisions.md": ("SS", 8),
    "suspense-direction/references/decisions.md": ("SD", 20),
    "visual-language/references/decisions.md": ("VL", 10),
    "voice-direction/references/decisions.md": ("VD", 20),
}


class Shelf:
    def thumb(self, token, width=360):
        raise KeyError(token)


class ShippedHelpers(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_every_helper_a_request_names_is_shipped_with_its_cards(self):
        named = set()
        for use, items in helpers.USES.items():
            entries = helpers.load(self.root, use)
            wanted = []
            for item in items:
                name, _, extras = item.partition(":")
                wanted += [f"{name}/references/decisions.md"] + [f"{name}/references/{e}.md" for e in extras.split(",") if e]
            self.assertEqual(helpers.files(entries), wanted, use)       # nothing missing, nothing cut by the limit
            self.assertLessEqual(sum(len(e["text"]) for e in entries), helpers.LIMIT, use)
            for entry in entries:
                self.assertTrue(entry["about"], entry["file"])           # the request says what each helper is for
                named.add(entry["file"])
        self.assertEqual(named, set(COUNTS))

    def test_cards_keep_their_shape_their_numbers_and_stay_project_neutral(self):
        for rel, (prefix, count) in COUNTS.items():
            text = (APP / "skills" / rel).read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"[\u0400-\u04FF]", text), rel)   # shipped skills are English
            numbers = []
            for line in text.splitlines():
                if line.startswith("- **"):
                    match = CARD.match(line)
                    self.assertIsNotNone(match, f"{rel}: {line[:70]}")
                    self.assertEqual(match.group(1), prefix, rel)
                    numbers.append(int(match.group(2)))
            self.assertEqual(sorted(numbers), list(range(1, count + 1)), rel)
        for path in sorted((APP / "skills").glob("*/SKILL.md")):
            head = path.read_text(encoding="utf-8").split("---")[1]
            self.assertIn(f"name: {path.parent.name}", head)
            self.assertIn("description:", head)

    def test_a_project_chooses_its_own_helpers_and_its_own_copy_comes_first(self):
        own = self.root / ".agents/skills/cinematic-lighting"
        (own / "references").mkdir(parents=True)
        (own / "SKILL.md").write_text("---\nname: cinematic-lighting\ndescription: \"House light rules.\"\n---\n# Light",
                                      encoding="utf-8")
        (own / "references/decisions.md").write_text("- **CL1 One lamp.** When: always. Rule: one lamp. Check: one shadow. [Us]",
                                                     encoding="utf-8")
        image = helpers.load(self.root, "image")
        self.assertEqual((image[0]["about"], image[0]["text"][:16]), ("House light rules.", "- **CL1 One lamp"))
        self.assertEqual(image[1]["file"], "production-design/references/decisions.md")   # the rest still from Director
        chosen = helpers.load(self.root, "image", {"image": ["creature-design", "no-such-helper", "../outside"]})
        self.assertEqual(helpers.files(chosen), ["creature-design/references/decisions.md"])
        self.assertEqual(helpers.load(self.root, "image", {"image": []}), [])     # an empty list switches them off
        self.assertEqual(len(helpers.load(self.root, "video", {"image": []})), 5)  # other requests keep Director's list

    def test_the_limit_cuts_at_a_whole_card(self):
        entries = helpers.load(self.root, "image", limit=3000)
        self.assertLessEqual(sum(len(e["text"]) for e in entries), 3000)
        self.assertRegex(entries[-1]["text"].splitlines()[-1], r"\]$|^#|^[A-Z]")   # never half a card

    def test_requests_carry_the_cards_and_the_rule_for_using_them(self):
        cards = helpers.load(self.root, "video")
        video = prompting.prompt_request("LTX", "Shot 1", [], 5, "She waits.", "", {}, [{"file": "skill.md", "text": "Prose."}],
                                         cards=cards)
        for part in ("Craft helper cards follow at the end", "no card IDs", "== Craft helpers",
                     "### voice-direction/references/decisions.md", "Use for: ", "**VD1 "):
            self.assertIn(part, video)
        self.assertLess(video.index("### skill.md"), video.index("== Craft helpers"))   # after the model's own guidance
        bare = prompting.prompt_request("LTX", "Shot 1", [], 5, "She waits.", "", {}, [])
        self.assertNotIn("Craft helper", bare)                                          # nothing is announced without cards

        studio = assets.AssetStudio.__new__(assets.AssetStudio)
        studio.cfg = {}
        image = studio.write_request("Front view", "location", "The shot starts here.", "A road.", [], "", "", [],
                                     helpers.load(self.root, "image"))
        for part in ("Craft helper cards follow at the end", "### production-design/references/decisions.md", "**CL1 "):
            self.assertIn(part, image)

    def test_costumes_travel_with_character_object_and_endpoint_prompts(self):
        studio = assets.AssetStudio.__new__(assets.AssetStudio)
        studio.cfg = {}
        path = "costume-design/references/decisions.md"
        for kind, title in (("character", "Identity sheet"), ("character", "Back view"),
                            ("prop", "Work jacket"), ("prop", "Brass clasp"),
                            ("frame", "First frame"), ("frame", "Last frame"), ("location", "Road")):
            with self.subTest(title=title):
                cards = helpers.load(self.root, "image", asset_kind=kind)
                request = studio.write_request(title, kind, "", "", [], "", "", cards=cards)
                self.assertEqual(path in request, kind != "location")
                if kind != "location":
                    self.assertIn("**WD16 ", request)
        for use in ("story", "split", "plan-main", "video"):
            self.assertNotIn(path, helpers.files(helpers.load(self.root, use)))
        self.assertEqual(helpers.load(self.root, "image", {"image": []}, asset_kind="frame"), [])
        custom = helpers.load(self.root, "image", {"image": ["costume-design"]}, asset_kind="location")
        self.assertEqual(helpers.files(custom), [path])

    def test_each_plan_reviewer_reads_its_own_helpers(self):
        root = self.root
        cfg = {"project_root": str(root), "comfy_output_dir": str(root / "out"), "take_reviews_dir": str(root / "rev"),
               "take_review_tool": "x", "approved_video_dir": str(root / "ok")}
        book = plans.ShotPlans(cfg, takes.TakeInbox(cfg, root / "data"), Shelf())
        main, edge = book.review_request("main", "== The shot plan ==", []), book.review_request("edge", "== The shot plan ==", [])
        for part in ("Name the card ID", "### blocking-and-camera/references/camera-coverage.md", "**DP1 ", "**CL1 "):
            self.assertIn(part, main)
        for part in ("### script-supervision/references/decisions.md", "**PD1 ", "**FX1 ", "**CD1 ", "**SD1 ", "**WD16 "):
            self.assertIn(part, edge)
        self.assertNotIn("**CL1 ", edge)
        self.assertNotIn("**PD1 ", main)
        self.assertLess(main.index("== The shot plan =="), main.index("== Craft helpers"))
        book.cfg["craft_helpers"] = {"plan-main": [], "plan-edge": []}
        self.assertNotIn("Craft helper", book.review_request("main", "== The shot plan ==", []))

    def test_story_requests_carry_the_story_helpers(self):
        root = self.root
        cfg = {"project_root": str(root / "film"), "comfy_output_dir": str(root / "out"), "take_reviews_dir": str(root / "r"),
               "take_review_tool": "none", "approved_video_dir": str(root / "ok"), "project_name": "Film"}
        board = story.StoryBoard(cfg, takes.TakeInbox(cfg, root / "data"))
        board.save({"idea": "A woman waits for a bus.", "mode": "own", "script": "She waits.",
                    "shots": [{"title": "The stop", "action": "She waits.", "seconds": 4}]})
        idea, split = board.challenge_request("idea"), board.challenge_request("split")
        for part in ("Name the card ID", "**HD1 ", "**HS1 ", "**SD1 ", "**VL1 "):
            self.assertIn(part, idea)
        self.assertNotIn("**AD1 ", idea)                       # production order belongs to the shot split
        self.assertIn("**AD1 ", split)
        self.assertIn("**CC2 ", split)
        self.assertIn("**VL3 ", split)
        self.assertLess(split.index("stitching-shots/SKILL.md"), split.index("== Craft helpers"))
        self.assertIn("**SD1 ", board.proposal_request("script", ""))
        self.assertNotIn("Craft helper", board.proposal_request("logline", ""))
        self.assertIn("assistant-director/references/decisions.md", board.load()["skill"])   # shown on the Story page


if __name__ == "__main__":
    unittest.main()
