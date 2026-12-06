"""Working language: finding the interface texts, translating interface and content with the assistant in one run,
and committing only when all of it came back. A stand-in assistant is used; nothing is sent anywhere.

    .venv/Scripts/python.exe tests/test_language.py
"""
import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP / "server"))

import images  # noqa: E402
import language  # noqa: E402
import plans  # noqa: E402
import story  # noqa: E402
import takes  # noqa: E402
from store import JsonFile  # noqa: E402


class Assistant:
    """Answers a translation request by putting a mark in front of every item."""

    def __init__(self, mark="RU ", break_placeholders=False, fail_on=None):
        self.mark, self.break_placeholders, self.fail_on, self.calls = mark, break_placeholders, fail_on, []

    def run(self, provider, prompt, images_, schema, timeout=0):
        self.calls.append(prompt)
        if "Return `text`: the English prompt only." in prompt:
            return {"data": {"text": "EN " + prompt.rsplit("Prompt:\n", 1)[1]}, "provider": provider}
        items = json.loads(prompt.split("Items (JSON):\n", 1)[1])
        if self.fail_on and any(self.fail_on in item["text"] for item in items):
            return {"data": {"items": items[:-1]}, "provider": provider}           # one item missing
        out = []
        for item in items:
            text = item["text"].replace("{0}", "") if self.break_placeholders else item["text"]
            out.append({"id": item["id"], "text": self.mark + text})
        return {"data": {"items": out}, "provider": provider}


class Workspace:
    def __init__(self, root: Path, name: str):
        self.cfg = {"project_root": str(root / name), "data_dir": str(root / name / ".director"), "comfy_output_dir": str(root / "out"),
                    "comfy_input_dir": str(root / "in"), "take_reviews_dir": str(root / name / "r"), "take_review_tool": "none",
                    "approved_video_dir": str(root / name / "ok"), "project_name": name}
        self.inbox = takes.TakeInbox(self.cfg, Path(self.cfg["data_dir"]))
        self.shelf = images.ImageShelf(self.cfg, Path(self.cfg["data_dir"]))
        self.plans = plans.ShotPlans(self.cfg, self.inbox, self.shelf)
        self.story = story.StoryBoard(self.cfg, self.inbox)


class Projects:
    def __init__(self, root: Path, entries):
        self.file = JsonFile(root / "projects.json", {"projects": entries})

    def list(self):
        return self.file.data["projects"]


class ReadingTheSource(unittest.TestCase):
    def test_script_texts_and_patterns(self):
        source = '''
        // a comment with "words in it"
        const a = el("button", "btn btn-gen", "Add shot");
        toast(`${count} take(s) moved to ${target ? `shot ${n}` : "Unsorted"}`);
        const re = /"not a text"/g; const half = total / 2; const b = 'It\\'s here';
        /* "also a comment" */
        node.title = `Shot ${row.number} in the sequence`;
        '''
        found = language.js_texts(source)
        for expected in ("Add shot", "{0} take(s) moved to {1}", "shot {0}", "Unsorted", "It's here", "Shot {0} in the sequence"):
            self.assertIn(expected, found)
        for unwanted in ("words in it", "not a text", "also a comment"):
            self.assertFalse(any(unwanted in text for text in found), unwanted)

    def test_server_texts_leave_out_requests_keys_and_docstrings(self):
        source = '''
def challenge_request(x):
    """Docstring here."""
    return "You are the script consultant for a long request."

def state(n, d):
    """Another docstring."""
    label = d.get("Not a text")
    if d["key name"] == "compared value":
        pass
    return {"dict key": f"Answer the {n} open point(s) about the idea.", "label": "Images"}
'''
        found = language.py_texts(source)
        self.assertIn("Answer the {0} open point(s) about the idea.", found)
        self.assertIn("Images", found)
        for unwanted in ("Docstring here.", "Another docstring.", "You are the script consultant for a long request.",
                         "Not a text", "key name", "compared value", "dict key"):
            self.assertNotIn(unwanted, found)

    def test_what_counts_as_wording(self):
        classes = {"btn", "btn-gen", "done", "hint"}
        for text in ("Add shot", "Create {0} shot(s) in the sequence", "Setup", "queued", "not set", "Why: {0}",
                     "{0} words", "shot {0}", "{0} shot(s){1}"):
            self.assertTrue(language.looks_like_wording(text, classes), text)
        for text in ("btn btn-gen", "/api/story", "#st-idea", "keydown", "INPUT", "takes.shot", "st-row-top",
                     "application/json", "{0}", "{0} {1}", "x"):
            self.assertFalse(language.looks_like_wording(text, classes), text)

    def test_the_real_app_is_covered(self):
        texts = language.interface_texts()
        for expected in ("Translate and switch", "Create {0} shot(s) in the sequence", "Shots come from the story's shot split",
                         "ComfyUI is not running", "Story",
                         "Have a fresh reader review the whole plan.", "Russian"):
            self.assertIn(expected, texts)
        self.assertGreater(len(texts), 800)
        self.assertFalse([t for t in texts if t.startswith("You are the script consultant")])
        self.assertEqual(len(texts), len(set(texts)))
        self.assertEqual(len(language.LANGUAGES), 20)
        self.assertIn("ru", language.NAMES)


class Switching(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(lambda: language.CURRENT.update(code="en", name="English"))
        self.root = Path(self.temp.name)
        self.ws = Workspace(self.root, "film")
        self.ws.story.save({"idea": "A woman waits for a bus.", "mode": "own", "script": "She waits.\n\nThe road is empty.",
                            "shots": [{"title": "The stop", "action": "She waits.", "join": "cut on her look"},
                                      {"title": "The road", "action": "Empty."}]})
        for stage in ("idea", "split", "review"):
            self.ws.story.add_round(stage, {"verdict": "It works.", "strengths": ["A clear want."], "questions": ["How does it end?"],
                                            "findings": [], "joins": [], "curve": [], "upgrades": []}, "Codex")
        self.ws.story.apply()
        shot = self.ws.inbox.sequence()[0]
        self.ws.plans.save(shot["id"], {"summary": {"choice": ["Dread"], "text": "She is alone."}})
        self.projects = Projects(self.root, [{"id": "film", "name": "Film", "root": self.ws.cfg["project_root"]}])

    def desk(self, assistant):
        return language.LanguageDesk(self.root / "data", assistant, self.projects, lambda _id: self.ws)

    def switch(self, desk, code):
        async def go():
            await desk.switch(code, "claude")
            while desk.job["state"] == "running":
                await asyncio.sleep(0.01)
        asyncio.run(go())
        return desk.job

    def test_one_run_translates_interface_and_content_and_keeps_nothing_else(self):
        assistant = Assistant()
        desk = self.desk(assistant)
        job = self.switch(desk, "ru")
        self.assertEqual((job["state"], job["error"]), ("done", None))
        self.assertTrue(all(step["done"] == step["total"] for step in job["steps"]))
        self.assertEqual([step["id"] for step in job["steps"]], ["terms", "interface", "film", "save"])
        self.assertIn("Use exactly these", assistant.calls[1])          # every request after the first is given the terms
        self.assertIn("shot = RU shot", assistant.calls[1])
        self.assertNotIn("Use exactly these", assistant.calls[0])
        texts = desk.texts()
        self.assertEqual((texts["code"], texts["texts"]["Story"]), ("ru", "RU Story"))
        self.assertEqual(texts["texts"]["Create {0} shot(s) in the sequence"], "RU Create {0} shot(s) in the sequence")
        view = self.ws.story.load()
        self.assertEqual((view["idea"], view["script"]), ("RU A woman waits for a bus.", "RU She waits.\n\nThe road is empty."))
        self.assertEqual([r["title"] for r in view["shots"]], ["RU The stop", "RU The road"])
        self.assertEqual(view["shots"][0]["join"], "RU cut on her look")
        self.assertEqual(view["gate"]["idea"]["last"]["verdict"], "RU It works.")
        self.assertEqual([a["q"] for a in view["answers"]], ["RU How does it end?"])           # one question, asked in three rounds
        self.assertEqual([s["name"] for s in self.ws.inbox.sequence()], ["RU The stop", "RU The road"])
        plan = self.ws.plans.load(self.ws.inbox.sequence()[0]["id"])
        self.assertEqual((plan["answers"]["summary"]["text"], plan["answers"]["summary"]["choice"]), ("RU She is alone.", ["Dread"]))
        self.assertIn("RU A woman waits for a bus.", (Path(self.ws.cfg["project_root"]) / "story" / "story.md").read_text(encoding="utf-8"))
        self.assertEqual(self.projects.list()[0]["language"], "ru")
        saved = json.loads((self.root / "data" / "language.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(saved), ["code", "provider", "texts", "translated_at"])          # one language, no earlier ones
        self.assertEqual(language.CURRENT["name"], "Russian")
        self.assertIn("Russian", " ".join(language.answer_rule()))
        # back to English: the interface is the source itself; the content is translated again from what is there now
        back = Assistant(mark="EN ")
        desk.assistant = back
        self.switch(desk, "en")
        self.assertEqual(desk.texts()["texts"], {})
        self.assertEqual(self.ws.story.load()["idea"], "EN RU A woman waits for a bus.")
        self.assertFalse([c for c in back.calls if "interface" in c and "button labels" in c])
        self.assertEqual(language.answer_rule(), [])

    def test_nothing_changes_when_a_part_does_not_come_back(self):
        desk = self.desk(Assistant(fail_on="The road is empty"))
        job = self.switch(desk, "ru")
        self.assertEqual(job["state"], "failed")
        self.assertIn("complete translation", job["error"])
        self.assertEqual(desk.texts(), {"code": "en", "right_to_left": False, "texts": {}})
        self.assertEqual(self.ws.story.load()["idea"], "A woman waits for a bus.")
        self.assertFalse((self.root / "data" / "language.json").exists())
        self.assertNotIn("language", self.projects.list()[0])

    def test_edit_during_translation_is_preserved(self):
        desk = self.desk(Assistant())

        async def edit_while_translating():
            await desk.switch("ru", "claude")
            self.ws.story.save({"idea": "Changed idea", "script": "A newer script"})
            while desk.job["state"] == "running":
                await asyncio.sleep(0.01)

        asyncio.run(edit_while_translating())
        self.assertEqual(desk.job["state"], "failed")
        story = self.ws.story.load()
        self.assertEqual((story["idea"], story["script"], desk.saved["code"]), ("Changed idea", "A newer script", "en"))

    def test_disk_failure_rolls_back_story_sequence_and_interface(self):
        desk = self.desk(Assistant())
        before = self.ws.story.file.read_bytes()
        sequence = [shot["name"] for shot in self.ws.inbox.sequence()]
        original_write = language._atomic_write

        def fail_final_write(path, data):
            if path == desk.file:
                raise OSError("disk write failed")
            original_write(path, data)

        with patch.object(language, "_atomic_write", fail_final_write):
            job = self.switch(desk, "ru")
        self.assertEqual(job["state"], "failed")
        self.assertEqual(self.ws.story.file.read_bytes(), before)
        self.assertEqual([shot["name"] for shot in self.ws.inbox.sequence()], sequence)
        self.assertEqual(desk.saved["code"], "en")
        self.assertNotIn("language", self.projects.list()[0])
        self.assertFalse((desk.file.parent / "language-transaction.json").exists())

    def test_a_text_with_damaged_placeholders_keeps_its_english(self):
        desk = self.desk(Assistant(break_placeholders=True))
        self.switch(desk, "de")
        texts = desk.texts()["texts"]
        self.assertEqual(texts["Create {0} shot(s) in the sequence"], "Create {0} shot(s) in the sequence")   # kept as in the source
        self.assertIn("Story", texts)

    def test_a_prompt_goes_to_the_model_in_english(self):
        desk = self.desk(Assistant())
        self.assertEqual(desk.for_model("Женщина ждёт.", "a video generation model"), "Женщина ждёт.")   # working in English: untouched
        self.switch(desk, "ru")
        self.assertEqual(desk.for_model("Женщина ждёт.", "a video generation model"), "EN Женщина ждёт.")
        state = desk.state()
        self.assertEqual((state["code"], state["untranslated"], len(state["languages"])), ("ru", 0, 20))

    def test_a_shot_named_in_another_script_gets_its_own_folder(self):
        slug = takes.TakeInbox.slug
        self.assertEqual(slug("Tom hears the footstep"), "Tom_hears_the_footstep")
        first, second = slug("Женщина ждёт"), slug("Пустая дорога")
        self.assertTrue(first.startswith("shot_") and second.startswith("shot_") and first != second)
        self.assertEqual(slug("Кадр 12 ferry"), "12_ferry")


if __name__ == "__main__":
    unittest.main()
