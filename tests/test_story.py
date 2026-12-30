"""Story: idea, script, shot split, the two mandatory challenges and creating shots in the sequence.
No assistant is called.

    .venv/Scripts/python.exe tests/test_story.py
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP / "server"))

import story  # noqa: E402
import takes  # noqa: E402

ROUND = {"verdict": "It works if the opponent is clearer.", "strengths": ["A clear want."],
         "findings": [{"area": "premise", "severity": "medium", "issue": "The opponent is vague.", "principle": "A story needs a force against the want.",
                       "source": "Truby: opponent", "suggestion": "Name who or what stops her.", "shots": []},
                      {"area": "hook", "severity": "high", "issue": "No hook.", "principle": "The premise needs irony.",
                       "source": "Save the Cat: logline", "suggestion": "Find the contradiction.", "shots": [2]}],
         "questions": ["How does it end?"]}


class StoryTests(unittest.TestCase):
    def test_selection_rejects_bad_stops_and_short_plans_need_no_editor(self):
        fr = story.first_read
        rows = [dict(action="Rain") for i in range(5)]
        calls = []
        def invalid(stage, prompt, schema):
            calls.append(stage)
            return dict(data=dict(points=[dict(stop=n, reason="why", kind="after") for n in [True, 3, 5]]))
        self.assertEqual([x["stop"] for x in fr.select_stops(rows[:4], invalid)], [1, 2, 3, 4])
        with self.assertRaisesRegex(ValueError, "distinct"):
            fr.select_stops(rows, invalid)
        self.assertEqual(calls, ["select_stops", "select_stops"])

    def test_select_independent_stops_and_recheck_after_structural_edits(self):
        board = self.story
        board.save(dict(idea="PRIVATE", format="Trailer", mode="own", shots=[
            dict(title=str(n), purpose="SECRET", action="Hidden", viewer_text=f"Visible {n}")
            for n in range(1, 8)]))
        selections = []
        def run(kind, prompt, schema):
            self.assertNotIn("OLD_REPAIR", prompt)
            self.assertEqual("SELECT_REASON" in prompt, kind == "compare_readings")
            if kind == "select_stops":
                selections.append(1)
                stops = [4, 4, 7] if len(selections) == 1 else [6, 1, 3]
                data = dict(points=[dict(stop=n, reason="SELECT_REASON", kind="before") for n in stops])
            elif kind == "first_read":
                for marker in ("PRIVATE", "SECRET", "Hidden"):
                    self.assertNotIn(marker, prompt)
                data = dict(observed="bell", inference="visitor", expects="door", unresolved="who",
                            contamination="", evidence=[])
            else:
                self.assertEqual(kind, "compare_readings")
                data = dict(comparisons=[dict(stop=r["stop"], shot=1, status="ambiguous", intended="cue",
                                              difference="ambiguous", suggestion="OLD_REPAIR")
                                         for r in json.loads(prompt.splitlines()[-1])])
            return dict(data=data, provider="Codex")
        initial = board.save_readings(*board.run_readings(run))
        self.assertEqual(len(selections), 2)
        first = initial["gate"]["review"]["independent"]
        self.assertEqual([x["stop"] for x in first["checks"]], [1, 3, 6, 7])
        rows = initial["shots"]
        new = [rows[0], rows[2], *rows[3:5], rows[6], dict(action="New ending")]
        new[1]["purpose"] = "New purpose"
        edited = board.save({"shots": new})
        self.assertTrue(edited["gate"]["review"]["independent"]["changed"])
        saved = board.save_readings(*board.run_readings(run, repeat=True))
        self.assertFalse(saved["gate"]["review"]["challenged"])
        repeat = saved["gate"]["review"]["independent"]
        self.assertEqual(repeat["removed"], [6])
        self.assertEqual([x["stop"] for x in repeat["checks"]], [1, 2, 5, 6])
        self.assertFalse(repeat["checks"][0]["screen_changed"])
        self.assertTrue(repeat["checks"][1]["goal_changed"])
        self.assertEqual(repeat["checks"][1]["before"]["stop"], 3)
        self.assertNotIn("before", repeat["checks"][-1])
        self.assertEqual(len(selections), 2)
        with self.assertRaises(ValueError):
            board.run_readings(run, [1], repeat=True)
        pending = board.run_readings(run, repeat=True)
        board.save(dict(shots=[dict(action="Something else")]))
        with self.assertRaisesRegex(ValueError, "changed"):
            board.save_readings(*pending)
        with self.assertRaisesRegex(ValueError, "removed"):
            board.run_readings(run, repeat=True)

    def test_stale_screen_text_is_not_read_as_an_edit(self):
        b = self.story
        r = b.save(dict(shots=[dict(action="Secret", viewer_text="Footsteps")]))["shots"][0]
        r["framing"] = "Tight"
        self.assertTrue(b.save(dict(shots=[r]))["shots"][0]["viewer_stale"])
        with self.assertRaisesRegex(ValueError, "screen description"):
            b.run_readings(lambda *args: self.fail())
        self.assertNotIn("viewer_stale", b.save(dict(shots=[dict(r, keep_screen=True)]))["shots"][0])
        r.update(action="Silence", viewer_text="Silence")
        self.assertNotIn("viewer_stale", b.save(dict(shots=[r]))["shots"][0])

    def test_independent_inputs_stop_at_the_cut_and_hide_private_fields(self):
        fr = story.first_read
        self.assertEqual(fr.checkpoints(1), [1])
        self.assertEqual(fr.checkpoints(7), [2, 4, 6, 7])
        self.assertEqual(fr.checkpoints(8, [7, 1]), [1, 7])
        for bad in ([], [0], [1, 1], [True], [9], ["1"], "2"):
            with self.assertRaises(ValueError):
                fr.checkpoints(8, bad)
        shots = [dict(title="SECRET", action="Hands reach for a lock.", framing="Wide", purpose="SECRET",
                      seconds=2, join="SECRET", id="SECRET", camera_note="SECRET", join_check={"note": "SECRET"}),
                 dict(action="SECRET", framing="SECRET", viewer_text="A bell rings."),
                 dict(action="FUTURE")]
        screen = fr.screen_rows(shots, 2)
        request = fr.reader_request(screen)
        self.assertNotIn("SECRET", request)
        self.assertNotIn("FUTURE", request)
        self.assertIn("A bell rings.", request)
        self.assertIn("Wide", request)
        answer = dict(observed="bell", inference="visitor", expects="door", unresolved="who",
                      contamination="", evidence=[dict(shot=2, quote="bell rings")])
        for evidence in ([dict(shot=3, quote="FUTURE")], [dict(shot=1, quote="bell rings")],
                         [dict(shot=2, quote="")], [None]):
            with self.assertRaises(ValueError):
                fr.validate_read(screen, dict(answer, evidence=evidence))
        attempts = []
        def fake(stop, text, schema):
            attempts.append(text)
            return answer if len(attempts) == 2 else dict(answer, evidence=None)
        reading = fr.read(shots, [2], fake)[0]
        self.assertEqual(len(attempts), 2)
        self.assertEqual(reading["evidence"], answer["evidence"])
        self.assertNotIn("FUTURE", attempts[1])
        pair = dict(stop=2, shot=1, status="supported", intended="bell", difference="heard", suggestion="")
        for pairs in ([], [pair, pair], [dict(pair, shot=3)], [dict(pair, stop=3)], [dict(pair, status="ok")]):
            with self.assertRaises(ValueError):
                fr.compare(shots, [reading], {"comparisons": pairs})

    def test_trailer_edit_pass_links_continuous_views_and_detects_changes(self):
        self.install_skills()
        self.story.save(dict(idea="A case closes.", format="Trailer", script="The case is open.\n\nIt clicks shut."))
        calls = []
        def fake(stage, text, schema):
            calls.append(stage)
            if stage == "edit_plan":
                self.assertIn("It clicks shut.", text)
                self.assertNotIn("adjacent pairs", text)
                return dict(data=dict(spans=[dict(through=1, views=["Open case"]),
                                            dict(through=2, views=["Lid falls", "Catch engages"])]))
            self.assertIn("Catch engages", text)
            return dict(data=dict(shots=[dict(purpose="B1 V1 V2", action="Lid falls"),
                                         dict(purpose="V4", action="Silence")]))
        proposal = self.story.run_proposal("split", "", fake)["data"]
        self.assertEqual(calls, ["edit_plan", "split"])
        view = self.story.save(proposal)
        links = view["cut_links"]
        self.assertEqual(links["missing"], ["V3"])
        self.assertEqual(links["unknown"], [2])
        self.assertEqual(links["merged"], [1])
        self.assertEqual(links["rows"][2]["first"], 2)
        self.assertIn("Catch engages", self.story.challenge_request("split"))
        self.assertTrue(self.story.save({"script": "Changed."})["cut_links"]["stale"])
        with self.assertRaisesRegex(ValueError, "script or outline"):
            self.story.save(proposal)

    def test_appending_another_proposal_never_reuses_old_view_labels(self):
        saved = self.story.save(dict(idea="A case.", format="Trailer", script="Open.",
                                     shots=[dict(title="Previous shot", purpose="V1")]))
        plan = story.trailer.validate_plan(saved, {"spans": [dict(through=1, views=["New view"])]})
        view = self.story.save(dict(cut_plan=plan, shots=[*saved["shots"], dict(title="New shot", purpose="V1")]))
        self.assertEqual(view["cut_links"]["rows"][0]["shots"], [2])
        self.assertEqual(view["cut_links"]["unmarked"], [1])
        moved = self.story.save(dict(shots=list(reversed(view["shots"]))))
        self.assertEqual(moved["cut_links"]["rows"][0]["shots"], [1])

    def test_edit_plan_covers_script_without_silent_tail_loss(self):
        src = dict(script="One\nTwo")
        for spans in ([], [dict(through=True, views=["View"])], [dict(through=1, views=["View"])],
                      [dict(through=2, views=[""] )], [dict(through=2, views=["View"] * 201)]):
            with self.assertRaises(ValueError):
                story.trailer.validate_plan(src, dict(spans=spans))

    def test_only_trailer_proposals_request_neutral_screen_text(self):
        self.install_skills()
        for fmt in ("Trailer", "Teaser", "Short film"):
            self.story.save({"format": fmt, "mode": "own", "idea": "There is a knock."})
            request, schema = self.story.proposal("split", "")
            fields = schema["properties"]["shots"]["items"]
            self.assertEqual("viewer_text" in fields["required"], fmt != "Short film")
            self.assertEqual("viewer_text" in request, fmt != "Short film")
            self.assertEqual(set(fields["properties"]), set(fields["required"]))
        self.assertNotIn("viewer_text", story.PROPOSAL_SCHEMAS["split"]["properties"]["shots"]["items"]["required"])

    def test_edit_during_first_read_prevents_comparison_and_keeps_old_review(self):
        self.install_skills()
        board = self.story
        board.save(dict(idea="Secret", format="Trailer", mode="own", shots=[dict(title="A", action="A bell rings.")]))
        for stage in ("idea", "split", "review"):
            board.add_round(stage, {"findings": []}, "Codex")
        def edit(kind, prompt, schema):
            self.assertEqual(kind, "first_read")
            board.save({"script": "Edited"})
            return {"data": dict(observed="bell", inference="visitor", expects="door", unresolved="who",
                                 contamination="", evidence=[])}
        with self.assertRaisesRegex(ValueError, "changed"):
            board.run_challenge("review", edit)
        self.assertEqual(board.load()["gate"]["review"]["rounds"], 1)

    def test_standard_review_remains_a_single_call(self):
        self.install_skills()
        board = self.story
        board.save(dict(idea="A door", format="Short film", mode="own", shots=[dict(title="Door")]))
        for stage in ("idea", "split"):
            board.add_round(stage, {"findings": []}, "Codex")
        calls = []
        def run(kind, prompt, schema):
            calls.append(kind)
            self.assertIs(schema, story.REVIEW_SCHEMA)
            return {"provider": "Codex", "data": {"findings": []}}
        data, provider, revision = board.run_challenge("review", run)
        self.assertEqual(calls, ["review"])
        self.assertNotIn("readings", board.add_round("review", data, provider, revision)["gate"]["review"])
        def extra(kind, prompt, schema):
            self.assertEqual(kind, "first_read")
            self.assertNotIn("A door", prompt)
            raise RuntimeError("Independent reading requested")
        with self.assertRaisesRegex(RuntimeError, "Independent reading requested"):
            board.run_challenge("review", extra, [1])

    def test_long_split_never_silently_loses_the_ending(self):
        self.story.save({"format": "Trailer", "shots": [{"title": "Original"}]})
        with self.assertRaisesRegex(ValueError, "exceed 200"):
            self.story.save({"shots": [{"title": str(i)} for i in range(201)]})
        self.assertEqual(self.story.load()["shots"][0]["title"], "Original")

    def test_trailer_labels_measure_references_without_assuming_story_coverage(self):
        self.install_skills()
        data = self.story.save({"format": "Trailer", "trailer_outline": "B1 Arrival\nB2 Return",
                                "shots": [{"purpose": "B1 The key fits."}, {"purpose": "Hold."},
                                          {"purpose": "B1 Echo B1 and B10"}]})
        self.assertEqual(data["trailer_links"], {"rows": {"B1": [1, 3], "B2": []},
                                                  "unknown": ["B10"], "unmarked": [2]})
        self.assertEqual(self.story.save({"trailer_outline": ""})["trailer_links"], {})

    def test_trailer_skills_follow_the_task_and_only_the_explicit_format(self):
        self.install_skills()
        self.story.save({"idea": "A trailer is parked.", "format": "Short film", "shots": [{"title": "Door"}]})
        plain = self.story.proposal_request("split", "")
        self.assertIn("roughly 2 to 8", plain)
        self.assertNotIn("trailer-montage/SKILL.md", plain)
        for fmt in ("Trailer", "Teaser"):
            view = self.story.save({"format": fmt})
            for stage in ("idea", "split"):
                self.story.add_round(stage, {**ROUND, "findings": []}, "Codex")
            self.assertIn("trailer-review/SKILL.md", view["skill"])
            for kind, expected in story.trailer.STAGES.items():
                request = (self.story.challenge_request(kind) if kind in ("idea", "review")
                           else self.story.proposal_request(kind, ""))
                for skill in story.trailer.SKILLS:
                    self.assertEqual(skill + "/SKILL.md" in request, skill in expected, (fmt, kind, skill))
            self.assertNotIn("roughly 2 to 8", self.story.proposal_request("split", ""))
            self.assertIn("trailer-shot-design/SKILL.md", self.story.challenge_request("split"))
            self.assertIn("stitching-shots/SKILL.md", self.story.challenge_request("split"))
        path = self.root / "film/.agents/skills/trailer-montage/SKILL.md"
        path.parent.mkdir(parents=True)
        path.write_text("Custom montage.", encoding="utf-8")
        self.assertIn("Custom montage.", self.story.proposal_request("script", ""))

    def test_trailer_edit_lengths_and_outline_survive_manual_split(self):
        self.install_skills()
        view = self.story.save({"idea": "The lock turns.", "format": "Trailer", "mode": "own",
                                "script": "A key turns. A clock starts.",
                                "shots": [{"title": str(i), "seconds": s} for i, s in enumerate(
                                    [.25, .5, 1, 1, 2, None, .1, 1, 2, 3, 5, "inf"])]})
        self.assertEqual(view["trailer_timing"], {"missing": [6, 12],
                         "shortest": {"first": 1, "last": 5, "seconds": 4.75},
                         "longest": {"first": 7, "last": 11, "seconds": 11.1}})
        self.assertEqual(story.trailer.timing([{"seconds": 0}]), {"missing": [1]})
        for stage in ("idea", "split", "review"):
            self.story.add_round(stage, {**ROUND, "findings": []}, "Codex")
        view = self.story.save({"trailer_outline": "B1 The clock is silent"})
        self.assertTrue(view["gate"]["split"]["changed"])
        self.assertTrue(view["gate"]["review"]["changed"])
        for text in (self.story.render(view), self.story.challenge_request("review"),
                     self.story.proposal_request("split", "")):
            self.assertIn("B1 The clock is silent", text)
        self.story.save({"format": "Music video"})
        self.assertIsNone(self.story.load()["trailer_timing"])
        self.assertNotIn("B1 The clock is silent", self.story.proposal_request("split", ""))

    def test_directors_camera_notes_follow_the_shot(self):
        self.install_skills()
        data = self.story.save({"idea": "She watches.", "script": "A first look.", "mode": "own",
                                "shots": [{"title": "Look", "camera_section": "Verse", "camera_note": "Repeat the angle."}]})
        row = data["shots"][0]
        self.story.save({"shots": [{"id": row["id"], "framing": "Side view"}]})
        request = self.story.challenge_request("split")
        self.assertIn("Repeat the angle.", request)
        self.assertIn("Section starting at shot 1: Verse", request)
        self.assertIn("Review cinematography", request)
        self.assertIn("Review cinematography", self.story.proposal_request("split", ""))
        self.assertIn("Repeat the angle.", self.story.render(self.story.load()))
        data = self.story.save({"shots": [{"id": row["id"], "camera_note": ""}]})
        self.assertFalse(data["shots"][0].get("camera_note"))

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        cfg = {"project_root": str(root / "film"), "comfy_output_dir": str(root / "out"), "take_reviews_dir": str(root / "r"),
               "take_review_tool": "none", "approved_video_dir": str(root / "ok"), "project_name": "Film", "project_blurb": 'the film "Film"'}
        self.inbox = takes.TakeInbox(cfg, root / "data")
        self.story = story.StoryBoard(cfg, self.inbox)
        self.root = root

    def install_skills(self):
        for name, body, extra in (("planning-script", "Test the premise first.", "Short forms keep the proportions."),
                                  ("stitching-shots", "Cut on the look.", "Match the direction of travel."),
                                  ("story-review", "What does the viewer expect next?", "Surprise must be prepared.")):
            skill = self.root / "film" / ".claude" / "skills" / name
            (skill / "references").mkdir(parents=True, exist_ok=True)
            (skill / "SKILL.md").write_text(f"---\nname: {name}\n---\n{body}", encoding="utf-8")
            (skill / "references" / "structures.md").write_text(extra, encoding="utf-8")

    def answer_all(self, stage):
        for finding in self.story.load()["findings"]:
            if finding["stage"] == stage and finding["state"] == "open":
                self.story.set_finding(finding["id"], "dismissed", "my decision")

    def test_steps_follow_the_work(self):
        self.assertEqual(self.story.load()["step"], "idea")
        self.assertEqual(self.story.save({"idea": "A woman waits for a bus that never comes."})["step"], "mode")
        view = self.story.save({"mode": "together"})
        self.assertEqual((view["step"], view["can_apply"]), ("idea_challenge", False))
        view = self.story.add_round("idea", ROUND, "Claude Code")
        self.assertEqual((view["gate"]["idea"]["open"], view["gate"]["idea"]["passed"]), (2, False))
        self.assertEqual([f["severity"] for f in view["findings"]], ["high", "medium"])   # most important first
        self.assertEqual(view["answers"][0]["q"], "How does it end?")
        self.answer_all("idea")
        view = self.story.load()
        self.assertEqual((view["gate"]["idea"]["passed"], view["step"]), (True, "split"))
        view = self.story.save({"shots": [{"title": "The stop", "action": "She waits.", "seconds": 4}, {"title": "The road", "action": "Empty."}]})
        self.assertEqual((view["step"], view["seconds"], view["unlinked"]), ("split_challenge", 4.0, 2))

    def test_shots_cannot_be_created_before_both_challenges_are_answered(self):
        self.story.save({"idea": "An idea.", "mode": "own", "shots": [{"title": "One", "action": "x"}]})
        with self.assertRaises(PermissionError):
            self.story.apply()
        self.assertFalse(self.story.may_add_shots())
        self.story.add_round("idea", {**ROUND, "findings": []}, "Codex")
        with self.assertRaises(PermissionError):
            self.story.apply()                                   # the split has not been challenged
        self.story.add_round("split", ROUND, "Codex")
        with self.assertRaises(PermissionError):
            self.story.apply()                                   # its points are still open
        self.answer_all("split")
        with self.assertRaises(PermissionError):
            self.story.apply()                                   # the whole plan has not been reviewed by a fresh reader
        self.assertEqual(self.story.load()["step"], "review")
        self.story.add_round("review", {**ROUND, "curve": [], "upgrades": []}, "Codex")
        with self.assertRaises(PermissionError):
            self.story.apply()                                   # the review's points are still open
        self.answer_all("review")
        view = self.story.apply()
        self.assertEqual((view["created"], view["step"], view["unlinked"]), (1, "done", 0))
        self.assertEqual([s["name"] for s in self.inbox.sequence()], ["One"])
        self.assertTrue(self.story.may_add_shots())

    def ready(self, rows):
        self.story.save({"idea": "An idea.", "mode": "own", "shots": rows})
        self.story.add_round("idea", {**ROUND, "findings": []}, "Codex")
        self.story.add_round("split", {**ROUND, "findings": []}, "Codex")
        self.story.add_round("review", {**ROUND, "findings": [], "curve": [], "upgrades": []}, "Codex")
        return self.story.apply()

    def test_story_and_sequence_stay_in_step(self):
        view = self.ready([{"title": "One", "action": "first"}, {"title": "Two", "action": "second"}, {"title": "Three", "action": "third"}])
        rows = view["shots"]
        self.assertEqual([r["sequence_number"] for r in rows], [1, 2, 3])
        # rename and re-order in the story
        rows[0]["title"] = "Opening"
        self.story.save({"shots": [rows[2], rows[0], rows[1]]})
        self.assertEqual([s["name"] for s in self.inbox.sequence()], ["Three", "Opening", "Two"])
        self.assertEqual(self.inbox.sequence()[1]["note"], "first")
        # edit one shot from its workspace
        shot_id = self.inbox.sequence()[2]["id"]
        self.story.edit_shot(shot_id, {"title": "Two again", "action": "changed", "seconds": "3.5"})
        row = next(r for r in self.story.load()["shots"] if r["shot_id"] == shot_id)
        self.assertEqual((row["title"], row["action"], row["seconds"], self.inbox.sequence()[2]["name"]), ("Two again", "changed", 3.5, "Two again"))
        # a shot renamed in the sequence is renamed in the story
        self.inbox.update_shot(shot_id, "Renamed outside")
        self.story.renamed_in_sequence(shot_id, "Renamed outside")
        self.assertEqual(next(r for r in self.story.load()["shots"] if r["shot_id"] == shot_id)["title"], "Renamed outside")
        # a shot made outside the story (filing takes) gets a row
        extra = self.inbox.add_shot("From takes", "note")
        self.assertEqual(self.story.load()["shots"][-1]["shot_id"], extra["id"])

    def test_a_linked_shot_is_only_removed_on_purpose(self):
        view = self.ready([{"title": "One", "action": "a"}, {"title": "Two", "action": "b"}])
        kept = self.story.save({"shots": [view["shots"][0]]})          # a save that forgot a row does not drop the shot
        self.assertEqual(len(kept["shots"]), 2)
        self.assertEqual(len(self.inbox.sequence()), 2)
        gone = self.story.remove_row(view["shots"][1]["id"])
        self.assertEqual((len(gone["shots"]), [s["name"] for s in self.inbox.sequence()]), (1, ["One"]))

    def test_challenge_again_replaces_open_points_and_keeps_decisions(self):
        self.story.save({"idea": "An idea.", "mode": "together"})
        first = self.story.add_round("idea", ROUND, "Codex")
        self.story.set_finding(first["findings"][0]["id"], "accepted", "will add a rival")
        second = self.story.add_round("idea", {**ROUND, "findings": [ROUND["findings"][0]]}, "Codex")
        states = sorted((f["round"], f["state"]) for f in second["findings"])
        self.assertEqual(states, [(1, "accepted"), (2, "open")])
        self.assertEqual(len({f["id"] for f in second["findings"]}), 2)
        self.assertEqual(second["gate"]["idea"]["rounds"], 2)
        self.assertFalse(second["gate"]["idea"]["changed"])
        self.assertTrue(self.story.save({"idea": "A different idea."})["gate"]["idea"]["changed"])

    def test_requests_carry_the_skill_the_story_and_the_directors_decisions(self):
        self.install_skills()
        self.story.save({"idea": "A woman waits for a bus.", "mode": "own", "format": "Trailer", "length": "60 seconds",
                         "script": "She waits. The road is empty.", "shots": [{"title": "The stop", "action": "She waits.", "seconds": 4}],
                         "answers": [{"q": "How does it end?", "a": "She walks."}]})
        first = self.story.add_round("idea", ROUND, "Codex")
        self.story.set_finding(first["findings"][0]["id"], "dismissed", "no hook wanted")
        text = self.story.challenge_request("split")
        for expected in ("Test the premise first.", "Short forms keep the proportions.", "A woman waits for a bus.", "1. The stop (4 s)",
                         "A: She walks.", "do not raise it again", "no hook wanted", "60 seconds", "only creative authority",
                         "Cut on the look.", "EVERY pair of neighbouring shots", "fiction for the screen"):
            self.assertIn(expected, text)
        self.assertNotIn("Cut on the look.", self.story.challenge_request("idea"))   # no shots yet: no joins to check
        own = self.story.proposal_request("split", "under ten shots")
        self.assertIn("WITHOUT changing the story", own)
        self.assertIn("under ten shots", own)
        self.assertIn("Cut on the look.", own)                    # a split is always proposed with the stitching skill
        with self.assertRaises(ValueError):
            self.story.challenge_request("nonsense")

    def test_joins_from_the_split_challenge_are_kept_per_pair_of_shots(self):
        view = self.story.save({"idea": "An idea.", "mode": "own", "shots": [
            {"title": "One", "action": "She looks up.", "framing": "close, locked", "join": "cut on her look"},
            {"title": "Two", "action": "The monitor."}, {"title": "Three", "action": "She turns."}]})
        self.assertEqual((view["shots"][0]["framing"], view["shots"][0]["join"]), ("close, locked", "cut on her look"))
        joins = [{"from": 1, "to": 2, "kind": "cut on a look", "status": "ok", "note": "Her eyeline leads to the monitor."},
                 {"from": 2, "to": 3, "kind": "match on action", "status": "conflict", "note": "Shot 3 starts with her already turned."},
                 {"from": 1, "to": 3, "kind": "nonsense", "status": "ok", "note": "not neighbours"}]
        view = self.story.add_round("split", {**ROUND, "findings": [], "joins": joins}, "Codex")
        self.assertEqual([(r.get("join_check") or {}).get("status") for r in view["shots"]], ["ok", "conflict", None])
        text = (self.root / "film" / "story" / "story.md").read_text(encoding="utf-8")
        self.assertIn("*Join to the next shot:* cut on her look", text)
        # re-ordering the shots drops the checks that no longer describe neighbours
        rows = view["shots"]
        view = self.story.save({"shots": [rows[0], rows[2], rows[1]]})
        self.assertEqual([(r.get("join_check") or {}).get("status") for r in view["shots"]], [None, None, None])

    def test_a_prompt_is_written_with_both_neighbours_in_view(self):
        view = self.ready([{"title": "One", "action": "She walks to the door.", "framing": "wide", "join": "cut as her hand reaches the handle"},
                           {"title": "Two", "action": "Her hand turns the handle.", "framing": "close"},
                           {"title": "Three", "action": "The door opens on the dark."}])
        ids = [row["shot_id"] for row in view["shots"]]
        self.story.add_round("split", {**ROUND, "findings": [], "joins": [
            {"from": 1, "to": 2, "kind": "match on action", "status": "risk", "note": "Say which hand."}]}, "Codex")
        text = self.story.stitch_context(ids[1], {ids[0]: "A woman in a grey coat walks left to right to a red door."})
        for expected in ("Previous shot: shot 1, One", "cut as her hand reaches the handle", "APPROVED take", "grey coat",
                         "This shot: shot 2, Two", "Next shot: shot 3, Three", "risk (match on action). Say which hand.",
                         "Join in:", "Join out:"):
            self.assertIn(expected, text)
        first = self.story.stitch_context(ids[0])
        self.assertIn("Previous shot: none. This is the first shot", first)
        self.assertEqual(self.story.stitch_context("unknown"), "")

    def test_the_review_comes_last_and_carries_the_whole_state(self):
        self.install_skills()
        self.story.save({"idea": "A woman waits for a bus.", "mode": "own", "format": "Trailer", "script": "She waits.",
                         "shots": [{"title": "The stop", "action": "She waits.", "framing": "wide", "join": "cut on her look"},
                                   {"title": "The road", "action": "Empty."}]})
        with self.assertRaises(ValueError):
            self.story.challenge_request("review")               # not before the first two are done
        first = self.story.add_round("idea", ROUND, "Codex")
        self.story.set_finding(first["findings"][0]["id"], "dismissed", "no hook wanted")
        self.story.set_finding(first["findings"][1]["id"], "accepted", "")
        self.story.add_round("split", {**ROUND, "findings": [], "joins": [
            {"from": 1, "to": 2, "kind": "cut on a look", "status": "risk", "note": "Say where she looks."}]}, "Codex")
        text = self.story.challenge_request("review")
        for expected in ("NEW reader", "What does the viewer expect next?", "Surprise must be prepared.", "A woman waits for a bus.",
                         "1. The stop", "Join to the next shot: cut on her look", "no hook wanted", "do not raise it again",
                         "shot 1 to 2: risk (cut on a look). Say where she looks.", "fiction for the screen", "`curve`", "`upgrades`"):
            self.assertIn(expected, text)
        self.assertNotIn("Test the premise first.", text)        # the earlier skills' work is not repeated

    def test_the_review_gives_a_pull_for_every_shot_and_bolder_options(self):
        view = self.story.save({"idea": "An idea.", "mode": "own", "shots": [{"title": "One", "action": "a"}, {"title": "Two", "action": "b"}]})
        self.story.add_round("idea", {**ROUND, "findings": []}, "Codex")
        self.story.add_round("split", {**ROUND, "findings": []}, "Codex")
        review = {**ROUND, "findings": [ROUND["findings"][0]],
                  "curve": [{"shot": 1, "pull": 4, "expects": "she will open the door", "delivers": "opens", "note": "a question is raised"},
                            {"shot": 2, "pull": 9, "expects": "the door opens", "delivers": "nonsense", "note": "exactly as expected"},
                            {"shot": 7, "pull": 3, "expects": "x", "delivers": "delays", "note": "no such shot"}],
                  "upgrades": [{"shots": [2], "idea": "The door is already open.", "why": "It overturns the wait.", "source": "Mackendrick"},
                               {"shots": [], "idea": "", "why": "", "source": ""}]}
        view = self.story.add_round("review", review, "Claude Code")
        self.assertEqual([(r["pull_check"]["pull"], r["pull_check"]["delivers"]) for r in view["shots"]], [(4, "opens"), (5, "confirms")])
        last = view["gate"]["review"]["last"]
        self.assertEqual([u["idea"] for u in last["upgrades"]], ["The door is already open."])
        self.assertEqual((view["gate"]["review"]["open"], view["step"], view["can_apply"]), (1, "review", False))
        self.answer_all("review")
        view = self.story.load()
        self.assertEqual((view["step"], view["can_apply"]), ("apply", True))
        self.assertFalse(view["gate"]["review"]["changed"])
        self.assertTrue(self.story.save({"script": "A new script."})["gate"]["review"]["changed"])

    def test_each_shot_keeps_its_own_setup(self):
        import images
        import plans
        import setups
        view = self.ready([{"title": "One", "action": "a"}, {"title": "Two", "action": "b"}])
        cfg = self.story.cfg
        shelf = images.ImageShelf({**cfg, "comfy_input_dir": str(self.root / "in")}, self.root / "data")
        store = setups.ShotSetups(plans.ShotPlans(cfg, self.inbox, shelf))
        first, second = [row["shot_id"] for row in view["shots"]]
        self.assertIsNone(store.load(first))
        saved = store.save(first, {"base": "wf:video_ltx", "prompt": "She waits.", "images": {"first": "input:a.png"},
                                   "count": 99, "duration": 4, "unknown": "dropped"})
        self.assertEqual((saved["base"], saved["count"], "unknown" in saved), ("wf:video_ltx", 30, False))
        store.save(second, {"base": "wf:video_minimax", "prompt": "The road.", "pictures": ["library:x.png"], "count": 6})
        self.assertEqual((store.load(first)["base"], store.load(second)["base"]), ("wf:video_ltx", "wf:video_minimax"))

    def test_the_skill_is_required_and_the_story_file_is_readable(self):
        self.story.save({"idea": "An idea.", "mode": "own", "logline": "When X, Y must Z.", "shots": [{"title": "One", "action": "a", "purpose": "hook"}]})
        if not story.load_skill(self.root / "film"):               # no project copy and Director's own not installed yet
            with self.assertRaises(FileNotFoundError):
                self.story.challenge_request("idea")
        text = (self.root / "film" / "story" / "story.md").read_text(encoding="utf-8")
        for expected in ("# Story: Film", "When X, Y must Z.", "### 1. One", "*Purpose:* hook"):
            self.assertIn(expected, text)
        saved = json.loads((self.root / "film" / "story" / "story.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["shots"][0]["title"], "One")


if __name__ == "__main__":
    unittest.main()
