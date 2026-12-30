"""Shot assets: needs from the plan, the Nano Banana request, candidates, and filing in the library. Nothing is generated.

    .venv/Scripts/python.exe tests/test_assets.py
"""
import asyncio
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock

from PIL import Image

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP / "server"))

import assets  # noqa: E402
import images  # noqa: E402
import plans  # noqa: E402
import takes  # noqa: E402
from store import JsonFile  # noqa: E402
from workflows import BlockedError  # noqa: E402

BANK = APP / "defaults" / "questions.json"


class Director:
    def __init__(self, data_dir):
        self.jobs = JsonFile(data_dir / "jobs.json", [])


def picture(path, colour):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 36), colour).save(path)


class AssetTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = self.root = Path(self.temp.name)
        (root / ".claude/skills/shot-planning/references").mkdir(parents=True)
        shutil.copyfile(BANK, root / ".claude/skills/shot-planning/references/questions.json")
        picture(root / "reference_images/characters/Tom.png", (90, 120, 90))
        picture(root / "reference_images/locations/road/views/front.png", (60, 70, 80))
        (root / "reference_images/REFERENCE_LIBRARY.json").write_text(json.dumps({
            "characters": {"Tom": {"path": "reference_images/characters/Tom.png", "status": "provided"}},
            "locations": {"road": {"name": "Forest road", "views": {
                "front": {"path": "reference_images/locations/road/views/front.png", "status": "provided"}}}},
            "props": {}}), encoding="utf-8")
        self.cfg = {"project_root": str(root), "comfy_output_dir": str(root / "out"), "comfy_input_dir": str(root / "in"),
                    "take_reviews_dir": str(root / "rev"), "take_review_tool": "x", "approved_video_dir": str(root / "ok"),
                    "workflows_dir": str(root / "wf"), "comfy_input_subfolder": "director",
                    "data_dir": str(root / "data")}
        (root / "out").mkdir()
        (root / "in").mkdir()
        self.inbox = takes.TakeInbox(self.cfg, root / "data")
        self.shelf = images.ImageShelf(self.cfg, root / "data")
        self.plans = plans.ShotPlans(self.cfg, self.inbox, self.shelf)
        self.studio = assets.AssetStudio(self.cfg, self.inbox, self.plans, self.shelf, Director(root / "data"))
        self.shot = self.inbox.add_shot("Tom on the road")["id"]
        self.plans.save(self.shot, {
            "summary": {"text": "Tom stands on the road with his back to us and turns."},
            "characters": {"choice": ["Tom"]}, "wardrobe": {"text": "Sage-green T-shirt."},
            "location": {"choice": ["Forest road"]}, "angle": {"choice": ["From behind"]},
            "size": {"choice": ["Medium"]}, "objects": {"text": "*Tom's phone"},
            "time_light": {"choice": ["Cold overcast daylight"]}}, "LTX")

    def by_id(self):
        return {n["id"]: n for n in self.studio.needs(self.shot)["needs"]}

    def test_needs_follow_the_plan_with_recipes_and_blocking(self):
        data = self.studio.needs(self.shot)
        needs = {n["id"]: n for n in data["needs"]}
        self.assertEqual(list(needs), ["character:Tom:sheet", "character:Tom:back", "location:road:tom_on_the_road",
                                       "prop:Tom_s_phone:main", "frame:Tom_on_the_road:first", "frame:Tom_on_the_road:last"])
        self.assertEqual(needs["character:Tom:sheet"]["status"], "ready")
        back = needs["character:Tom:back"]
        self.assertEqual((back["status"], back["refs"], back["aspect"]), ("missing", ["library:characters/Tom.png"], "1:1"))
        self.assertIn("from directly behind", back["prompt"])
        view = needs["location:road:tom_on_the_road"]
        self.assertEqual((view["status"], view["refs"], view["aspect"]), ("missing", ["library:locations/road/views/front.png"], "16:9"))
        self.assertEqual([o["id"] for o in view["options"]], ["location:road:front"])
        first = needs["frame:Tom_on_the_road:first"]
        self.assertEqual(first["status"], "blocked")
        self.assertIn("Tom · back view", first["waits"])
        self.assertEqual((data["ready"], data["total"], data["open"]), (1, 6, 5))

    def test_shot_and_library_jobs_stage_the_selected_references_in_order(self):
        names = [f"ref_{index}.png" for index in reversed(range(10))]
        for name in names:
            picture(self.root / "in" / name, (90, 120, 90))
        refs = [f"input:{name}" for name in names]
        self.studio.pipeline = Mock()
        self.studio.pipeline.require.return_value = {
            "generator": "7", "save_node": "4", "workflow": {}, "api": {
                "7": {"class_type": "GeminiNanoBanana3", "inputs": {"prompt": "", "seed": 1}},
                "4": {"class_type": "SaveImage", "inputs": {"images": ["7", 0], "filename_prefix": "old"}},
            },
        }
        self.studio.director.bridge = Mock(selected="native-window")
        self.studio.director.stage_jobs = AsyncMock()
        argc = (self.shot, "character:Tom:back", 1)
        with self.assertRaisesRegex(BlockedError, "up to 10"):
            asyncio.run(self.studio.generate(*argc, refs=refs + ["input:extra.png"]))
        with self.assertRaisesRegex(BlockedError, "missing"):
            asyncio.run(self.studio.generate_library("character", "Tom", "new", "", 1, refs=["input:missing.png"]))
        self.studio.director.bridge.prepare.assert_not_called()

        asyncio.run(self.studio.generate(*argc, refs=refs))
        asyncio.run(self.studio.generate_library("character", "Tom", "new", "", 1, refs=refs))
        for prepared in self.studio.director.bridge.prepare.call_args_list:
            job, api, _ = prepared.args
            self.assertEqual((job["refs"], job["client_id"], job["model"]), (refs, "native-window", "Nano Banana 3"))
            self.assertEqual([api[api["7"]["inputs"][f"images.image_{i}"][0]]["inputs"]["image"]
                              for i in range(1, 11)], names)
        self.assertEqual(self.studio.director.stage_jobs.await_count, 2)
        thumbnails, captions = self.studio.write_material(refs)
        self.assertEqual(captions, names)
        self.assertEqual(len(thumbnails), 10)
        self.assertEqual(self.studio.library_target("character", "Tom", "new", refs=[])["refs"], [])

    def test_partial_reference_roles_follow_tokens_in_the_prompt_only(self):
        for name in ("face", "clasp", "sleeve", "jacket"):
            picture(self.root / "in" / f"{name}.png", (50, 80, 120))
        roles = {"input:face.png": "identity", "input:clasp.png": "accessory",
                 "input:sleeve.png": "fabric", "input:jacket.png": "costume"}
        refs = list(reversed(roles))
        images, captions = self.studio.write_material(refs, roles)
        self.assertEqual(images, self.studio.write_material(refs)[0])
        request = self.studio.write_request("Last frame", "frame", "", "Over the shoulder.", captions, "", "")
        for i, token in enumerate(refs, 1):
            caption = next(line for line in request.splitlines() if line.startswith(f"- image {i}:"))
            self.assertIn(token.split(":")[1], caption)
            self.assertIn(assets.REFERENCE_ROLES[roles[token]], caption)
        for bad in (["costume"], {"input:missing.png": "fabric"}, {refs[0]: "invent"}, {refs[0]: []}):
            with self.assertRaises(BlockedError):
                self.studio.write_material(refs, bad)

    def test_the_chosen_image_model_and_the_references_decide_the_workflow(self):
        picture(self.root / "in" / "road.png", (90, 120, 90))
        self.studio.pipeline = Mock()
        self.studio.pipeline.require.return_value = {
            "generator": "7", "save_node": "4", "workflow": {}, "api": {
                "7": {"class_type": "GeminiNanoBanana3", "inputs": {"prompt": "", "seed": 1}},
                "4": {"class_type": "SaveImage", "inputs": {"images": ["7", 0], "filename_prefix": "old"}}}}
        self.studio.director.bridge = Mock(selected="native-window")
        self.studio.director.stage_jobs = AsyncMock()
        for engine, refs, role in ((None, ["input:road.png"], "image"), ("nano_banana", [], "image"),
                                   ("ideogram", [], "image_ideogram"), ("ideogram", ["input:road.png"], "image_ideogram_edit")):
            with self.subTest(engine=engine, refs=refs):
                asyncio.run(self.studio.generate(self.shot, "character:Tom:back", 1, refs=refs, engine=engine))
                self.studio.pipeline.require.assert_called_with(role)
                asyncio.run(self.studio.generate_library("character", "Tom", "new", "", 1, refs=refs, engine=engine))
                self.studio.pipeline.require.assert_called_with(role)
        with Image.open(self.root / "in" / "road.png") as image:
            self.assertEqual(self.studio._sizes(["input:road.png"]), [image.size])

        ok = {"problems": [], "paid": [], "file": "x.json"}
        broken = {**ok, "problems": [{"level": "error", "text": "No model.", "fix": "Download it."}]}
        self.studio.pipeline.check.side_effect = lambda role: {
            "image": {**ok, "paid": ["GeminiNanoBanana3"]}, "image_ideogram": ok, "image_ideogram_edit": broken,
            "image_seedream": {**ok, "paid": ["ByteDanceSeedreamNodeV3"]}}[role]
        self.assertEqual(self.studio.engines(), [
            {"id": "nano_banana", "label": "Nano Banana 3", "paid": True, "text_problem": None, "edit_problem": None},
            {"id": "seedream", "label": "Seedream 5.5", "paid": True, "text_problem": None, "edit_problem": None},
            {"id": "ideogram", "label": "Ideogram 4.6", "paid": False, "text_problem": None,
             "edit_problem": "No model. Download it."}])

    def test_finished_job_becomes_candidates_and_approval_files_it_in_the_library(self):
        picture(self.root / "out/Director/assets/a_00001_.png", (10, 200, 10))
        job = {"shot_id": self.shot, "need": "character:Tom:back", "params": {"seed": 5, "prompt": "back view"},
               "refs": ["library:characters/Tom.png"]}
        self.studio.finished(job, ["Director/assets/a_00001_.png", "Director/assets/gone.png"])
        need = self.by_id()["character:Tom:back"]
        self.assertEqual(need["status"], "candidate")
        self.assertEqual(len(need["candidates"]), 1)  # the missing file is not offered
        self.assertEqual(need["candidates"][0]["token"], "output:Director/assets/a_00001_.png")
        after = self.studio.approve(self.shot, "character:Tom:back", need["candidates"][0]["id"])
        need = {n["id"]: n for n in after["needs"]}["character:Tom:back"]
        self.assertEqual((need["status"], need["token"]), ("ready", "library:characters/Tom_back.png"))
        entry = self.studio.library()["characters"]["Tom"]
        self.assertEqual(entry["path"], "reference_images/characters/Tom.png")       # the supplied sheet is untouched
        back = entry["variants"]["back"]
        self.assertEqual((back["status"], back["made_for"], back["built_from"], back["seed"]),
                         ("approved", "Tom on the road", ["reference_images/characters/Tom.png"], 5))
        self.assertEqual(entry["used_in"], ["Tom on the road"])
        with Image.open(self.root / "reference_images/characters/Tom_back.png") as filed:
            self.assertEqual(filed.getpixel((5, 5)), (10, 200, 10))
        self.studio.discard(self.shot, "character:Tom:back", need["candidates"][0]["id"])
        self.assertEqual(self.by_id()["character:Tom:back"]["candidates"], [])
        with self.assertRaises(KeyError):
            self.studio.approve(self.shot, "character:Tom:back", "nope")

    def test_adopting_an_image_uses_library_items_as_is_and_files_others_without_overwriting(self):
        used = self.studio.use_variant(self.shot, "location:road:tom_on_the_road", "location:road:front")
        view = {n["id"]: n for n in used["needs"]}["location:road:tom_on_the_road"]
        self.assertEqual((view["status"], view["chosen"]), ("ready", "location:road:front"))
        picture(self.root / "in/phone.png", (200, 10, 10))
        self.studio.adopt(self.shot, "prop:Tom_s_phone:main", "input:phone.png")
        prop = self.studio.library()["props"]["Tom_s_phone"]
        self.assertEqual((prop["status"], prop["path"]), ("provided", "reference_images/props/Tom_s_phone.png"))
        picture(self.root / "in/sheet2.png", (1, 2, 3))
        self.studio.adopt(self.shot, "character:Tom:sheet", "input:sheet2.png")
        with Image.open(self.root / "reference_images/characters/Tom.png") as original:
            self.assertEqual(original.getpixel((5, 5)), (90, 120, 90))  # the supplied sheet is kept
        self.assertEqual(len(self.studio.library()["characters"]["Tom"]["variants"]), 1)

    def test_invalid_replacement_leaves_the_approved_reference_readable(self):
        need = {"kind": "frame", "asset": "shot_fixture", "variant": "first", "title": "First frame"}
        valid = self.root / "valid.png"
        invalid = self.root / "broken.png"
        Image.new("RGB", (4, 4), (255, 0, 0)).save(valid)
        invalid.write_bytes(b"not an image")
        variant = self.studio._file_into_library("Shot", need, valid, "approved", {})
        original, _ = self.studio.resolve(variant)
        with self.assertRaises(OSError):
            self.studio._file_into_library("Shot", need, invalid, "approved", {})
        self.assertEqual(self.studio.resolve(variant)[0], original)
        with Image.open(self.root / original["path"]) as image:
            self.assertEqual(image.getpixel((0, 0)), (255, 0, 0))

    def test_prop_variants_and_replacements_keep_the_prior_bytes(self):
        need = {"kind": "prop", "asset": "phone", "variant": "main", "title": "Phone"}
        red, green = self.root / "red.png", self.root / "green.png"
        Image.new("RGB", (4, 4), (255, 0, 0)).save(red)
        Image.new("RGB", (4, 4), (0, 255, 0)).save(green)
        original = self.studio._file_into_library("Library", need, red, "approved", {})
        damaged = self.studio._file_into_library("Library", {**need, "variant": "damaged"}, green, "approved", {})
        default, _ = self.studio.resolve(original)
        variant, _ = self.studio.resolve(damaged)
        self.assertNotEqual(default["path"], variant["path"])
        self.studio._file_into_library("Library", {**need, "variant": "damaged"}, red, "approved", {})
        newer, _ = self.studio.resolve(damaged)
        self.assertNotEqual(newer["path"], variant["path"])
        with Image.open(self.root / variant["path"]) as image:
            self.assertEqual(image.getpixel((0, 0)), (0, 255, 0))

    def test_frames_unblock_when_everything_else_is_ready_and_feed_the_take_setup(self):
        picture(self.root / "in/back.png", (5, 5, 5))
        picture(self.root / "in/phone.png", (5, 5, 5))
        picture(self.root / "in/first.png", (9, 9, 9))
        self.studio.adopt(self.shot, "character:Tom:back", "input:back.png")
        self.studio.use_variant(self.shot, "location:road:tom_on_the_road", "location:road:front")
        self.studio.adopt(self.shot, "prop:Tom_s_phone:main", "input:phone.png")
        first = self.by_id()["frame:Tom_on_the_road:first"]
        self.assertEqual(first["status"], "missing")
        # the road was chosen from another view, so it comes last: image 1 would hold that view's camera
        self.assertEqual(first["refs"], ["library:characters/Tom.png", "library:characters/Tom_back.png",
                                         "library:props/Tom_s_phone.png", "library:locations/road/views/front.png"])
        # the approved object the plan names is a reference of the frame too, and the prompt says which image it is
        self.assertIn("Tom is the person in images 1 and 2", first["default_prompt"])
        self.assertIn("Tom's phone is the object in image 3", first["default_prompt"])
        self.assertTrue(first["default_prompt"].startswith("A new photograph, "))
        self.assertIn("Image 4 shows only the materials and fittings of this place", first["default_prompt"])
        self.assertIn("no writing except on the objects shown", first["default_prompt"])
        self.studio.adopt(self.shot, "frame:Tom_on_the_road:first", "input:first.png")
        setup = self.studio.setup_images(self.shot)
        self.assertEqual(setup["first"]["token"], "library:frames/Tom_on_the_road/first.png")
        self.assertIsNone(setup["last"])
        self.assertEqual(len(setup["references"]), 4)
        catalog = {a["id"]: a for a in self.studio.catalog()}
        self.assertEqual([v["label"] for v in catalog["character:Tom"]["variants"]], ["sheet", "back"])
        self.assertIn("frame:Tom_on_the_road", catalog)

    def test_a_view_made_for_this_shot_stays_image_1_and_keeps_its_camera(self):
        picture(self.root / "in/view.png", (5, 5, 5))
        self.studio.adopt(self.shot, "location:road:tom_on_the_road", "input:view.png")
        first = self.by_id()["frame:Tom_on_the_road:first"]
        self.assertEqual(first["refs"], ["library:locations/road/views/tom_on_the_road.png", "library:characters/Tom.png"])
        self.assertIn("Image 1 shows this place from the camera position of this shot", first["default_prompt"])
        self.assertNotIn("A new photograph", first["default_prompt"])

    def test_a_place_without_people_is_a_new_photograph_when_its_view_is_from_elsewhere(self):
        shot_answers = self.plans.load(self.shot)["answers"]
        self.plans.save(self.shot, {**{key: {} for key in shot_answers}, "location": {"choice": ["Forest road"]},
                                    "visible": {"text": "The open gate at the end of the road"}}, "LTX")
        self.studio.use_variant(self.shot, "location:road:tom_on_the_road", "location:road:front")
        first = self.by_id()["frame:Tom_on_the_road:first"]
        self.assertEqual(first["refs"], ["library:locations/road/views/front.png"])
        self.assertTrue(first["default_prompt"].startswith("A new photograph, "))
        self.assertIn("No people are in the picture", first["default_prompt"])
        self.assertIn("In the frame: The open gate at the end of the road.", first["default_prompt"])
        self.assertIn("Image 1 shows only the materials and fittings of this place", first["default_prompt"])

    def test_a_new_camera_position_is_described_and_the_persons_own_words_stay(self):
        def words(angle):
            return assets.recipe("frame", which="first", place_image=2, new_camera=True, cast=[("Tom", [1])], angle=angle,
                                 state="Tom waits").split(". ")[0]
        self.assertIn("looks steeply down from high above", words("High"))
        self.assertIn("behind the main person", words("From behind"))
        self.assertIn("High, from the ceiling corner; the camera looks steeply down", words("High, from the ceiling corner"))
        self.assertTrue(words("Through the yellow window").endswith("Through the yellow window"))   # not "low"

    def test_a_frame_prompt_saved_before_the_new_order_keeps_the_images_it_numbers(self):
        frame, road = "frame:Tom_on_the_road:first", "library:locations/road/views/front.png"
        self.studio.use_variant(self.shot, "location:road:tom_on_the_road", "location:road:front")
        state = self.studio._state(self.shot)
        state[frame] = {"prompt": "Image 1 is the road, image 2 is Tom."}          # as an older Director saved it
        self.studio._save_state(self.shot, state)
        self.assertEqual(self.by_id()[frame]["refs"][0], road)
        self.assertEqual(self.by_id()["frame:Tom_on_the_road:last"]["refs"][-1], road)
        self.studio.set_prompt(self.shot, frame, "Image 1 is the road at night, image 2 is Tom.")
        self.assertEqual(self.by_id()[frame]["refs"][0], road)                     # edited, the numbers still hold
        self.studio.set_prompt(self.shot, frame, None)
        self.assertEqual(self.by_id()[frame]["refs"][-1], road)
        self.studio.set_prompt(self.shot, frame, "Image 1 is Tom, image 2 is the road.")
        self.studio.set_prompt(self.shot, frame, "Image 1 is Tom at dusk, image 2 is the road.")
        self.assertEqual(self.by_id()[frame]["refs"][-1], road)

    def test_neighbouring_shots_approved_take_is_offered_as_a_frame(self):
        nxt = self.inbox.add_shot("The house")["id"]
        self.assertIsNone(self.by_id()["frame:Tom_on_the_road:last"]["handoff"])
        record = {"sha256": "ab" * 32, "name": "house_00001_.mp4", "path": "x", "rel": "x", "modified": "2026-12-06T10:00:00",
                  "decision": "approved", "decided_at": "2026-12-06T10:05:00", "shot_id": nxt}
        self.inbox.db.data["takes"][record["sha256"]] = record
        picture(self.inbox.review_dir(record) / "frames" / "first.jpg", (7, 7, 7))
        picture(self.inbox.review_dir(record) / "frames" / "last.jpg", (8, 8, 8))
        offer = self.by_id()["frame:Tom_on_the_road:last"]["handoff"]
        self.assertEqual((offer["frame"], offer["shot"], offer["take"]), ("first", "2 \u00b7 The house", "house_00001_.mp4"))
        self.assertIsNone(self.by_id()["frame:Tom_on_the_road:first"]["handoff"])  # nothing before shot 1
        later = {n["id"]: n for n in self.studio.needs(nxt)["needs"]}
        self.assertEqual(sorted(later), ["frame:The_house:first", "frame:The_house:last"])
        self.assertIsNone(later["frame:The_house:first"]["handoff"])               # shot 1 has no approved take
        self.studio.adopt(self.shot, "frame:Tom_on_the_road:last", offer["token"])
        filed = self.root / "reference_images/frames/Tom_on_the_road/last.png"
        with Image.open(filed) as image:
            self.assertEqual(image.getpixel((5, 5)), (7, 7, 7))

    def test_library_targets_candidates_and_approval(self):
        target = self.studio.library_target("character", "tom", "Profile Left", "in full profile facing left")
        self.assertEqual((target["id"], target["refs"], target["aspect"]),
                         ("character:Tom:profile_left", ["library:characters/Tom.png"], "1:1"))
        self.assertIn("in full profile facing left", target["prompt"])
        fresh = self.studio.library_target("location", "Clinic corridor", "toward door", "a long tiled corridor")
        self.assertEqual((fresh["id"], fresh["refs"]), ("location:clinic_corridor:toward_door", []))
        self.assertIn("Empty environment plate", fresh["prompt"])
        with self.assertRaises(KeyError):
            self.studio.library_target("frame", "x", "y")
        with self.assertRaises(KeyError):
            self.studio.library_target("prop", "", "main")
        picture(self.root / "out/lib_00001_.png", (30, 60, 90))
        job = {"scope": "library", "shot_id": None, "need": target["id"], "status": "done",
               "params": {"seed": 3, "prompt": "p"}, "refs": target["refs"]}
        self.studio.finished(job, ["lib_00001_.png"])
        work = self.studio.library_work()["character:Tom"]
        self.assertEqual((len(work["candidates"]), work["candidates"][0]["variant"]), (1, "profile_left"))
        after = self.studio.decide_library(target["id"], work["candidates"][0]["id"], True)
        self.assertEqual(after["work"], {})
        entry = self.studio.library()["characters"]["Tom"]["variants"]["profile_left"]
        self.assertEqual((entry["status"], entry["made_for"], entry["built_from"]),
                         ("approved", "Library", ["reference_images/characters/Tom.png"]))
        self.assertNotIn("used_in", self.studio.library()["characters"]["Tom"])
        self.studio.finished(job, ["lib_00001_.png"])
        left = self.studio.library_work()["character:Tom"]["candidates"][0]
        self.studio.decide_library(target["id"], left["id"], False)
        self.assertEqual(self.studio.library_work(), {})

    def test_assistant_request_for_an_image_prompt(self):
        need = self.by_id()["character:Tom:back"]
        files, captions = self.studio.write_material(need["refs"])
        self.assertEqual((len(files), captions), (1, ["characters/Tom.png"]))
        text = self.studio.write_request(need["title"], need["kind"], need["why"], need["prompt"], captions,
                                         "## Camera\n- Angle: From behind", "make it colder")
        for part in ("Tom \u00b7 back view (character)", "image 1: characters/Tom.png", "Invent no story facts",
                     "make it colder", "== Current prompt (improve it) ==", "from directly behind", "- Angle: From behind"):
            self.assertIn(part, text)
        self.assertNotIn("image guidance", text)     # nothing is announced when no skill text was found
        guided = self.studio.write_request(need["title"], need["kind"], need["why"], need["prompt"], captions,
                                           "## Camera\n- Angle: From behind", "make it colder",
                                           [{"file": "skills/still-prompt-composition/SKILL.md",
                                             "text": "Stand to one side of the doorway."}])
        for part in ("apply the image guidance at the end", "== Image guidance ==",
                     "### skills/still-prompt-composition/SKILL.md", "Stand to one side of the doorway."):
            self.assertIn(part, guided)
        self.assertLess(guided.index("== Shot plan =="), guided.index("== Image guidance =="))


if __name__ == "__main__":
    unittest.main()
