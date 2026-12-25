"""Verdicts on generated takes: kind of sound, tempo, steady tones; and the wait for GPU memory. No model, no card."""

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import ROOT  # noqa: E402

sys.path.insert(0, str(ROOT / "src"))
from assetforge import audio, audio_worker, audioedit, gpuwatch, musiccheck, soundkind  # noqa: E402

try:
    import numpy as np
except ImportError:
    np = None

FFMPEG = shutil.which("ffmpeg")
RATE = 48000


def heard(**scores) -> dict:
    """CLAP scores for the whole list: 0.05 for every kind that is not named."""
    return {**{name: 0.05 for name in soundkind.KINDS}, **scores}


LONG = {"seconds_within_20db": 0.4, "share_above_200hz": 0.7}


class KindOfSound(unittest.TestCase):
    def test_the_kind_is_read_from_the_prompt(self):
        for prompt, kinds in {
            "a thick wooden beam shatters, sharp crack, splinters falling": ["wood_break"],
            "a horse nickers softly, close": ["horse"],
            "a sword swings through the air, a fast whoosh": ["whoosh"],
            "crowd cheering in the open, no music, no speech": ["crowd", "cheer"],
            "a wine glass breaks on stone": ["glass"],
            "an eerie shimmer of magic": [],
            # what is ruled out runs to the end of its clause
            "rain on a tin roof without any voices or music": [],
            "a wooden door creaks, no human voices": ["creak"],
            "a small bell, no metal clanging": ["bell"],
            "a stream without rain or birds": [],
            "not a bell but a gong": ["bell"],
            # old damage and a lid that closes are no break
            "a cracked wooden door creaking open": ["creak"],
            "a wooden chest lid snaps shut": [],
            "the lock snaps shut on a wooden chest": [],
            "a plank snapped in two": ["wood_break"],
            "a branch snaps and a crowd gasps": ["wood_break", "crowd"],
            # the same words said of something else
            "rain drumming on a tin roof": [],
            "a bull's horns ramming a wooden gate": ["wood_hit"],
            "a war horn in the distance": ["trumpet"],
            "a clap of thunder": [],
            "tears falling, a woman crying": [],
            "a knight in armour falls": ["metal_fall", "body"],
            "a UI ping when a message arrives": [],
            "breaking news jingle": [],
            "keys jingle on a belt": ["chain"],
            "leaves falling from a tree": [],
            "rain falling on tree branches": [],
            "a tree falls": ["wood_hit"],
            "rain hitting a metal roof": [],
            "heavy rain clattering on a metal roof": [],
            "a whip cracks near a wooden fence": [],
            "a whip crack near a wooden fence": [],
            "a thunder crack over the trees": [],
            "the crack of a whip by a wooden fence": [],
            "an egg cracks on a wooden bowl": [],
            "cracking an egg on a wooden bowl": [],
            "a loud crack, a wooden beam gives way": ["wood_break"],
            "a wooden sword hits a wooden shield": ["wood_hit"],
            "an explosion and breaking glass": ["gun", "glass"],
            "dropping a heavy steel sword": ["metal_fall"],
        }.items():
            self.assertEqual(soundkind.asked(prompt), kinds, prompt)

    def test_a_misread_prompt_costs_a_warning_at_most(self):
        away = heard(click=0.6, noise=0.5, wind=0.4, tone=0.35, creak=0.1)
        for match, status in ((0.41, "WARNING"), (0.25, "WARNING"), (0.1, "FAIL")):
            verdict = soundkind.judge(["creak"], match, away)
            self.assertEqual((verdict["status"], verdict["rule"]), (status, "kind"))
            self.assertIn("read from the prompt", verdict["detail"])
        self.assertEqual(soundkind.judge(["creak"], 0.25, away, named=True)["status"], "FAIL")

    def test_several_kinds_must_all_be_heard_to_lift_a_take(self):
        kinds = soundkind.asked("a sword hits a shield and the crowd cheers")
        self.assertEqual(kinds, ["metal_hit", "crowd", "cheer"])
        faint = soundkind.judge(kinds, 0.17, heard(cheer=0.6, crowd=0.5, metal_hit=0.06))
        self.assertEqual(faint["status"], "FAIL")
        self.assertIn("metal_hit is number 3 of 35 kinds of sound, but at 0.06", faint["detail"])
        half = soundkind.judge(kinds, 0.17, heard(cheer=0.6, crowd=0.5, drum=0.4, music=0.4, wind=0.4))
        self.assertEqual((half["status"], half["rule"]), ("FAIL", "prompt"))
        self.assertIn("metal_hit is number", half["detail"])
        self.assertEqual(soundkind.judge(kinds, 0.32, heard(cheer=0.6, crowd=0.5, drum=0.4, music=0.4, wind=0.4))["status"], "PASS")
        self.assertEqual(soundkind.judge(kinds, 0.17, heard(cheer=0.6, crowd=0.5, drum=0.45, music=0.44, metal_hit=0.4))["status"], "PASS")
        self.assertEqual(soundkind.judge(kinds, 0.17, heard(cheer=0.6), named=True)["status"], "PASS")
        # First of the list, and yet nothing of the prompt: something else was asked.
        self.assertEqual(soundkind.judge(["cheer"], 0.02, heard(cheer=0.6))["status"], "FAIL")

    def test_a_break_beside_other_sounds_is_still_no_click(self):
        click, scores = {"seconds_within_20db": 0.02, "share_above_200hz": 0.9}, heard(glass=0.5, laugh=0.45)
        kinds = soundkind.asked("a glass bottle shatters and a man laughs")
        self.assertEqual(kinds, ["laugh", "glass"])
        self.assertEqual(soundkind.judge(kinds, 0.35, scores, click)["status"], "WARNING")
        self.assertEqual(soundkind.judge(kinds, 0.35, scores, LONG)["status"], "PASS")
        self.assertEqual(soundkind.judge(["glass", "thud"], 0.35, heard(thud=0.5), click, named=True)["status"], "PASS")

    def test_kind_and_prompt_that_disagree_never_pass_and_name_both(self):
        from assetforge.steps import audio as steps

        def kept(said: str, right: float, soft: float = 0.15):
            takes = [{"path": "kind.wav", "seed": 1, "clap": soft, "score": soft, "kinds": heard(metal_hit=0.6)},
                     {"path": "words.wav", "seed": 2, "clap": right, "score": right, "kinds": heard(noise=0.6, wind=0.5, water=0.4, click=0.3)}]
            result = {"items": [{"name": "a", "best": "words.wav", "takes": takes}]}
            steps._judge_takes(result, {"a": said}, {"a": ["metal_hit"]}, soundkind.LIMITS)
            return result["items"][0]
        item = kept("", 0.45)
        self.assertEqual((item["best"], item["judged"]["status"]), ("words.wav", "WARNING"))
        self.assertIn("seed 1 sounds like metal_hit", item["judged"]["detail"])
        item = kept("", 0.42, 0.2)                                         # the kind, and not against the prompt
        self.assertEqual((item["best"], item["judged"]["status"]), ("kind.wav", "WARNING"))
        self.assertIn("seed 2 has a prompt match of 0.42", item["judged"]["detail"])
        self.assertEqual(kept("", 0.25)["best"], "kind.wav")               # nothing passes the prompt: the kind decides
        self.assertEqual(kept("", 0.25)["judged"]["status"], "PASS")

    def test_clicks_do_not_beat_a_soft_break_but_the_break_is_no_plain_pass(self):
        from assetforge.steps import audio as steps

        takes = [{"path": "break.wav", "seed": 1, "clap": 0.16, "score": 0.16, "kinds": heard(wood_break=0.5), "signal": LONG},
                 {"path": "clicks.wav", "seed": 2, "clap": 0.4, "score": 0.4, "kinds": heard(click=0.6, metal_hit=0.5, chain=0.4),
                  "signal": {"seconds_within_20db": 0.02, "share_above_200hz": 0.9}}]
        result = {"items": [{"name": "a", "best": "clicks.wav", "takes": takes}]}
        steps._judge_takes(result, {"a": ""}, {"a": ["wood_break"]}, soundkind.LIMITS)
        item = result["items"][0]
        self.assertEqual((item["best"], item["judged"]["status"]), ("break.wav", "WARNING"))

    def test_a_named_kind_decides_alone(self):
        from assetforge.steps import audio as steps

        def kept(said: str, right: float):
            takes = [{"path": "kind.wav", "seed": 1, "clap": 0.15, "score": 0.15, "kinds": heard(metal_hit=0.6)},
                     {"path": "words.wav", "seed": 2, "clap": right, "score": right, "kinds": heard(noise=0.6, wind=0.5, water=0.4, click=0.3)}]
            result = {"items": [{"name": "a", "best": "words.wav", "takes": takes}]}
            steps._judge_takes(result, {"a": said}, {"a": ["metal_hit"]}, soundkind.LIMITS)
            return result["items"][0]
        item = kept("metal_hit", 0.45)
        self.assertEqual((item["best"], item["judged"]["status"]), ("kind.wav", "PASS"))

    def test_another_entry_of_the_file_changes_nothing(self):
        from assetforge.steps import audio as steps

        def result():
            scores = heard(creak=0.3, wood_hit=0.4, **{"a rusty gate": 0.5, "an old ship": 0.45})
            take = {"path": "t1.wav", "clap": 0.2, "score": 0.2, "kinds": scores}
            return {"items": [{"name": "door", "best": "t1.wav", "takes": [take]}]}
        mine = result()
        steps._judge_takes(mine, {"door": ""}, {"door": ["creak"]}, soundkind.LIMITS)
        self.assertEqual((mine["items"][0]["judged"]["status"], mine["items"][0]["judged"]["rank"]), ("PASS", 2))
        self.assertEqual(mine["items"][0]["judged"]["of"], len(soundkind.KINDS))

    def test_the_caller_names_the_kind(self):
        self.assertEqual(soundkind.asked("a horse nickers", "wood_break, ice cracking"), ["wood_break", "ice cracking"])
        self.assertEqual(soundkind.asked("a horse nickers", "Thud"), ["thud"])
        self.assertEqual(soundkind.asked("a horse nickers", "off"), [])
        self.assertEqual(soundkind.texts("ice cracking")["ice cracking"], "ice cracking")
        self.assertEqual(soundkind.texts(), {name: spec[0] for name, spec in soundkind.KINDS.items()})
        self.assertLessEqual({"speech", "music", "tone", "engine", "glass", "gun"}, set(soundkind.KINDS))

    def test_a_soft_right_take_passes_and_a_wrong_one_with_a_good_match_does_not(self):
        soft = soundkind.judge(["horse"], 0.17, heard(horse=0.31, snort=0.33, bird=0.2))
        self.assertEqual((soft["status"], soft["rule"], soft["kind"], soft["rank"]), ("PASS", "kind", "horse", 2))
        wrong = soundkind.judge(["wood_break"], 0.38, heard(click=0.5, metal_hit=0.4, chain=0.3, wood_break=0.2), LONG)
        self.assertEqual((wrong["status"], wrong["rank"]), ("WARNING", 4))
        self.assertIn("number 4", wrong["detail"])
        self.assertIn("click", wrong["detail"])
        self.assertEqual(soundkind.judge(["wood_break"], 0.25, heard(click=0.5, metal_hit=0.4, chain=0.3, wood_break=0.2), named=True)["status"], "FAIL")
        self.assertGreater(soundkind.preference(soft), soundkind.preference(wrong))

    def test_a_kind_that_cannot_be_told_keeps_the_prompt_match(self):
        for match, status in ((0.30, "PASS"), (0.25, "WARNING"), (0.19, "FAIL")):
            for scores in (heard(music=0.6), None):
                verdict = soundkind.judge([], match, scores)
                self.assertEqual((verdict["status"], verdict["rule"], verdict["rank"]), (status, "prompt", None))
                self.assertEqual(soundkind.preference(verdict), 0)
        # A place near the top among scores that all say "no" proves nothing either.
        self.assertEqual(soundkind.judge(["horse"], 0.1, heard(horse=0.09))["status"], "FAIL")

    def test_a_click_or_a_boom_is_no_break(self):
        scores = heard(wood_break=0.5)
        self.assertEqual(soundkind.judge(["wood_break"], 0.4, scores, LONG)["status"], "PASS")
        click = soundkind.judge(["wood_break"], 0.4, scores, {"seconds_within_20db": 0.02, "share_above_200hz": 0.9})
        self.assertEqual(click["status"], "WARNING")
        self.assertIn("shorter than a break", click["detail"])
        boom = soundkind.judge(["wood_break"], 0.4, scores, {"seconds_within_20db": 0.9, "share_above_200hz": 0.1})
        self.assertIn("darker than a break", boom["detail"])
        thud = soundkind.judge(["thud"], 0.4, heard(thud=0.5), {"seconds_within_20db": 0.02, "share_above_200hz": 0.1})
        self.assertEqual(thud["status"], "PASS")        # a thud may be both: measured, not judged
        self.assertIn("10% of the energy above 200 Hz", thud["detail"])

    def test_every_limit_can_be_changed_and_the_recipe_has_the_same_defaults(self):
        scores, wrong = heard(click=0.5, metal_hit=0.4, chain=0.3, horse=0.2), heard(horse=0.1)
        for limits, args, status in (
            ({"kind_top": 4}, (["horse"], 0.1, scores), "PASS"),
            ({"kind_floor": 0.05}, (["horse"], 0.1, wrong), "PASS"),
            ({"match_floor": 0.02}, (["horse"], 0.05, heard(horse=0.5)), "PASS"),
            ({"match_pass": 0.1}, ([], 0.1), "PASS"),
            ({"match_warn": 0.05}, ([], 0.1), "WARNING"),
            ({"break_seconds": 0.5}, (["tear"], 0.4, heard(tear=0.5), LONG), "WARNING"),
            ({"break_high": 0.8}, (["tear"], 0.4, heard(tear=0.5), LONG), "WARNING"),
        ):
            self.assertNotEqual(soundkind.judge(*args)["status"], status, limits)
            self.assertEqual(soundkind.judge(*args, **({"limits": limits}))["status"], status, limits)
        params = json.loads((ROOT / "src/assetforge/data/recipes/audio-sfx.json").read_text(encoding="utf-8"))["params"]
        self.assertEqual({name: float(params[name]["default"]) for name in soundkind.LIMITS}, soundkind.LIMITS)
        music = json.loads((ROOT / "src/assetforge/data/recipes/audio-music.json").read_text(encoding="utf-8"))["params"]
        self.assertEqual(float(music["tempo_tolerance"]["default"]), musiccheck.TOLERANCE)
        self.assertIs(music["notch"]["default"], False)
        docs = (ROOT / "docs/RECIPES.md").read_text(encoding="utf-8")
        for name in (*soundkind.LIMITS, "kind", "tempo_tolerance", "notch"):
            self.assertIn(f"`{name}`", docs)

    @unittest.skipIf(np is None, "numpy is not installed")
    def test_the_two_measurements(self):
        noise = np.random.default_rng(1).normal(0, 0.2, RATE)
        t = np.arange(RATE) / RATE
        clicks = np.zeros(RATE)
        clicks[1000:1040] = clicks[30000:30040] = 0.8
        crack = noise * np.exp(-t * 6)
        boom = np.sin(2 * np.pi * 60 * t) * np.exp(-t * 4)
        measured = {name: audio_worker.signal_measures(sound.astype("float32"), RATE) for name, sound in
                    {"clicks": clicks, "crack": crack, "boom": boom, "rumble": crack + 0.5 * np.sin(2 * np.pi * 15 * t)}.items()}
        verdict = {name: soundkind.judge(["wood_break"], 0.4, heard(wood_break=0.5), found)["status"] for name, found in measured.items()}
        self.assertEqual(verdict, {"clicks": "WARNING", "crack": "PASS", "boom": "WARNING", "rumble": "PASS"}, measured)
        self.assertLess(measured["clicks"]["seconds_within_20db"], 0.03)
        self.assertAlmostEqual(measured["crack"]["seconds_within_20db"], 0.38, delta=0.12)
        self.assertLess(measured["boom"]["share_above_200hz"], 0.05)
        self.assertEqual(audio_worker.signal_measures(np.zeros(RATE), RATE), {"seconds_within_20db": 0.0, "share_above_200hz": 0.0})

    @unittest.skipIf(np is None, "numpy is not installed")
    def test_the_worker_scores_the_kinds_and_survives_a_failure(self):
        class Model:
            def __init__(self, request):
                pass

            def generate(self, text, seed, seconds, steps, cfg):
                return np.full(4800, 0.2, dtype="float32"), RATE

        class Clap:
            broken = False

            def similarity(self, text, sound, sr):
                return 0.33

            def kinds(self, texts, sound, sr):
                if self.broken:
                    raise ValueError("no such call")
                return {name: 0.1 for name in texts}

            def close(self):
                pass

        def job(tmp):
            request = {"out_dir": tmp, "items": [{"name": "a", "text": "a crack"}], "takes": 2, "clap": True, "kinds": {"click": "a click"}, "_result_path": Path(tmp) / "result.json"}
            result = {"items": []}
            with mock.patch.multiple(audio_worker, MossSFX=Model, Clap=Clap, write_wav=lambda *a: None, signal_stats=lambda *a: {"peak": 0.2, "quiet": 0.1, "seconds": 0.1, "clipped": 0, "f0": 0},
                                     create=True):
                audio_worker.sfx_job(request, result)
            return result

        with tempfile.TemporaryDirectory() as tmp:
            result = job(tmp)
            self.assertEqual(result["items"][0]["takes"][0]["kinds"], {"click": 0.1})
            self.assertIn("seconds_within_20db", result["items"][0]["takes"][1]["signal"])
            with mock.patch.object(Clap, "broken", True):
                result = job(tmp)
            self.assertIn("no such call", result["kinds_error"])
            self.assertEqual(result["items"][0]["takes"][1]["clap"], 0.33)


def beat(bpm: float, seconds: float = 24.0, every=(1.0,), noise: float = 0.002):
    """A click track: one short tick per beat, as loud as `every` says in turn."""
    sound = np.random.default_rng(2).normal(0, noise, int(seconds * RATE))
    t = np.arange(int(0.05 * RATE)) / RATE
    tick = 0.6 * np.sin(2 * np.pi * 900 * t) * np.exp(-t * 90)
    for n in range(int(seconds * bpm / 60)):
        at = int(round(n * 60 / bpm * RATE))
        part = sound[at:at + len(tick)]
        part += tick[:len(part)] * every[n % len(every)]
    return sound.astype("float32")


@unittest.skipIf(np is None, "numpy is not installed")
class Tempo(unittest.TestCase):
    def status(self, found, asked, **more):
        return musiccheck.tempo_check("t", found, asked, **more)["status"]

    def test_click_tracks(self):
        for bpm in (76, 96.5, 128, 150):
            found = musiccheck.tempo(beat(bpm), RATE, bpm)
            self.assertAlmostEqual(found["bpm"], bpm, delta=0.002 * bpm, msg=str(found))
            self.assertEqual(self.status(found, bpm), "PASS")

    def test_a_take_off_the_tempo_is_a_warning_with_both_numbers(self):
        found = musiccheck.tempo(beat(128), RATE, 126)
        check = musiccheck.tempo_check("t", found, 126)
        self.assertEqual(check["status"], "WARNING")
        self.assertIn("asked 126 bpm", check["detail"])
        self.assertIn("(+1.59 %, tolerance 1 %)", check["detail"])
        self.assertIn("seam", musiccheck.tempo_check("t", found, 126, loop=True)["detail"])
        self.assertEqual(self.status(found, 126, tolerance=2), "PASS")
        # Four pulses may be three beats of the tempo asked, so the beat is left open; the asked pulse is missing either way.
        across = musiccheck.tempo(beat(110), RATE, 88)
        self.assertIsNone(across["bpm"])
        self.assertIn("one of 82.5 bpm", across["why"])
        self.assertEqual(self.status(across, 88), "WARNING")

    def test_unknown_when_nothing_repeats(self):
        noise = np.random.default_rng(3).normal(0, 0.1, 20 * RATE)
        hum = 0.2 * np.sin(2 * np.pi * 220 * np.arange(20 * RATE) / RATE)
        for sound in (noise, hum, np.zeros(20 * RATE), beat(120, seconds=4)):
            found = musiccheck.tempo(sound, RATE, 120)
            self.assertIsNone(found["bpm"])
            self.assertTrue(found["why"])
            check = musiccheck.tempo_check("t", found, 120)
            self.assertEqual(check["status"], "NOT_TESTED")
            self.assertIn("unknown", check["detail"])

    def test_half_and_double_tempo(self):
        # Off-beats as loud as the beats: 90 or 180 is a matter of counting, the grid is right either way.
        found = musiccheck.tempo(self.grid(90, self.ROCK), RATE, 90)
        self.assertIsNone(found["bpm"])
        self.assertIn("half and double", found["why"])
        self.assertIn("90.0 or 180.0", found["why"])
        # Ticks at half the tempo asked: it may leave beats out or play at half speed.
        check = musiccheck.tempo_check("t", musiccheck.tempo(beat(60), RATE, 120), 120)
        self.assertEqual(check["status"], "NOT_TESTED", check["detail"])
        self.assertIn("half the tempo asked", check["detail"])


    def grid(self, bpm: float, hits, seconds: float = 24.0):
        """A loop on one grid: `hits` lists for each step of a beat which of low (kick), high (snare) and soft (hat) sound."""
        rng, t = np.random.default_rng(4), np.arange(int(0.15 * RATE)) / RATE
        voice = {"low": 0.9 * np.sin(2 * np.pi * 62 * t) * np.exp(-t * 20), "high": rng.normal(0, 0.4, len(t)) * np.exp(-t * 25),
                 "soft": 0.4 * np.diff(rng.normal(0, 0.3, len(t) + 1)) * np.exp(-t * 80)}
        sound = rng.normal(0, 0.001, int(seconds * RATE))
        bars = len(hits)
        for n in range(int(seconds * bpm / 60)):
            steps = hits[n % bars]
            for k, names in enumerate(steps):
                at = int(round((n + k / len(steps)) * 60 / bpm * RATE))
                for name in names.split():
                    part = sound[at:at + len(t)]
                    part += voice[name][:len(part)]
        return sound

    ROCK = (("low soft", "soft"), ("high soft", "soft"))
    TRIPLETS = (("low", "high", "high"),)

    def test_only_the_bar_is_heard(self):
        bar = (("low",), ("",), ("",), ("",))
        for asked in (160, 120):
            check = musiccheck.tempo_check("t", musiccheck.tempo(self.grid(160, bar), RATE, asked), asked)
            self.assertEqual(check["status"], "NOT_TESTED", check["detail"])

        for bpm, asked in ((160, 120), (100, 150), (120, 160)):       # the beat is heard, and it is another one
            check = musiccheck.tempo_check("t", musiccheck.tempo(self.grid(bpm, self.ROCK), RATE, asked), asked)
            self.assertEqual(check["status"], "WARNING", check["detail"])

    def test_another_tempo_on_the_same_grid_does_not_pass(self):
        for bpm, asked in ((140, 93), (120, 80), (150, 100)):       # every third eighth note is steady too
            found = musiccheck.tempo(self.grid(bpm, self.ROCK), RATE, asked)
            check = musiccheck.tempo_check("t", found, asked)
            self.assertEqual(check["status"], "WARNING", check["detail"])
            self.assertIn("the accents fit", check["detail"])
            self.assertIsNone(found["bpm"])
        # Even ticks at twice the tempo asked fit three to the beat as well as two.
        sixteenths = (("low soft", "soft", "soft", "soft"), ("high soft", "soft", "soft", "soft"))
        for bpm, asked in ((120, 96), (100, 80), (140, 112)):       # every fifth sixteenth
            check = musiccheck.tempo_check("t", musiccheck.tempo(self.grid(bpm, sixteenths), RATE, asked), asked)
            self.assertEqual(check["status"], "WARNING", check["detail"])
        for sound, asked in ((self.grid(90, self.TRIPLETS), 135), (beat(120), 40), (beat(160), 80)):
            check = musiccheck.tempo_check("t", musiccheck.tempo(sound, RATE, asked), asked)
            self.assertEqual(check["status"], "NOT_TESTED", check["detail"])
        waltz = (("low", "soft"), ("high", "soft"), ("high", "soft"))
        for bpm, hits in ((72, self.ROCK), (96, self.ROCK), (140, self.ROCK), (90, self.TRIPLETS), (140, waltz), (120, sixteenths)):
            found = musiccheck.tempo(self.grid(bpm, hits), RATE, bpm)
            self.assertEqual(self.status(found, bpm), "PASS", (bpm, found))


@unittest.skipIf(np is None, "numpy is not installed")
class SteadyTones(unittest.TestCase):
    TONES = (13224.0, 15568.0)

    def music(self, seconds=16.0):
        """Stereo: beats and a chord over soft noise, and two thin tones 50 dB down."""
        t = np.arange(int(seconds * RATE)) / RATE
        clean = np.stack([beat(100, seconds, noise=0.003), beat(100, seconds, noise=0.003)], 1).astype("float64")
        clean += 0.1 * (np.sin(2 * np.pi * 220 * t) + np.sin(2 * np.pi * 330 * t))[:, None]
        clean += np.random.default_rng(5).normal(0, 0.003, clean.shape)
        return clean, sum(0.003 * np.sin(2 * np.pi * hz * t) for hz in self.TONES)[:, None]

    def test_only_steady_narrow_tones_are_found(self):
        clean, tones = self.music()
        self.assertEqual(musiccheck.steady_tones(clean, RATE), [])
        found = musiccheck.steady_tones(clean + tones, RATE)
        self.assertEqual([round(tone["hz"]) for tone in found], list(map(round, self.TONES)))
        self.assertEqual(musiccheck.tones_check("t", found)["status"], "WARNING")
        self.assertIn("13224 Hz", musiccheck.tones_check("t", found)["detail"])
        self.assertEqual(musiccheck.tones_check("t", None, "needs numpy")["status"], "NOT_TESTED")
        for sound, rate, why in ((clean[:2 * RATE], RATE, "shorter than 3.1 s"), (clean, 16000, "16000 Hz")):      # not looked at is no PASS
            self.assertIsNone(musiccheck.steady_tones(sound, rate))
            self.assertIn(why, musiccheck.tones_unheard(sound, rate))
        self.assertEqual(musiccheck.tones_unheard(clean, RATE), "")
        t = np.arange(len(clean)) / RATE
        whistle = 0.003 * np.sin(2 * np.pi * 11000 * t) * (t < 3)             # one held note
        slide = 0.003 * np.sin(2 * np.pi * (10500 * t + 30 * t ** 2))          # no fixed frequency
        for other in (whistle, slide):
            self.assertEqual(musiccheck.steady_tones(clean + other[:, None], RATE), [])

    @unittest.skipUnless(FFMPEG and shutil.which("ffprobe"), "ffmpeg is not available")
    def test_the_notch_takes_the_tones_and_leaves_the_rest(self):
        clean, tones = self.music()
        with tempfile.TemporaryDirectory() as tmp:
            source, out, rest = (Path(tmp) / name for name in ("in.wav", "out.wav", "rest.wav"))
            for path, sound in ((source, clean + tones), (rest, clean)):
                raw = path.with_suffix(".f32")
                raw.write_bytes(sound.astype("<f4").tobytes())
                audioedit._run([FFMPEG, "-v", "error", "-y", "-f", "f32le", "-ar", str(RATE), "-ac", "2", "-i", str(raw), "-c:a", "pcm_f32le", str(path)])
            before, rate = musiccheck.read(FFMPEG, source)
            self.assertEqual((before.shape, rate), (clean.shape, RATE))
            audioedit.notch(FFMPEG, source, out, [tone["hz"] for tone in musiccheck.steady_tones(before, rate)])
            after, _ = musiccheck.read(FFMPEG, out)
            audioedit.notch(FFMPEG, rest, out, list(self.TONES))
            untouched, _ = musiccheck.read(FFMPEG, out)
        self.assertEqual(after.shape, before.shape)
        middle = slice(4 * RATE, 12 * RATE)
        window, freqs = np.hanning(8 * RATE), np.fft.rfftfreq(8 * RATE, 1 / RATE)

        def level(sound, hz):
            power = np.abs(np.fft.rfft(sound[middle, 0] * window)) ** 2
            return 10 * np.log10(power[np.abs(freqs - hz) < 0.5].sum())

        for hz in self.TONES:
            self.assertGreaterEqual(level(before, hz) - level(after, hz), 30)
        # What it does to a sound without the tones: 50 dB under it in all, 0.1 dB in every band away from the notches.
        change = untouched - clean
        self.assertLess(10 * np.log10((change ** 2).mean() / (clean ** 2).mean()), -50)
        power = [np.abs(np.fft.rfft(sound[middle, 0] * window)) ** 2 for sound in (clean, untouched)]
        for low, high in ((20, 200), (200, 2000), (2000, 12000), (13300, 15400), (15700, 20000)):
            band = (freqs >= low) & (freqs < high)
            self.assertAlmostEqual(10 * np.log10(power[1][band].sum() / power[0][band].sum()), 0, delta=0.1)


class GpuMemory(unittest.TestCase):
    def setUp(self):
        patched = mock.patch.dict(os.environ, {"ASSETFORGE_GPU_PREFLIGHT": "1", "ASSETFORGE_JSON": "1"})
        patched.start()
        self.addCleanup(patched.stop)
        for name in ("ASSETFORGE_GPU_MEMORY_WAIT", "ASSETFORGE_AUDIO_MIN_FREE_MIB"):
            os.environ.pop(name, None)
        self.addCleanup(setattr, gpuwatch, "_CACHE", None)
        self.addCleanup(setattr, gpuwatch, "_NOTED", None)
        self.now = 0.0

    def card(self, *free, total=16376, tenants=({"pid": 7, "name": "python.exe", "what": "ComfyUI\\main.py"},), others=("game.exe",)):
        """A probe that reads the given free amounts in turn, then the last one for good."""
        left = list(free)

        def probe():
            amount = left.pop(0) if len(left) > 1 else left[0]
            return None if amount is None else {"util": 5, "used_mib": total - amount, "total_mib": total, "free_mib": amount,
                                                "tenants": list(tenants), "others": list(others)}
        return probe

    def wait(self, probe, **more):
        def sleep(seconds):
            self.now += seconds
        self.said = []
        return gpuwatch.wait_for_memory(10500, "moss-sfx", told=self.said.append, probe=probe, clock=lambda: self.now, sleep=sleep, **more)

    def test_enough_memory_does_not_wait(self):
        self.assertEqual(self.wait(self.card(12000)), 0)
        self.assertEqual(self.said, [])

    def test_waits_until_another_program_gives_it_back(self):
        self.assertAlmostEqual(self.wait(self.card(500, 500, 11000)), 10)
        self.assertEqual(len(self.said), 1)
        self.assertIn("ComfyUI", self.said[0])
        self.assertIn("at most 300 s", self.said[0])

    def test_fails_after_the_limit_and_names_who_is_there(self):
        with self.assertRaises(gpuwatch.GpuFull) as caught:
            self.wait(self.card(900), limit=20)
        self.assertEqual(self.now, 20)
        for part in ("python.exe (ComfyUI\\main.py)", "10500 MiB", "900 of 16376", "waited 20 s", "ASSETFORGE_GPU_MEMORY_WAIT"):
            self.assertIn(part, str(caught.exception))
        with self.assertRaises(gpuwatch.GpuFull) as caught:
            self.wait(self.card(900, tenants=()), limit=0)
        self.assertIn("game.exe", str(caught.exception))
        os.environ["ASSETFORGE_GPU_MEMORY_WAIT"] = "7"
        self.now = 0.0
        with self.assertRaises(gpuwatch.GpuFull):
            self.wait(self.card(900))
        self.assertEqual(self.now, 7)

    def test_goes_on_where_waiting_cannot_help(self):
        self.assertEqual(self.wait(self.card(None)), 0)                 # no nvidia-smi, or no answer
        self.assertEqual(self.wait(self.card(500, total=8192)), 0)      # the card never has that much
        self.assertAlmostEqual(self.wait(self.card(8000), limit=10), 10)       # tight, not hopeless: the worker warns
        os.environ["ASSETFORGE_AUDIO_MIN_FREE_MIB"] = "0"
        self.assertEqual(self.wait(self.card(10)), 0)
        for word in ("nan", "-1", "inf", "lots"):       # no number: the default, not "off"
            os.environ["ASSETFORGE_AUDIO_MIN_FREE_MIB"] = os.environ["ASSETFORGE_GPU_MEMORY_WAIT"] = word
            with self.assertRaises(gpuwatch.GpuFull):
                self.wait(self.card(10))
        os.environ.pop("ASSETFORGE_GPU_MEMORY_WAIT")
        os.environ.pop("ASSETFORGE_AUDIO_MIN_FREE_MIB")
        os.environ["ASSETFORGE_GPU_PREFLIGHT"] = "0"
        self.assertEqual(self.wait(self.card(10)), 0)

    def test_the_lock_fails_before_the_job_and_is_free_again(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"ASSETFORGE_GPU_LOCK": str(Path(tmp) / "gpu.lock"), "ASSETFORGE_GPU_MEMORY_WAIT": "0"}), \
                mock.patch.object(gpuwatch, "snapshot", self.card(100)):
            with self.assertRaisesRegex(audio.AudioError, "ComfyUI"), audio.gpu_lock(wait=0, need_mib=10500, what="moss-sfx"):
                self.fail("the job started")
            entered = []
            with audio.gpu_lock(wait=0):             # a job nobody measured is not held up
                entered.append(1)
                with audio.gpu_lock(need_mib=10500):     # nor is a step inside a job that already runs
                    entered.append(2)
            self.assertEqual(entered, [1, 2])

    def test_the_sound_effect_worker_asks_for_its_memory(self):
        asked = {}

        class Stop(Exception):
            pass

        def lock(wait=None, need_mib=0, what=""):
            asked[what] = need_mib
            raise Stop

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(audio, "gpu_lock", lock), mock.patch.object(audio, "runtime_python", lambda name: Path(sys.executable), create=True), \
                mock.patch.object(audio, "available", lambda name: True, create=True), mock.patch.object(audio, "models_cached", lambda name: False):
            for engine in ("moss-sfx", "qwen3-tts"):
                with self.assertRaises(Stop):
                    audio.run_worker("sfx", {"job": "sfx", "engine": engine}, Path(tmp), 5)
        self.assertEqual(asked, {"moss-sfx": audio_worker.NEED_MIB["moss-sfx"], "qwen3-tts": 0})


if __name__ == "__main__":
    unittest.main()
