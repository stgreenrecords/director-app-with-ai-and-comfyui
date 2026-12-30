"""The loop that looks for a take whose description matches its prompt. Nothing is generated: ComfyUI, the local
models and the assistant are stand-ins.

    .venv/Scripts/python.exe tests/test_loop.py
"""
import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP / "server"))

import evidence  # noqa: E402
import loop  # noqa: E402
import prompting  # noqa: E402

NAMES = ["gemma4_e2b_it_bf16.safetensors", "gemma4_e2b_it_int8_convrot.safetensors", "qwen3vl_8b_int8_convrot.safetensors",
         "qwen3vl_4b_bf16.safetensors", "t5xxl.safetensors"]
NODES = {"TextGenerateV2": {}, "LoadVideo": {}, "GetVideoComponents": {}, "ImageFromBatch": {}, "PreviewAny": {},
         "CLIPLoader": {"input": {"required": {"clip_name": [NAMES]}}}}
MEASURED = {"frames": 73, "fps": 24.0, "seconds": 3.04, "width": 1280, "height": 704, "sound": True,
            "camera": {"zoom": 0.2, "right": 0.0, "down": 0.0}}


def beat(status, cause=""):
    return {"beat": "The fifth line ends with the word knife", "status": status, "observed": "seen", "cause": cause}


def verdict(beats, revised="", checks=None):
    return {"beats": beats, "defects": [], "summary": "s", "revised_prompt": revised, "changed": "one sentence" if revised else "",
            "checks": checks or []}


class EvidenceTests(unittest.TestCase):
    def test_legacy_baseline_only_measures_prompt_coverage(self):
        half = [beat(s) for s in ("OBSERVED", "UNKNOWN", "UNKNOWN", "OBSERVED")]
        self.assertEqual(loop.result_of(verdict(half)), "passed")
        # A prompt can omit the central event, leaving only two easily observed objects.
        objects = [dict(beat("OBSERVED"), beat=name) for name in ("Hand", "Lamp")]
        self.assertEqual(loop.result_of(verdict(objects)), "passed")
        self.assertEqual(loop.result_of(verdict([dict(beat("ACCEPTED"), beat="Intentional silhouette")])), "passed")

    def test_frames_always_include_the_first_and_the_last(self):
        self.assertEqual(evidence.pick_frames(73), [0, 10, 21, 31, 41, 51, 62, 72])
        self.assertEqual(evidence.pick_frames(3), [0, 1, 2])
        self.assertEqual(evidence.pick_frames(1), [0])
        self.assertEqual(evidence.pick_frames(0), [])

    def test_camera_movement_is_said_in_words(self):
        self.assertIn("stays fixed", evidence.camera_text({"zoom": 0.6, "right": -0.1, "down": 0.0}))
        moved = evidence.camera_text({"zoom": 15.7, "right": -0.9, "down": 5.6})
        self.assertIn("moves closer", moved)
        self.assertIn("15.7 % larger", moved)
        self.assertIn("slides down by 5.6 %", moved)
        self.assertNotIn("slides left", moved)                      # under the threshold
        self.assertIn("pulls back", evidence.camera_text({"zoom": -8.0, "right": 0.0, "down": 0.0}))
        self.assertIn("could not be measured", evidence.camera_text(None))
        # things that slide or appear while no camera move is measured: the scene is reported as not still
        self.assertIn("do not line up", evidence.camera_text({"zoom": -0.7, "right": 0.6, "down": -0.4, "changed": True}))
        self.assertIn("moves closer", evidence.camera_text({"zoom": 15.7, "right": 0.0, "down": 0.0, "changed": False}))

    def test_installed_models_are_chosen_by_what_each_is_good_at(self):
        chosen = evidence.choose_models(NAMES)
        self.assertEqual(chosen, {"vision": "qwen3vl_8b_int8_convrot.safetensors",
                                  "speech": "gemma4_e2b_it_int8_convrot.safetensors", "problem": None})
        self.assertEqual(evidence.choose_models(NAMES, vision="qwen3vl_4b_bf16.safetensors")["vision"], "qwen3vl_4b_bf16.safetensors")
        none = evidence.choose_models(["t5xxl.safetensors"])
        self.assertIsNone(none["vision"])
        self.assertIn("No local vision model", none["problem"])

    def test_the_job_asks_open_questions_about_chosen_frames_and_reads_the_sound(self):
        checks = evidence.clean_checks([{"about": "the knives", "question": "Count the knife handles one by one.", "frames": "first"},
                                        {"about": "", "question": "  "}, {"about": "end", "question": "What does the hand hold?", "frames": "odd"}])
        self.assertEqual([(c["id"], c["frames"]) for c in checks], [("c1", "first"), ("c2", "all")])
        api, holds = evidence.graph("P/shots/06/LTX_00001_.mp4", 73, evidence.choose_models(NAMES), checks, True)
        self.assertEqual(api["load"]["inputs"]["file"], "P/shots/06/LTX_00001_.mp4 [output]")
        self.assertEqual([api[f"frame{i}"]["inputs"]["batch_index"] for i in range(8)], [0, 10, 21, 31, 41, 51, 62, 72])
        self.assertEqual(len([k for k in api["ask_general"]["inputs"] if k.startswith("images.image")]), 8)
        self.assertEqual(api["ask_c1"]["inputs"]["images.image1"], ["frame0", 0])
        self.assertNotIn("images.image2", api["ask_c1"]["inputs"])
        self.assertEqual(api["ask_speech"]["inputs"]["audios.audio1"], ["parts", 1])
        self.assertEqual(api["speech"]["inputs"]["clip_name"], "gemma4_e2b_it_int8_convrot.safetensors")
        self.assertEqual(holds, {"out_general": "general", "out_c1": "c1", "out_c2": "c2", "out_speech": "speech"})
        silent, held = evidence.graph("x.mp4", 73, evidence.choose_models(NAMES), [], False)
        self.assertNotIn("ask_speech", silent)
        answers = evidence.read_answers({"out_general": {"text": ["A hand ", "writes."]}, "out_c1": {"text": ["4"]}, "other": {}}, holds)
        self.assertEqual(answers, {"general": "A hand writes.", "c1": "4"})
        text = evidence.as_text(MEASURED, checks, {**answers, "speech": "I didn't do that, Mom."}, evidence.choose_models(NAMES))
        for part in ("3.04 s", "stays fixed", "A hand writes.", "[c1] about: the knives", "answer: 4", "[c2]", "no answer",
                     "I didn't do that, Mom."):
            self.assertIn(part, text)
        # the description always opens with what happens and what is said, in that order
        happens, said = text.index("== What happens in the take"), text.index("== What is said in the take")
        self.assertTrue(0 == happens < text.index("A hand writes.") < said < text.index("I didn't do that, Mom.") < text.index("== Measured"))
        parts = evidence.described({**MEASURED, "sound": False}, {"general": "A door closes."})
        self.assertEqual((parts["happens"], parts["said"]), ("A door closes.", "The take has no sound."))
        self.assertIn("not transcribed", evidence.described(MEASURED, {"general": "x"})["said"])

    def test_a_question_about_something_small_is_put_to_an_enlarged_part_of_the_frame(self):
        checks = evidence.clean_checks([
            {"about": "the gap", "question": "Is the row of folders unbroken?", "frames": "first_last", "region": "bottom_right"},
            {"about": "the room", "question": "What room is this?", "frames": "first", "region": "somewhere"},
            {"about": "the label", "question": "Copy the label.", "frames": "last"}])
        self.assertEqual([c["region"] for c in checks], ["bottom_right", "whole", "whole"])
        api, _ = evidence.graph("x.mp4", 73, evidence.choose_models(NAMES), checks, False, (1280, 704))
        self.assertEqual(api["frame0_bottom_right_0_cut"], {"class_type": "ImageCropV2", "inputs": {
            "image": ["frame0", 0], "crop_region": {"x": 563, "y": 309, "width": 717, "height": 395}}})
        self.assertEqual(api["frame0_bottom_right_0"]["inputs"], {"image": ["frame0_bottom_right_0_cut", 0], "upscale_method": "lanczos", "scale_by": 2.0})
        # a question about all eight frames gets parts no larger than a whole frame, so the job fits in memory
        wide, _ = evidence.graph("x.mp4", 73, evidence.choose_models(NAMES), evidence.clean_checks(
            [{"about": "the face", "question": "Where do the eyes point?", "frames": "all", "region": "right"}]), False, (1280, 704))
        self.assertEqual((wide["frame3_right_1"]["inputs"]["scale_by"], wide["ask_c1"]["inputs"]["images.image8"]), (1.31, ["frame7_right_1", 0]))
        self.assertEqual((api["ask_c1"]["inputs"]["images.image1"], api["ask_c1"]["inputs"]["images.image2"]),
                         (["frame0_bottom_right_0", 0], ["frame7_bottom_right_0", 0]))
        self.assertIn("the lower right part of the picture, enlarged, in the first and the last frame", api["ask_c1"]["inputs"]["prompt"])
        self.assertEqual(api["ask_c2"]["inputs"]["images.image1"], ["frame0", 0])          # the whole frame, as before
        self.assertEqual(api["ask_general"]["inputs"]["images.image1"], ["frame0", 0])
        text = evidence.as_text({"seconds": 3.0, "frames": 73, "fps": 24, "width": 1280, "height": 704, "sound": False, "camera": None},
                                checks, {"general": "g", "c1": "There is a dark gap."}, evidence.choose_models(NAMES))
        self.assertIn("question (the lower right part of the picture, enlarged, in the first and the last frame, in that order)", text)
        # without the take's size, or on a ComfyUI without the crop node, every question still gets whole frames
        plain, _ = evidence.graph("x.mp4", 73, evidence.choose_models(NAMES), checks, False)
        self.assertEqual(plain["ask_c1"]["inputs"]["images.image1"], ["frame0", 0])
        self.assertFalse(any(node["class_type"] == "ImageCropV2" for node in plain.values()))
        rules = "\n".join(prompting.CHECK_RULES)
        self.assertIn("In `region` choose the part of the picture", rules)
        self.assertIn("Do not ask whether it moved", rules)
        self.assertEqual(prompting.CHECKS_SCHEMA["properties"]["checks"]["items"]["required"], ["about", "question", "frames", "region"])

    def test_a_thing_that_shows_up_for_a_moment_is_found_and_shown_up_close(self):
        import numpy as np
        rng = np.random.default_rng(1)
        still = rng.integers(60, 90, (704, 1280)).astype(np.uint8)
        frames = [still.copy() for _ in range(48)]
        self.assertEqual(evidence.brief_changes(frames, 24), [])
        self.assertEqual(evidence.brief_changes(frames[:2], 24), [])
        nudged = [np.roll(still, i % 5, axis=1) for i in range(48)]               # the picture trembles: not a change
        self.assertEqual(evidence.brief_changes(nudged, 24), [])
        for i in range(12, 25):
            frames[i][420:440, 730:742] = 255                                    # a small light, for half a second
        place, = evidence.brief_changes(frames, 24)
        self.assertEqual((place["change"], place["x"], place["y"], place["from"], place["to"]), ("brighter", .57, .61, .5, 1.0))
        self.assertTrue(12 <= place["frame"] <= 24)
        kept = [still.copy() for _ in range(48)]
        for i in range(12, 48):
            kept[i][420:440, 730:742] = 255                                      # it stays to the end: the last frame has it
        self.assertEqual(evidence.brief_changes(kept, 24), [])
        said = evidence.brief_text([place])
        self.assertEqual((evidence.where(.5, .5), evidence.where(.9, .9)), ("middle of the picture", "lower right of the picture"))
        self.assertIn("57 % from the left, 61 % from the top", said)
        self.assertIn("from 0.5 s to 1 s", said)
        self.assertIn("none found", evidence.brief_text([]))
        # the model sees that place at the start, at that moment and at the end, and is not told what was measured
        api, holds = evidence.graph("x.mp4", 48, evidence.choose_models(NAMES), [], False, (1280, 704), [place] * 5)
        self.assertEqual([k for k in holds.values() if k.startswith("brief")], ["brief1", "brief2"])
        asked = api["ask_brief1"]["inputs"]
        self.assertEqual([asked[f"images.image{i}"] for i in (1, 2, 3)], [["brief1_start", 0], ["brief1_then", 0], ["brief1_end", 0]])
        self.assertEqual([api[f"brief1_{m}_frame"]["inputs"]["batch_index"] for m in ("start", "then", "end")], [0, place["frame"], 47])
        area = api["brief1_then_cut"]["inputs"]["crop_region"]
        self.assertTrue(area["x"] < 730 and area["x"] + area["width"] > 742 and area["y"] < 420 and area["y"] + area["height"] > 440)
        self.assertNotIn("light", asked["prompt"])
        plain, _ = evidence.graph("x.mp4", 48, evidence.choose_models(NAMES), [], False, None, [place])   # no crop node
        self.assertNotIn("ask_brief1", plain)
        measured = {"seconds": 2.0, "frames": 48, "fps": 24, "width": 1280, "height": 704, "sound": False, "camera": None, "brief": [place]}
        text = evidence.as_text(measured, [], {"general": "g", "brief1": "A white light beside the hand."}, evidence.choose_models(NAMES))
        self.assertIn("[place 1] A white light beside the hand.", text)
        self.assertIn("Brief changes, present neither in the first nor in the last frame", text)
        old = {k: v for k, v in measured.items() if k != "brief"}                 # measured before this existed
        self.assertNotIn("Brief changes", evidence.as_text(old, [], {"general": "g"}, evidence.choose_models(NAMES)))

    def test_the_local_model_is_never_shown_the_prompt(self):
        api, _ = evidence.graph("x.mp4", 73, evidence.choose_models(NAMES), [], True)
        self.assertNotIn("revised", json.dumps(api))
        request = prompting.checks_request("The last word is knife.", "LTX")
        self.assertIn("Never put the expected answer into a question", request)


class RequestTests(unittest.TestCase):
    def test_the_comparison_is_text_only_and_keeps_causes_to_mismatches(self):
        request = prompting.match_request("PROMPT TEXT", "LTX", "EVIDENCE TEXT", [{"round": 1, "changed": "the ending", "mismatches": ["the word"]}],
                                          [{"file": "ltx.md", "text": "GUIDE"}])
        for part in ("PROMPT TEXT", "EVIDENCE TEXT", "Round 1: changed: the ending", "GUIDE", "You cannot see the take",
                     "Give no approval"):
            self.assertIn(part, request)
        clean = prompting.clean_match({"beats": [{"beat": "a", "status": "mismatch", "observed": "o", "cause": "IMAGE"},
                                                {"beat": "b", "status": "observed", "observed": "o", "cause": "prompt"},
                                                {"beat": "c", "status": "odd", "observed": "o"}],
                                      "defects": ["", "garbled writing"], "revised_prompt": " new ", "changed": "x"})
        self.assertEqual([(b["status"], b["cause"]) for b in clean["beats"]],
                         [("MISMATCH", "image"), ("OBSERVED", ""), ("UNKNOWN", "")])
        self.assertEqual((clean["defects"], clean["revised_prompt"]), (["garbled writing"], "new"))
        self.assertEqual(loop.result_of({"beats": clean["beats"]}), "mismatch")
        self.assertEqual(loop.result_of({"beats": [beat("OBSERVED"), beat("UNKNOWN")]}), "passed")
        self.assertEqual(loop.result_of({"beats": [beat("OBSERVED"), beat("UNKNOWN"), beat("UNKNOWN")]}), "unclear")
        self.assertIsNone(loop.result_of(None))
        # a difference the director accepts is told to the assistant, gets its own status and does not block a pass
        allowed = prompting.match_request("P", "LTX", "E", [], [], accepted=[loop.ALLOW["small_text"], loop.ALLOW["sound"]])
        self.assertIn("Differences the director accepts in this run", allowed)
        self.assertIn("the status ACCEPTED, not MISMATCH", allowed)
        self.assertIn("Brief changes are measured reliably", request)
        self.assertIn("A face is small in a full-length or wide shot", request)
        self.assertIn("The measurement follows whatever fills the picture", request)     # a close-up moves without the camera
        self.assertNotIn("Differences the director accepts", request)
        kept = prompting.clean_match({"beats": [{"beat": "label", "status": "accepted", "observed": "blurred", "cause": "model"}]})
        self.assertEqual((kept["beats"][0]["status"], kept["beats"][0]["cause"]), ("ACCEPTED", ""))
        self.assertEqual(loop.result_of({"beats": [beat("ACCEPTED"), beat("OBSERVED")]}), "passed")
        self.assertEqual(loop.result_of({"beats": [beat("ACCEPTED"), beat("MISMATCH", "model")]}), "mismatch")


class Bridge:
    selected = "window"

    def require(self):
        pass


class Comfy:
    object_info = NODES


class Jobs:
    def __init__(self):
        self.data = []

    def save(self):
        pass


class Director:
    """Stands in for the job engine: a queued job is finished at once and handed back to the loop."""

    def __init__(self):
        self.bridge, self.comfy, self.jobs, self.lock = Bridge(), Comfy(), Jobs(), asyncio.Lock()
        self.takes, self.described, self.loops, self.cancelled, self.folder = [], [], None, [], None
        self.failing = 0

    async def queue_takes(self, inbox, shelf, body, pipeline=None):
        job = {"id": f"take{len(self.takes) + 1}", "kind": "take", "status": "queued"}
        self.takes.append(body)
        self.jobs.data.append(job)
        asyncio.get_running_loop().call_later(0.01, lambda: asyncio.ensure_future(self._take_done(job)))
        return [job]

    async def _take_done(self, job):
        rel = f"P/shots/01/NEW_{len(self.takes):05d}_.mp4"      # the stand-in writes the file, as ComfyUI would
        (self.folder / rel).parent.mkdir(parents=True, exist_ok=True)
        (self.folder / rel).write_bytes(b"x")
        job.update(status="done", outputs=[rel])
        await self.loops.on_take(job)

    async def queue_describe(self, project_id, shot_id, shot, api, holds):
        job = {"id": f"describe{len(self.described) + 1}", "kind": "describe", "status": "queued", "loop": shot_id, "holds": holds}
        self.described.append(api)
        self.jobs.data.append(job)
        asyncio.get_running_loop().call_later(0.01, lambda: asyncio.ensure_future(self._described(job)))
        return job

    async def _described(self, job):
        if self.failing:                                        # ComfyUI fails this job, as it sometimes does
            self.failing -= 1
            job.update(status="error", error="TextGenerateV2: list index out of range")
            await self.loops.on_described(job)
            return
        job.update(status="done", answers={"general": "A hand writes on a form.", "c1": "kn1fe"})
        await self.loops.on_described(job)

    async def cancel(self, job_id, project_id=None):
        self.cancelled.append(job_id)


class Assistant:
    def __init__(self, answers):
        self.answers, self.requests = list(answers), []

    def run(self, provider, request, images, schema):
        self.requests.append((request, list(images)))
        return {"data": self.answers.pop(0), "provider": provider, "model": "m"}


class Inbox:
    def __init__(self):
        self.db = type("Db", (), {"data": {"takes": {}}})()

    def sequence(self):
        return [self.sequence_shot("s1")]

    def sequence_shot(self, shot_id):
        if shot_id != "s1":
            raise KeyError(shot_id)
        return {"id": "s1", "number": 1, "name": "The hand writes"}

    def scan(self):
        pass


class Plans:
    def __init__(self, root):
        self.root = root

    def folder(self, shot_id, create=False):
        return self.root / shot_id


class Setups:
    def __init__(self):
        self.saved = {"base": "wf:video_ltx", "prompt": "ПРОМПТ", "duration": 3, "images": {"first": "a", "last": "b"}, "count": 8}

    def load(self, shot_id):
        return dict(self.saved)

    def save(self, shot_id, body):
        self.saved = dict(body)
        return self.saved


class LoopTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.director, self.setups = Director(), Setups()
        self.measure, evidence.measure = evidence.measure, lambda path: dict(MEASURED)
        self.addCleanup(lambda: setattr(evidence, "measure", self.measure))

    def build(self, answers, existing=()):
        self.assistant = Assistant(answers)

        async def english(text, provider):
            return "PROMPT ONE"
        loops = loop.TakeLoops({"comfy_output_dir": self.temp.name, "project_id": "p"}, Inbox(), Plans(Path(self.temp.name)),
                               self.setups, None, None, self.director, self.assistant, english=english,
                               guidance=lambda family: [{"file": "ltx.md", "text": "GUIDE"}])
        loops._existing_takes = lambda shot_id: [dict(item) for item in existing]
        for item in existing:                                   # a passing take is named only while its file exists
            path = Path(self.temp.name) / item["rel"]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"x")
        self.director.loops = loops
        self.director.folder = Path(self.temp.name)
        return loops

    async def finished(self, loops):
        for _ in range(600):
            state = loops.load("s1")
            if state and state["status"] != "running":
                return state
            await asyncio.sleep(0.01)
        self.fail(f"the loop did not end: {loops.load('s1')}")

    async def test_critical_unknown_is_rechecked_once_without_generation(self):
        required = ["Hand pulls the chain."]
        rid, = loop.quality.checklist("s1", required)["requirements"]
        row = dict(requirement=rid, observation="", status="unknown", quote="",
                   prompt_quote="PROMPT ONE", prompt_status="supported")
        response = dict(verdict([beat("OBSERVED")]), facts=[row])
        loops = self.build([{"checks": []}, response, response], [{"rel": "existing.mp4", "prompt": "OLD"}])
        await loops.start("s1", "codex", new_takes=8, required=required)
        state = await self.finished(loops)
        self.assertEqual(state["status"], "inspect", state.get("error"))
        self.assertEqual(state["new_takes"], 0)
        self.assertIsNone(state["passed"])
        self.assertEqual(len(self.director.described), 2)
        self.assertEqual(state["rounds"][0]["match"]["quality"]["critical_unknown"], [rid])

    async def test_existing_takes_are_checked_newest_first_and_the_one_that_passes_is_named(self):
        old = [{"rel": "P/shots/01/LTX_00003_.mp4", "prompt": "RECORDED"}, {"rel": "P/shots/01/LTX_00002_.mp4", "prompt": "RECORDED"},
               {"rel": "P/shots/01/LTX_00001_.mp4", "prompt": "RECORDED"}]
        loops = self.build([{"checks": []}, verdict([beat("MISMATCH", "model")]), verdict([beat("OBSERVED"), beat("OBSERVED")])], old)
        await loops.start("s1", "claude", new_takes=8)
        state = await self.finished(loops)
        self.assertEqual(state["status"], "matched")
        self.assertEqual(state["passed"], {"take": "P/shots/01/LTX_00002_.mp4", "round": 2})
        self.assertEqual([r["result"] for r in state["rounds"]], ["mismatch", "passed"])
        self.assertEqual(self.director.takes, [])                       # nothing was generated: an existing take passed
        self.assertEqual([w["rel"] for w in state["waiting"]], ["P/shots/01/LTX_00001_.mp4"])
        view = loops.view("s1")
        self.assertEqual(view["passed"]["name"], "LTX_00002_.mp4")
        self.assertEqual([row["passed"]["name"] for row in loops.summary()], ["LTX_00002_.mp4"])
        # the assistant got text only
        self.assertTrue(all(images == [] for _, images in self.assistant.requests))
        self.assertIn("RECORDED", self.assistant.requests[0][0])
        # a second run does not describe anything again: the take that passed still stands
        again = await loops.start("s1", "claude")
        self.assertEqual((again["status"], again["passed"]["take"], len(self.director.described)), ("matched", "P/shots/01/LTX_00002_.mp4", 2))
        skipped = await loops.start_all("claude")
        self.assertEqual(skipped, {"started": [], "skipped": [{"shot": "The hand writes", "why": "a take already passed"}]})

    async def test_new_takes_are_made_until_one_passes_and_a_corrected_prompt_is_used(self):
        old = [{"rel": "P/shots/01/old.mp4", "prompt": "RECORDED"}]
        loops = self.build([
            {"checks": [{"about": "the last word", "question": "Copy the last word letter by letter.", "frames": "last"}]},
            verdict([beat("MISMATCH", "prompt")], "PROMPT TWO", [{"about": "the last word", "question": "Copy the whole fifth line.", "frames": "last"}]),
            verdict([beat("MISMATCH", "model")]),                       # the seed went wrong: the same prompt again
            verdict([beat("OBSERVED"), beat("OBSERVED")])], old)
        await loops.start("s1", "claude", new_takes=8)
        state = await self.finished(loops)
        self.assertEqual((state["status"], state["new_takes"]), ("matched", 2))
        self.assertEqual([body["prompt"] for body in self.director.takes], ["PROMPT TWO", "PROMPT TWO"])
        self.assertEqual([body["count"] for body in self.director.takes], [1, 1])
        self.assertEqual(state["rounds"][1]["because"], "one sentence")
        self.assertNotIn("because", state["rounds"][2])
        self.assertEqual(state["passed"]["round"], 3)
        self.assertIn("Copy the whole fifth line.", self.director.described[1]["ask_c1"]["inputs"]["prompt"])
        self.assertEqual(state["rounds"][0]["happens"], "A hand writes on a form.")
        self.assertIn("not transcribed", state["rounds"][0]["said"])
        # the shot keeps its own prompt until the director takes the loop's
        self.assertEqual(self.setups.saved["prompt"], "ПРОМПТ")
        loops.adopt("s1")
        self.assertEqual(self.setups.saved["prompt"], "PROMPT TWO")
        self.assertEqual(self.setups.saved["images"], {"first": "a", "last": "b"})

    async def test_it_stops_when_the_new_takes_run_out_or_an_input_image_keeps_spoiling_takes(self):
        wrong = verdict([beat("MISMATCH", "model")])
        loops = self.build([{"checks": []}, wrong, wrong, wrong])
        await loops.start("s1", "claude", new_takes=3, first="new")
        state = await self.finished(loops)
        self.assertEqual((state["status"], state["new_takes"], len(state["rounds"]), state["passed"]), ("limit", 3, 3, None))
        self.assertEqual([body["prompt"] for body in self.director.takes], ["PROMPT ONE"] * 3)
        self.assertIsNone(loops.view("s1")["passed"])
        spoiled = verdict([beat("MISMATCH", "image")])
        self.director.takes.clear()
        loops = self.build([{"checks": []}, spoiled, spoiled, spoiled])
        await loops.start("s1", "claude", new_takes=20, first="new")
        state = await self.finished(loops)
        self.assertEqual((state["status"], len(self.director.takes)), ("not_prompt", 3))
        # takes the shot already had may come from other pictures: they do not end the run before a new take is tried
        old = [{"rel": f"P/shots/01/LTX_0000{n}_.mp4", "prompt": "RECORDED"} for n in (4, 3, 2, 1)]
        self.director.takes.clear()
        loops = self.build([{"checks": []}, spoiled, spoiled, spoiled, spoiled, verdict([beat("OBSERVED")])], old)
        await loops.start("s1", "claude", new_takes=2)
        state = await self.finished(loops)
        self.assertEqual((state["status"], len(self.director.takes), state["passed"]["round"]), ("matched", 1, 5))

    async def test_a_failure_nobody_foresaw_ends_the_run_with_its_name(self):
        loops = self.build([{"checks": []}])

        async def refuse(*args, **kwargs):
            raise RuntimeError("the workflow refused this shot")
        self.director.queue_takes = refuse
        await loops.start("s1", "claude", new_takes=2, first="new")
        state = await self.finished(loops)
        self.assertEqual((state["status"], state["error"]), ("error", "RuntimeError: the workflow refused this shot"))

    async def test_a_description_that_fails_once_is_asked_again(self):
        old = [{"rel": "P/shots/01/LTX_00001_.mp4", "prompt": "RECORDED"}]
        loops = self.build([{"checks": []}, verdict([beat("OBSERVED")])], old)
        self.director.failing = 1
        await loops.start("s1", "claude", new_takes=0)
        state = await self.finished(loops)
        self.assertEqual((state["status"], len(self.director.described)), ("matched", 2))
        loops = self.build([{"checks": []}], old)                 # it fails twice: the run ends and says why
        self.director.failing = 2
        await loops.start("s1", "claude", new_takes=0, first="recheck")
        state = await self.finished(loops)
        self.assertEqual(state["status"], "error")
        self.assertIn("could not be described", state["error"])

    async def test_accepting_a_difference_rejudges_described_takes_without_describing_them_again(self):
        old = [{"rel": "P/shots/01/LTX_00002_.mp4", "prompt": "RECORDED"}, {"rel": "P/shots/01/LTX_00001_.mp4", "prompt": "RECORDED"}]
        strict = verdict([beat("MISMATCH", "model"), beat("OBSERVED")])
        loops = self.build([{"checks": []}, strict, strict], old)
        await loops.start("s1", "claude", new_takes=0)
        state = await self.finished(loops)
        self.assertEqual((state["status"], len(self.director.described)), ("limit", 2))
        # the same takes, the same descriptions, one difference now accepted: no new description, and the newest passes
        self.assistant.answers += [{"checks": []}, verdict([beat("ACCEPTED"), beat("OBSERVED")])]
        await loops.start("s1", "claude", new_takes=0, allow=["small_text", "not a key"])
        state = await self.finished(loops)
        self.assertEqual((state["status"], state["allow"], len(self.director.described)), ("matched", ["small_text"], 2))
        self.assertEqual(state["passed"]["take"], "P/shots/01/LTX_00002_.mp4")
        self.assertIn(loop.ALLOW["small_text"], self.assistant.requests[-1][0])
        self.assertIn("A hand writes on a form.", state["rounds"][0]["evidence"])
        self.assertEqual(loops.summary()[0]["allow"], ["small_text"])
        # with the same accepted differences its result stands and nothing is compared again
        asked = len(self.assistant.requests)
        again = await loops.start("s1", "claude", new_takes=0, allow=["small_text"])
        self.assertEqual((again["status"], len(self.assistant.requests)), ("matched", asked))

    async def test_a_check_cut_off_by_a_restart_says_so_and_goes_on_from_what_it_has(self):
        old = [{"rel": "P/shots/01/LTX_00002_.mp4", "prompt": "RECORDED"}, {"rel": "P/shots/01/LTX_00001_.mp4", "prompt": "RECORDED"}]
        loops = self.build([{"checks": []}, verdict([beat("MISMATCH", "model")]), verdict([beat("MISMATCH", "model")])], old)
        await loops.start("s1", "claude", new_takes=0)
        await self.finished(loops)
        state = loops.load("s1")
        state.update(status="running", step="comparing the description with the prompt")    # as a restart would leave it
        loops._save("s1", state)
        after = self.build([{"checks": []}], old)                # a new Director: nothing is working on that check
        stale = after.load("s1")
        self.assertEqual((stale["status"], stale["step"]), ("stopped", None))
        self.assertIn("restarted", stale["reason"])
        self.assertEqual(after.summary()[0]["status"], "stopped")
        described = len(self.director.described)
        again = await after.start("s1", "claude", new_takes=0)   # both takes were compared already: nothing is redone
        self.assertEqual((again["skipped"], len(self.director.described)), ([t["rel"] for t in old], described))
        self.assertEqual((again["status"], self.director.takes), ("limit", []))     # and no take is made past the limit

    async def test_a_recheck_describes_the_takes_again_with_the_new_questions(self):
        old = [{"rel": "P/shots/01/LTX_00001_.mp4", "prompt": "RECORDED"}]
        loops = self.build([{"checks": []}, verdict([beat("MISMATCH", "model")])], old)
        await loops.start("s1", "claude", new_takes=0)
        await self.finished(loops)
        self.director.comfy.object_info = {**NODES, "ImageCropV2": {}, "ImageScaleBy": {}}
        question = {"about": "the gap", "question": "Is the row unbroken?", "frames": "first", "region": "bottom_right"}
        self.assistant.answers += [{"checks": [question]}, verdict([beat("OBSERVED")])]
        await loops.start("s1", "claude", new_takes=0, first="recheck")
        state = await self.finished(loops)
        self.assertEqual((state["status"], len(self.director.described)), ("matched", 2))
        self.assertIn("frame0_bottom_right_0", self.director.described[1])
        self.assertNotIn("frame0_bottom_right_0", self.director.described[0])
        self.assertEqual(state["rounds"][0]["asked"][0]["region"], "bottom_right")
        self.director.comfy.object_info = NODES

    async def test_takes_can_be_judged_by_the_prompt_the_shot_has_now(self):
        old = [{"rel": "P/shots/01/LTX_00002_.mp4", "prompt": "RECORDED"}, {"rel": "P/shots/01/LTX_00001_.mp4", "prompt": "RECORDED"}]
        loops = self.build([{"checks": []}, verdict([beat("MISMATCH", "model")]), verdict([beat("MISMATCH", "model")])], old)
        await loops.start("s1", "claude", new_takes=0)
        await self.finished(loops)
        asked = len(self.assistant.requests)
        self.assistant.answers += [{"checks": []}, verdict([beat("MISMATCH", "model")]), verdict([beat("OBSERVED")])]
        await loops.start("s1", "claude", new_takes=0, first="shot")
        state = await self.finished(loops)
        shot_prompt = "PROMPT ONE"          # the shot's own prompt, put into English as for a new take
        self.assertEqual([r["prompt"] for r in state["rounds"]], [shot_prompt, shot_prompt])
        self.assertTrue(all(shot_prompt in request[0] and "RECORDED" not in request[0] for request in self.assistant.requests[asked:]))
        self.assertEqual((state["status"], state["passed"]["take"], len(self.director.described)),
                         ("matched", "P/shots/01/LTX_00001_.mp4", 2))      # compared again, described only once
        self.assistant.answers += [{"checks": []}, verdict([beat("OBSERVED")])]
        await loops.start("s1", "claude", new_takes=0, first="shot_again")           # the same, with new descriptions
        state = await self.finished(loops)
        self.assertEqual((state["status"], state["rounds"][0]["prompt"], len(self.director.described)), ("matched", shot_prompt, 3))

    def test_the_queue_lists_a_job_that_describes_a_take(self):
        import director
        engine = type("Engine", (), {"jobs": type("Jobs", (), {"data": [
            {"id": "a", "kind": "take", "status": "done", "params": {"seed": 7, "duration": 3}, "label": "take"},
            {"id": "b", "kind": "describe", "status": "done", "label": "description"},           # written before the fix
            {"id": "c", "kind": "describe", "status": "queued", "label": "description", "params": {"seed": None, "duration": None}},
        ]})()})()
        listed = director.Director.take_jobs(engine)
        self.assertEqual([(job["id"], job["kind"], job["seed"], job["duration"]) for job in listed],
                         [("c", "describe", None, None), ("b", "describe", None, None), ("a", "take", 7, 3)])

    async def test_too_little_evidence_is_not_a_pass(self):
        vague = verdict([beat("UNKNOWN"), beat("UNKNOWN"), beat("OBSERVED")])
        loops = self.build([{"checks": []}, vague, verdict([beat("OBSERVED")])])
        await loops.start("s1", "claude", new_takes=4, first="new")
        state = await self.finished(loops)
        self.assertEqual([r["result"] for r in state["rounds"]], ["unclear", "passed"])
        self.assertEqual(state["passed"]["round"], 2)

    async def test_a_failed_take_or_a_missing_model_ends_with_the_reason(self):
        loops = self.build([{"checks": []}])

        async def broken(job):
            job.update(status="error", error="out of memory")
            await loops.on_take(job)
        self.director._take_done = broken
        await loops.start("s1", "claude", first="new")
        state = await self.finished(loops)
        self.assertEqual(state["status"], "error")
        self.assertIn("out of memory", state["error"])
        with self.assertRaises(loop.LoopError):
            self.director.comfy.object_info = {**NODES, "CLIPLoader": {"input": {"required": {"clip_name": [["t5.safetensors"]]}}}}
            await loops.start("s1", "claude")
        self.director.comfy.object_info = NODES
        view = loops.view("s1")
        self.assertTrue(view["ready"])
        self.assertEqual(view["models"]["vision"], "qwen3vl_8b_int8_convrot.safetensors")


if __name__ == "__main__":
    unittest.main()
