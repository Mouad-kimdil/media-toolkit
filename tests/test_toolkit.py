"""Offline tests. Run with:  venv/bin/python -m unittest discover tests"""

import builtins
import contextlib
import hashlib
import http.server
import importlib
import io
import random
import re
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import xml.etree.ElementTree
import zipfile
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import anime
import arabic_subs
import check_setup
import check_up
import downloads
import figures
import fitting
import following
import history
import main
import movies
import my_links
import my_list
import numpy as np
import parts
import pdf_commands
import pdf_dark_mode
import pdf_files
import pdf_to_epub
import pdf_to_text
import searchable_pdf
import text_layer
import picker
import picture_menu
import player_shim
import players
import pymupdf
import right_to_left
import settings
import skip_songs
import sources
import subtitle_look
import sync
import translate
import typewriter
import ui
import video_download
import video_subtitles
import viu
import watch
import watch_link
from arabic_subs import Captions, Episode, Title

ARABIC_SRT = "1\n00:00:01,000 --> 00:00:02,000\nمرحبا\n"
ENGLISH_SRT = "1\n00:00:05,000 --> 00:00:06,000\nHello\n"


class Quiet(unittest.TestCase):
    def setUp(self):
        self.out = io.StringIO()
        redirect = contextlib.redirect_stdout(self.out)
        redirect.__enter__()
        self.addCleanup(redirect.__exit__, None, None, None)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = folder.name
        arabic_subs._state.clear()  # and never touch the real cache
        self.patch(arabic_subs, "CACHE_DIR", os.path.join(self.dir, "cache"))
        self.patch(following, "FILE", os.path.join(self.dir, "following.json"))
        self.patch(settings, "FILE", os.path.join(self.dir, "settings", "settings.json"))
        self.patch(sys, "argv", ["tool"])

    def patch(self, target, name, *args, **kwargs):
        patcher = mock.patch.object(target, name, *args, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()


class SubtitleServer(Quiet):
    """A real local server plays the subtitle index, so the actual HTTP handling is tested."""

    def setUp(self):
        super().setUp()
        self.requests, self.status, self.languages = [], 200, ["ara", "eng"]
        test = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                test.requests.append(self.path)
                self.send_response(test.status)
                if test.status == 429:
                    self.send_header("Retry-After", "3563")
                self.end_headers()
                links = [{"lang": code, "url": f"https://files/{code}"} for code in test.languages]
                self.wfile.write(json.dumps({"subtitles": links}).encode())

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.patch(arabic_subs, "SUBTITLES", f"http://127.0.0.1:{server.server_port}")
        files = {"https://files/ara": ARABIC_SRT, "https://files/eng": ENGLISH_SRT}
        self.patch(arabic_subs, "fetch_subtitle", side_effect=lambda url, arabic: files.get(url))
        self.patch(translate, "is_ready", return_value=True)
        self.patch(translate, "translate_lines", side_effect=lambda lines: ["ترجمة" for _ in lines])

    def names(self, *args, **kwargs):
        return [os.path.basename(f) for f in arabic_subs.get_arabic(*args, **kwargs)]

    def test_human_arabic_is_preferred_and_asked_once(self):
        self.assertEqual(self.names("series/tt1:1:1"), ["arabic-1.ar.srt"])
        arabic_subs._state.clear()  # a new run
        self.assertEqual(self.names("series/tt1:1:1"), ["arabic-1.ar.srt"])
        self.assertEqual(len(self.requests), 1)

    def test_missing_arabic_is_translated(self):
        self.languages = ["eng"]
        files = arabic_subs.get_arabic("series/tt1:1:2")
        self.assertEqual(os.path.basename(files[0]), "translated.ar.srt")
        with open(files[0], encoding="utf-8") as f:
            self.assertIn("ترجمة", f.read())
        self.assertIn("translated", arabic_subs.describe(files))

    def test_real_length_of_an_episode(self):
        late = translate.to_srt([*((t, t + 6, "Hi") for t in range(0, 3001, 100)), (5400, 5401, "Visit our site")])
        arabic_subs.fetch_subtitle.side_effect = lambda url, arabic: ARABIC_SRT if arabic else late
        first = arabic_subs.spoken_minutes("series/tt1:1:1")
        self.assertEqual(max(first), 50.1)  # without the advert
        count = len(self.requests)
        self.assertEqual(arabic_subs.spoken_minutes("series/tt1:1:1"), first)
        self.assertEqual(len(self.requests), count)  # from the disk
        self.assertEqual(arabic_subs.spoken_minutes(""), [])
        arabic_subs.fetch_subtitle.side_effect = lambda url, arabic: None
        self.assertEqual(arabic_subs.spoken_minutes("series/tt1:1:2"), [])

    def test_answers_that_come_in_while_others_are_saved(self):
        write = json.dump

        def slowly(state, file):
            for number, _ in enumerate(state["links"]):  # meanwhile another series gets its answer
                arabic_subs._state["links"][f"series/other:{number}"] = [time.time(), {"ara": ["a"], "eng": []}]
            write(state, file)

        self.patch(arabic_subs.json, "dump", slowly)
        arabic_subs._load_state()["links"]["series/tt1:1:1"] = [time.time(), {"ara": ["a"], "eng": []}]
        arabic_subs._save_state()
        arabic_subs._save_state()
        arabic_subs._state.clear()
        self.assertEqual(set(arabic_subs._load_state()["links"]), {"series/tt1:1:1", "series/other:0"})

    def test_block_is_respected_and_explained(self):
        self.status = 429
        self.assertEqual(self.names("movie/tt1"), [])
        self.assertEqual(self.names("movie/tt2"), [])
        self.assertEqual(len(self.requests), 1)  # no retry, and nothing more after the block
        self.assertIn("about 60 min", arabic_subs.describe([]))

    def test_a_video_site_that_refuses_is_left_alone(self):
        self.status = 429
        refusing = arabic_subs.SUBTITLES
        self.patch(arabic_subs, "SUBTITLES", "https://other")
        arabic_subs._wants_a_pause.clear()
        self.addCleanup(arabic_subs._wants_a_pause.clear)
        for _ in range(3):
            self.assertIsNone(arabic_subs._fetch(refusing + "/api/timedtext?v=1"))
        self.assertEqual(len(self.requests), 1)
        arabic_subs.explain_refusal("https://files/x")
        self.assertEqual(self.out.getvalue(), "")
        arabic_subs.explain_refusal(refusing + "/y")
        self.assertIn("own Arabic subtitles", self.out.getvalue())
        arabic_subs.fetch_subtitle.side_effect = lambda url, arabic: None
        self.assertEqual(arabic_subs.get_arabic("", arabic_subs.Captions(english=refusing + "/y")), [])
        self.assertIn("its own subtitles, but the site refuses", self.out.getvalue())

    def test_subtitles_of_a_video_are_kept(self):
        link = lambda ei, lang="ar": f"https://www.youtube.com/api/timedtext?v=abc&ei={ei}&expire=5{ei}&lang={lang}&fmt=srt&signature={ei}"
        self.assertEqual(arabic_subs.digest(link("1")), arabic_subs.digest(link("2")))
        self.assertNotEqual(arabic_subs.digest(link("1")), arabic_subs.digest(link("1", "en")))
        fetch = arabic_subs.fetch_subtitle
        fetch.side_effect = lambda url, arabic: ARABIC_SRT
        for ei in "123":
            self.assertEqual(self.names("", arabic_subs.Captions(arabic=link(ei))), ["arabic-own.ar.srt"])
        self.assertEqual(fetch.call_count, 1)

    def test_video_captions_work_while_blocked(self):
        self.status = 429
        captions = arabic_subs.Captions(english="https://files/eng")
        self.assertEqual(self.names("movie/tt1", captions), ["translated.ar.srt"])


class SubtitleFiles(Quiet):
    def fetch(self, raw, arabic):
        with mock.patch.object(arabic_subs, "_fetch", return_value=raw):
            return arabic_subs.fetch_subtitle("https://x", arabic)

    def test_wrong_files_are_rejected(self):
        self.assertIsNone(self.fetch(b"<html>error</html>", True))
        self.assertIsNone(self.fetch(ENGLISH_SRT.encode(), True))
        self.assertIsNone(self.fetch(ARABIC_SRT.encode(), False))
        self.assertEqual(self.fetch(ARABIC_SRT.encode("cp1256"), True), ARABIC_SRT)

    def test_formats(self):
        vtt = "WEBVTT\n\n00:01.000 --> 00:02.500 align:start\n<c>Hi</c> there\n\n00:03.000 --> 00:04.000\n[music]\n"
        self.assertEqual(translate.parse_cues(vtt), [(1.0, 2.5, "Hi there")])
        ass = "[Script Info]\nDialogue: 0,0:00:01.00,0:00:02.50,D,,0,0,0,,{\\i1}Well, hi\\Nyou\n" \
              "Dialogue: 0,0:00:01.00,0:00:02.50,Sign,,0,0,0,,{\\pos(1,2)}SHOP\n"
        self.assertEqual(translate.parse_cues(ass), [(1.0, 2.5, "Well, hi\nyou")])
        self.assertEqual(translate.parse_cues(translate.to_srt([(3661.5, 3662.0, "a\nb")])), [(3661.5, 3662.0, "a\nb")])

    def test_translation_keeps_timing_speakers_and_split_sentences(self):
        srt = translate.to_srt([(1, 2, "I went to the"), (2.1, 3, "old house."), (5, 6, "– Who?\n– Me!")])
        with mock.patch.object(translate, "translate_lines", side_effect=lambda lines: [s.upper() for s in lines]):
            cues = translate.parse_cues(translate.translate_subtitle(srt).replace("- ", "-"))
        self.assertEqual([c[:2] for c in cues], [(1, 2), (2.1, 3), (5, 6)])
        self.assertEqual(" ".join(c[2] for c in cues[:2]), "I WENT TO THE OLD HOUSE.")
        self.assertEqual(cues[2][2], "-WHO?\n-ME!")


class Catalogue(Quiet):
    def details(self, media, mapping, found=()):
        title = arabic_subs._anime_title({"id": 1, "title": {"english": "Naruto"}, **media})
        with mock.patch.object(arabic_subs, "fetch_json", return_value=mapping), \
             mock.patch.object(arabic_subs, "_search_catalogue", return_value=list(found)):
            arabic_subs.load_anime_details(title)
        return title

    def test_every_aired_episode_is_listed_with_its_real_season(self):
        episodes = {"1": {"seasonNumber": 2, "episodeNumber": 1}, "2": {"seasonNumber": 0, "episodeNumber": 7},
                    "3": {"seasonNumber": 2, "episodeNumber": 3, "airDate": "2999-01-01"}, "S1": {}}
        title = self.details({"format": "TV", "episodes": 3}, {"mappings": {"imdb_id": "tt9"}, "episodes": episodes})
        self.assertEqual([e.subtitle_id for e in title.episodes], ["series/tt9:2:1", "series/tt9:0:7"])

    def test_episodes_are_listed_even_without_any_mapping(self):
        title = self.details({"format": "TV", "episodes": None, "nextAiringEpisode": {"episode": 4}}, None)
        self.assertEqual([(e.number, e.subtitle_id) for e in title.episodes], [(1, ""), (2, ""), (3, "")])

    def test_missing_imdb_id_needs_an_exact_name(self):
        near, exact = Title("Naruto Shippuden", "series", "tt1"), Title("NARUTO", "series", "tt2")
        self.assertEqual(self.details({"format": "TV", "episodes": 1}, None, [near, exact]).imdb_id, "tt2")
        self.assertEqual(self.details({"format": "TV", "episodes": 1}, None, [near]).imdb_id, "")

    def test_exact_names_come_first(self):
        found = {"movie": [Title("El Camino", "movie", "tt1")], "series": [Title("Breaking Bad", "series", "tt2")]}
        self.patch(arabic_subs, "_search_justwatch", return_value=[])
        with mock.patch.object(arabic_subs, "_search_catalogue", side_effect=lambda kind, q: found[kind]):
            names = [t.name for t in arabic_subs.search_movies_and_series("breaking bad")]
        self.assertEqual(names, ["Breaking Bad", "El Camino"])

    def test_two_catalogues_are_searched(self):
        show = lambda name, number: Title(name, "series", f"tt{number}")
        first = self.patch(arabic_subs, "_search_catalogue", return_value=[])
        node = lambda name, number: {"node": {"objectType": "SHOW", "content": {
            "title": name, "originalReleaseYear": 2016, "externalIds": {"imdbId": number and f"tt{number}"}}}}
        answer = {"data": {"popularTitles": {"edges": [node("Guardian: The Great God", 1), node("Something else", 2), node("No number", None)]}}}
        self.patch(arabic_subs, "fetch_json", return_value=answer)
        found = lambda query: [t.imdb_id for t in arabic_subs.search_movies_and_series(query)]
        self.assertEqual(found("goblin"), ["tt1"])  # known by another name; the unsure ones are left out
        first.side_effect = lambda kind, query: [show("Goblin", 5)] if kind == "series" else []
        self.assertEqual(found("goblin"), ["tt5", "tt1"])  # the exact name first
        first.side_effect = lambda kind, query: [show("Goblin", 5), show("Guardian: The Great God", 1)] if kind == "series" else []
        self.assertEqual(found("goblin"), ["tt1", "tt5"])  # unless both catalogues know the other one by this name
        first.side_effect = lambda kind, query: [show("The Great God", 7)] if kind == "movie" else [show("x", 6), show("God", 1)]
        answer["data"]["popularTitles"]["edges"][0]["node"]["content"]["title"] = "The Great God"
        best = arabic_subs.search_movies_and_series("the great god")[0]
        self.assertEqual((best.imdb_id, best.name, best.other_names), ("tt1", "The Great God", ["God"]))
        first.side_effect = lambda kind, query: None
        self.assertEqual(found("goblin"), ["tt1"])
        arabic_subs.fetch_json.return_value = None
        self.assertIsNone(arabic_subs.search_movies_and_series("goblin"))

    def test_runtime_formats(self):
        for text, minutes in (("148 min", 148), ("2h28min", 148), ("2h", 120), ("", 0)):
            self.assertEqual(arabic_subs.parse_runtime(text), minutes)


class Sources(Quiet):
    def setUp(self):
        super().setUp()
        self.anime = Title("Naruto", "series", anilist={"id": 1}, runtime=23)
        self.anime.rivals = picker.rival_names(self.anime, [self.anime, Title("Naruto: Shippuden", "series")])

    def test_episode_numbers(self):
        for text, expected in (
            ("Show S02E05 1080p", (2, {5})), ("Show 2x05", (2, {5})), ("Show Season 3 Episode 12", (3, {12})),
            ("NARUTO VF - EP05 - Recalés ?", (None, {5})), ("One-Punch Man #01 “x”", (None, {1})),
            ("ناروتو الحلقة 7", (None, {7})), ("The 2nd Season Ep. 4", (2, {4})), ("Apollo 13", (None, set())),
        ):
            self.assertEqual(sources.episode_in(text), expected, text)

    def test_episode_numbers_in_other_languages(self):
        for text, expected in (
            ("Diriliş Ertuğrul 27. Bölüm", (None, {27})), ("Çukur 2. Sezon 5. Bölüm", (2, {5})), ("꽃보다 남자 2회", (None, {2})),
            ("如懿傳 第1季 第5集", (1, {5})), ("La casa de papel temporada 2 capítulo 3", (2, {3})),
            ("باب الحارة الجزء الثاني الحلقة 3 الثالثة", (2, {3})), ("الهيبة الحلقة الثانية عشرة", (None, {12})),
            ("الحلقة الثانية والعشرون", (None, set())), ("الحلقه ٥", (None, {5})), ("باب الحارة ج2 ح5", (2, {5})),
        ):
            self.assertEqual(sources.episode_in(text), expected, text)

    def test_spelling_does_not_matter(self):
        for name, text in (("قيامة أرطغرل", "مسلسل قيامه ارطغرل"), ("Diriliş: Ertuğrul", "DİRİLİŞ ERTUGRUL"), ("琅琊榜", "琅琊榜第2集")):
            self.assertTrue(sources.names_match([name], text), text)
        self.assertFalse(sources.names_match(["坑"], "坑王驾到"))

    def test_seasons_without_the_word(self):
        gate = Title("The Gate", "series", other_names=["باب الحارة", "Kapı"], runtime=45,
                     episodes=[Episode(n, season=s) for s in (1, 2) for n in range(1, 31)])
        first, later = gate.episodes[1], gate.episodes[32]
        wanted = lambda text, episode: sources.is_wanted(text, gate, episode)
        self.assertTrue(wanted("مسلسل باب الحارة الحلقة 2", first))
        self.assertFalse(wanted("مسلسل باب الحارة 10 - الحلقة 2", first))
        self.assertTrue(wanted("Kapı 2. Bölüm", first))
        self.assertTrue(wanted("مسلسل باب الحارة 2 الحلقة 3", later))
        self.assertTrue(wanted("Kapı 33. Bölüm", later))  # counted through all seasons
        self.assertFalse(wanted("Kapı 3. Bölüm", later))
        self.assertFalse(wanted("Kapı 2. Bölüm Fragmanı", first))

    def test_something_else_with_the_same_name(self):
        fire = Title("Nirvana in Fire", "series", year="2015", runtime=45)
        self.assertFalse(sources.is_wanted("[Nirvana in Fire II] Episode 02", fire, Episode(2)))
        self.assertFalse(sources.is_wanted('[FF] "Nirvana in Fire" || EPISODE 2', fire, Episode(2)))
        other = {"title": "Nirvana in Fire 2022 Episode 2", "duration": 2700, "url": "other", "channel_is_verified": True}
        self.patch(sources, "_on_youtube", return_value=[other, {"title": "Nirvana in Fire Episode 2", "duration": 2700, "url": "it"}])
        self.assertEqual([s.url for s in sources.on_youtube(fire, Episode(2))], ["it", "other"])
        self.assertFalse(sources._other_year("Blade Runner 2049 (2017)", Title("Blade Runner 2049", "movie", year="2017")))
        self.assertFalse(sources._other_year("2012 full movie", Title("2012", "movie", year="2009")))

    def test_original_and_arabic_names(self):
        def known(original, arabic, *countries):
            return [{"content": {"originalTitle": original, "productionCountries": list(countries)}, "arabic": {"title": arabic}}]
        pit = Title("The Pit", "series", episodes=[Episode(n, season=s) for s in (1, 2) for n in (1, 2)])
        names = sources.local_names(pit, known("Çukur", "الحفرة", "TR"))
        self.assertEqual((names, pit.other_names), ([("Çukur", "tr"), ("الحفرة", "ar")], ["Çukur", "الحفرة"]))
        self.assertEqual(sources.local_names(pit, known("Çukur", "الحفرة", "TR")), names)  # also the second time
        self.assertEqual(sources.local_queries(pit, pit.episodes[1], names), ["Çukur 2. Bölüm", "الحفرة الحلقة 2"])
        self.assertEqual(sources.local_queries(pit, pit.episodes[3], names), ["Çukur 4. Bölüm", "الحفرة الجزء 2 الحلقة 2"])
        self.assertEqual(sources.local_queries(pit, None, names), ["Çukur tek parça", "الحفرة فيلم كامل"])
        self.assertEqual(sources.local_names(Title("Lost", "series"), known("Lost", "Lost", "US")), [])

    def test_people_who_talk_about_an_episode_are_left_out(self):
        for text in ("Naruto Episode 5 reactions", "Naruto Episode 5 After Show", "ناروتو الحلقة 5 ردة فعل", "Naruto 5화 풀리액션"):
            self.anime.other_names = ["ناروتو"]
            self.assertFalse(sources.is_wanted(text, self.anime, Episode(5)), text)
        self.assertTrue(sources.length_fits(21, self.anime, Episode(5)))
        self.assertFalse(sources.length_fits(17, self.anime, Episode(5)))  # an anime is always as long as it says
        self.assertTrue(sources.length_fits(35, Title("Lost", "series", runtime=45), Episode(5)))

    def test_only_videos_as_long_as_the_episode_are_listed(self):
        show = Title("Nine Puzzles", "series", runtime=55)
        video = lambda name, minutes, **more: {"title": f"Nine Puzzles Episode 1 {name}", "duration": minutes * 60, "url": name, "channel": "x", **more}
        self.patch(sources, "_on_youtube", return_value=[
            video("so good", 40), video("same name", 46, channel_is_verified=True), video("all in one", 70), video("whole", 53)])
        find = lambda *spoken: [s.url for s in sources.on_youtube(show, Episode(1), (), lambda: list(spoken))]
        self.assertEqual(find(52.1), ["whole"])
        self.assertEqual(find(30.2, 52.1), ["whole"])  # one version of the subtitles is enough
        self.assertEqual(self.out.getvalue(), "")
        self.assertEqual(find(), ["same name"])  # nothing to compare with: only official channels
        self.assertIn("Left out 3 that couldn't be checked: there are no subtitles", self.out.getvalue())
        self.patch(sources, "subtitles_paused", return_value=True)
        find()
        self.assertIn("try again in a few minutes", self.out.getvalue())
        for minutes, last, wanted in ((23.6, 22.9, True), (17, 22.9, False), (30, 22.9, False), (62.7, 62.8, True), (134, 120, True), (115, 120, True)):
            self.assertEqual(sources.is_whole(minutes, [last]), wanted, minutes)

    def test_other_things_of_the_same_length(self):
        skin = Title("Under the Skin", "series", runtime=40, other_names=["猎罪图鉴"])
        video = lambda name, channel, **more: {"title": name, "duration": 2400, "url": channel, "channel": channel, **more}
        self.patch(sources, "_on_youtube", return_value=[
            video("Blacksad: Under the Skin Episode 20 Finale", "Purity Gaming", channel_is_verified=True),
            video("Friday Episode 20: Under the Skin", "archaeology"), video("behind the culprit | 猎罪图鉴 EP20", "Linmon")])
        found = sources.on_youtube(skin, Episode(20), [("猎罪图鉴", "zh")], lambda: [38.0])
        self.assertEqual([s.url for s in found], ["Linmon", "archaeology"])

    def test_a_plain_search_finds_what_the_exact_ones_miss(self):
        video = {"title": "[The Truth Within] EP01 | YOUKU", "duration": 2760, "url": "v", "channel": "YOUKU", "channel_is_verified": True}
        search = self.patch(sources, "_on_youtube", side_effect=lambda query: [video] if query == "The Truth Within episode 1" else [])
        show = Title("The Truth Within", "series", runtime=45)
        self.assertEqual([s.url for s in sources.on_youtube(show, Episode(1), (), lambda: [])], ["v"])
        search.reset_mock()
        sources.on_youtube(show, Episode(1, season=2))
        self.assertEqual([call.args[0] for call in search.call_args_list], ["The Truth Within season 2 episode 1"])

    def test_another_season_without_a_space(self):
        skin = Title("Under the Skin", "series", other_names=["猎罪图鉴"])
        self.assertTrue(sources.is_wanted("【ENG SUB】Under the Skin ▶ EP 01", skin, Episode(1)))
        self.assertFalse(sources.is_wanted("ENG SUB【Under The Skin2】EP01——", skin, Episode(1)))
        self.assertFalse(sources.is_wanted("【猎罪图鉴2】第1集", skin, Episode(1)))

    def test_a_short_name_inside_a_longer_one(self):
        place = lambda text, *names: sources._place_of_name(text, Title(names[0], "series", other_names=list(names[1:])))
        for text, name, wanted in (
            ("[Full/K-Drama] Stranger EP.2 | #Engsub #ChoSeungwoo", "Stranger", 0), ("[CC/FULL] Dr.Stranger EP02 | 닥터이방인", "Stranger", 2),
            ("NARUTO VOSTFR - EP05 - Recalés ?", "Naruto", 0), ("NARUTO SHIPPUDEN - EP05 VOSTFR", "Naruto", 2),
            ('TWICE REALITY "TIME TO TWICE" DEATH NOTE EP.02', "Death Note", 1), ("مسلسل الهيبة | الحلقة 2 | بطولة", "الهيبة", 0),
            ("المسلسل الكوري المعالج الحلقه الثانيه", "المعالج", 0), ("Çukur 1. Sezon 2. Bölüm (Full HD)", "Çukur", 0),
        ):
            self.assertEqual(place(text, name), wanted, text)
        veil = Title("The Veil", "series", other_names=["검은 태양", "القناع"])
        for text, wanted in (("THE VEIL: EPISODE 1", True), ("{Split the Veil-Ep.12} It's a Game Changer", False),
                             ("Gelin 7.Bölüm | Behind the Veil Episode 7", False), ("MBC 검은 태양 1회 풀버전", True), ("The Veil | EP01", True)):
            self.assertEqual(sources.is_about(text, veil), wanted, text)
        self.assertTrue(sources.is_about("白夜追凶第一季 Day and Night EP01", Title("Day and Night", "series")))
        video = lambda name: {"title": name, "duration": 3600, "url": name, "channel_is_verified": True}
        self.patch(sources, "_on_youtube", return_value=[video("Dr. Stranger EP.2"), video("Stranger EP.2")])
        self.assertEqual([s.url for s in sources.on_youtube(Title("Stranger", "series", runtime=60), Episode(2))], ["Stranger EP.2"])

    def test_official_channels_are_searched(self):
        heirs = Title("The Heirs", "series", runtime=60)
        video = lambda name, **more: {"title": name, "duration": 3600, "url": name, "channel": "x", **more}
        answers = {"The Heirs EP02 SBS World": [video("The Heirs EP02 fan"), video("The Heirs EP02", channel_id=sources.OFFICIAL_CHANNELS[0])]}
        search = self.patch(sources, "_on_youtube", side_effect=lambda query: answers.get(query, []))
        found = sources.on_youtube(heirs, Episode(2), [("상속자들", "ko"), ("الورثة", "ar")])
        self.assertEqual([s.url for s in found], ["The Heirs EP02"])  # only channels that are sure
        self.assertIn("✓", found[0].label)
        self.assertIn("The Heirs EP.2 KBS WORLD", [call.args[0] for call in search.call_args_list])
        self.assertEqual(sources.official_queries(heirs, None, [("상속자들", "ko")]), [])
        self.assertEqual(sources.official_queries(self.anime, Episode(5), []), [])
        self.assertEqual(sources.local_names(self.anime, [{"content": {"originalTitle": "ナルト", "productionCountries": ["JP"]}}]), [])
        jumong = [{"content": {"originalTitle": "주몽 (Jumong)", "productionCountries": ["KR"]}, "arabic": {}}]
        self.assertEqual(sources.local_names(Title("Jumong", "series"), jumong), [("주몽", "ko")])

    def test_original_sound_comes_before_other_dubs(self):
        video = lambda name, seen=True: {"title": name, "duration": 2700, "url": name, "channel": "tv", "channel_is_verified": seen}
        self.patch(sources, "_on_youtube", return_value=[
            video("Lost Episode 1 Hindi Dubbed"), video("Lost Episode 1 fan", False), video("Lost Episode 1"), video("Lost Episode 1 Hindi مدبلج")])
        found = sources.on_youtube(Title("Lost", "series", runtime=45), Episode(1))
        self.assertEqual([s.url for s in found],
                         ["Lost Episode 1", "Lost Episode 1 Hindi مدبلج", "Lost Episode 1 fan"])

    def test_foreign_dubs_are_left_out(self):
        for name, dub in (
            ("Reborn Rich (2022) Episode 01 Hindi Dubbed", True), ("Fireworks Of My Heart Episode 1 | Urdu | 1080p", True),
            ("พากย์ไทย | EP.01 | Under the Skin", True), ("Teach you a lesson Ep 02 agasobanuye by rocky", True), ("Naruto VF - EP05", True),
            ("Drama Episode 1 (English Dub)", True), ("سریال کره ای قسمت 1 دوبله فارسی", True), ("[더빙] 1화", True),
            ("TRACER EPISODE 1 SUB INDO", False), ("The Untamed EP. 02 【INDO SUB】", False), ("boys over flowers malay sub ep2", False),
            ("[FULL•SUB] Awaken Ep.01｜ENG/SPA subbed", False), ("Drama Ep 1 with Hindi subtitles", False), ("NARUTO VOSTFR - EP05", False),
            ("مسلسل الحفرة الحلقة 2 (Arabic Dubbed)", False), ("Drama Ep 1 Arabic Dubbed", False), ("[CC/FULL] Doctor John EP01", False),
            ("Blood EP.2 [SUB : KOR, ENG, CHN, MLY, VIE, IND]", False),
        ):
            self.assertEqual(sources.is_foreign_dub(name, {"ko"}), dub, name)
        self.assertFalse(sources.is_foreign_dub("La casa de papel capítulo 1 español", {"es"}))  # the original voices

    def test_a_stalled_archive_does_not_hold_up_the_rest(self):
        stalled = threading.Event()
        self.addCleanup(stalled.set)
        self.patch(sources, "PATIENCE", 0.05)
        self.patch(sources, "fetch_json", return_value=None)
        self.patch(sources, "on_this_computer", return_value=[])
        self.patch(sources, "on_youtube", return_value=[sources.Source("it", "play", "it")])
        self.patch(sources, "on_internet_archive", lambda *args: stalled.wait(5) and [])
        started = time.time()
        self.assertEqual([s.url for s in sources.find_sources(Title("Show", "series"), Episode(1), "MA", False)], ["it"])
        self.assertLess(time.time() - started, 3)

    def test_classic_series(self):
        items = [{"identifier": "Bonanza_Ep02", "title": "Bonanza: Death on Sun Mountain"}, {"identifier": "x1", "title": "Bonanza - The Newcomers"},
                 {"identifier": "x2", "title": "Making Bonanza Ep02"}, {"identifier": "Bonanza_Ep12", "title": "Bonanza"}]
        self.patch(sources, "fetch_json", return_value={"response": {"docs": items}})
        find = lambda episode: [s.url for s in sources.on_internet_archive(Title("The Bonanza", "series"), episode)]
        self.assertEqual(find(Episode(2)), ["Bonanza_Ep02"])
        self.assertEqual(find(Episode(3, name="The Newcomers")), ["x1"])

    def test_anime_videos(self):
        wanted = lambda text: sources.is_wanted(text, self.anime, Episode(5, season=1))
        self.assertTrue(wanted("NARUTO VF - EP05 - Recalés ?"))
        for text in ("NARUTO SHIPPUDEN - EP05 VF", "Naruto Episode 5 REACTION", "Naruto Episode 15", "Bleach Episode 5"):
            self.assertFalse(wanted(text), text)

    def test_series_need_the_right_season(self):
        wanted = lambda text: sources.is_wanted(text, Title("Lost", "series"), Episode(5, season=2))
        self.assertTrue(wanted("Lost S02E05"))
        self.assertFalse(wanted("Lost S01E05"))
        self.assertFalse(wanted("Lost episode 5"))
        self.assertFalse(wanted("The Lostest S02E05"))

    def test_length(self):
        film = Title("Inception", "movie", runtime=148)
        self.assertTrue(sources.length_fits(149, film, None))
        self.assertFalse(sources.length_fits(134, film, None))

    def test_files_on_this_computer(self):
        folder = os.path.join(self.dir, "Movies", "Naruto")
        os.makedirs(folder)
        for name in ("Naruto - 05.mkv", "Naruto - 06.mkv", "Naruto - 05.txt"):
            open(os.path.join(folder, name), "w").close()
        self.patch(sources, "FOLDERS", (os.path.join(self.dir, "Movies"),))
        found = sources.on_this_computer(self.anime, Episode(5))
        self.assertEqual([os.path.basename(s.url) for s in found], ["Naruto - 05.mkv"])

    def test_one_broken_source_does_not_hide_the_others(self):
        self.patch(sources, "on_youtube", side_effect=RuntimeError("down"))
        self.patch(sources, "on_internet_archive", return_value=[sources.Source("A", "play")])
        self.assertEqual([s.label for s in sources.find_sources(self.anime, None, "MA", True)], ["A"])

    def test_an_episode_in_parts(self):
        def video(name, minutes=15, channel="tv"):
            return {"title": name, "duration": minutes * 60, "url": f"u/{name}", "channel_id": channel, "channel": channel}
        john = Title("Doctor John", "series", runtime=60)
        name = "[CC/FULL] Doctor John EP05 ({}) | X"
        whole = [video(name.format(p)) for p in ("3/4", "1/4", "4/4, FIN", "2/4")]
        others = [video("Doctor John EP05 (1/4)", channel="fan"), video("Doctor John EP06 (2/4)"), video("Doctor John EP05 teaser")]
        search = self.patch(sources, "_on_youtube", return_value=others + whole)
        found = sources.on_youtube(john, Episode(5, season=1))
        self.assertEqual([(s.kind, s.label) for s in found],
                         [("parts", "YouTube — [CC/FULL] Doctor John EP05 | X (60 min in 4 parts, tv)")])
        self.assertEqual([re.search(r"\d/\d", v["url"])[0] for v in sources.in_parts(whole, john, Episode(5, season=1))[0]],
                         ["1/4", "2/4", "3/4", "4/4"])
        search.return_value = [video("Doctor John Episode 5", 60, "someone"), *whole]
        self.assertEqual([s.kind for s in sources.on_youtube(john, Episode(5, season=1))], ["parts", "play"])
        # the same series, written in another way
        self.assertEqual(len(sources.in_parts(whole, Title("The Dr. John", "series"), Episode(5, season=1))), 1)
        self.assertEqual(sources.in_parts(whole, Title("Doctor Who", "series"), Episode(5, season=1)), [])
        whole[0]["title"] = whole[0]["title"].replace("| X", "| Y")
        self.assertEqual(len(sources.in_parts(whole, john, Episode(5, season=1))), 1)
        # a missing part is looked for by its own name, and without it nothing is offered
        search.side_effect = lambda query: whole if "CC/FULL" in query else whole[:3]
        self.assertEqual(len(sources.on_youtube(john, Episode(5, season=1))), 1)
        search.side_effect = lambda query: whole[:3]
        self.assertEqual(sources.on_youtube(john, Episode(5, season=1)), [])
        john.runtime = 0  # a single part must not look like a short episode
        self.assertEqual(sources.on_youtube(john, Episode(5, season=1)), [])

    def test_parts_play_as_one_video(self):
        def part(n, sound="251"):
            return {"duration": 10 * n, "requested_formats": [
                {"url": f"v{n}?a=1&dur={10 * n}.5&b", "format_id": "399"}, {"url": f"é{n}", "format_id": sound}]}
        both = [part(1), part(2, "140")]
        self.assertEqual(parts.address(both), "edl://!no_chapters;%17%v1?a=1&dur=10.5&b,length=10.5;%17%v2?a=1&dur=20.5&b,length=20.5"
                                              ";!new_stream;!no_chapters;%3%é1,length=10.5;%3%é2,length=20.5")
        only = {"duration": 5, "formats": [{"url": "x", "vcodec": "h", "acodec": "a"}]}
        self.assertEqual(parts.address([only, only]), "edl://!no_chapters;%1%x,length=5.0;%1%x,length=5.0")
        self.assertEqual(parts.address([part(1), only]), "")
        self.patch(sources.video_download, "get_video_info", side_effect=lambda url: None if url == "gone" else part(1))
        works = self.patch(parts, "_works", return_value=True)
        self.assertEqual(watch.resolve(sources.Source("x", "parts", "a gone")), ("", {}))
        self.assertEqual(len(watch.resolve(sources.Source("x", "parts", "a b"))[1]["parts"]), 2)
        self.assertEqual(works.call_count, 4)  # picture and sound of both
        works.return_value = False  # refused links are asked for again, once
        self.assertEqual(len(parts.load(["a", "b"])), 2)
        self.assertEqual(sources.video_download.get_video_info.call_count, 8)
        sleep = self.patch(parts.time, "sleep")
        self.patch(parts.time, "time", return_value=100)
        early = part(1)
        early["requested_formats"][1]["available_at"] = 103
        parts.ready([early, part(2)])
        sleep.assert_called_once_with(3)

    def test_a_normal_video_is_opened_the_same_way(self):
        stream = lambda name, **more: {"format_id": name, "url": name, "protocol": "https", **more}
        picture = lambda height: stream(f"p{height}", height=height, acodec="none", vcodec="vp9")
        info = {"extractor_key": "Youtube", "duration": 5, "webpage_url": "page", "formats": [picture(720), picture(1080), picture(2160)],
                "requested_formats": [picture(2160), stream("sound")]}
        works = self.patch(parts, "_works", return_value=True)
        self.assertEqual(parts.single(info), "edl://!no_chapters;%5%p1080,length=5.0;!new_stream;!no_chapters;%5%sound,length=5.0")
        info["requested_formats"][0] = {**picture(1080), "url": "list.m3u8", "protocol": "m3u8_native"}
        self.assertIn("p1080", parts.single(info))
        self.assertEqual(parts.single({**info, "extractor_key": "Vimeo"}), "")
        self.assertEqual(parts.single({**info, "requested_formats": [picture(720), {**stream("sound"), "protocol": "m3u8_native"}]}), "")
        works.return_value = False
        self.patch(video_download, "get_video_info", return_value=info)
        self.assertEqual(parts.single(info), "")  # mpv may try it its own way
        self.assertEqual(parts.single({}), "")

    def test_intel_macs_get_the_picture_they_can_decode(self):
        picture = lambda height, codec: {"height": height, "vcodec": codec, "acodec": "none", "protocol": "https"}
        old, new, large = picture(1080, "avc1.64"), picture(1080, "av01.0"), picture(1440, "vp9")
        mac = self.patch(players, "intel_mac", return_value=True)
        self.assertIs(parts._picture({"formats": [old, new]}, new), old)
        self.assertIs(parts._picture({"formats": [old, new, large]}, large), old)
        self.assertIs(parts._picture({"formats": [picture(360, "avc1"), new]}, new), new)
        mac.return_value = False
        self.assertIs(parts._picture({"formats": [old, new]}, new), new)

    def test_the_chosen_quality_is_played(self):
        def picture(width, height, codec="avc1"):
            return {"width": width, "height": height, "vcodec": codec, "acodec": "none"}

        def played(*formats):
            return max(parts._picture({"formats": list(formats)}, formats[-1])[side] for side in ("width", "height"))

        for mac in (True, False):
            self.patch(players, "intel_mac", return_value=mac)
            normal = [picture(w, h) for w, h in ((640, 360), (854, 480), (1280, 720), (1920, 1080))]
            wide = [picture(w, h) for w, h in ((854, 358), (1280, 536), (1920, 804))]
            phone = [picture(h, w) for w, h in ((854, 480), (1280, 720), (1920, 1080))]
            for height, width in ((1080, 1920), (720, 1280), (480, 854)):
                parts.choose_quality(height)
                self.assertEqual([played(*formats) for formats in (normal, wide, phone)], [width] * 3)
                self.assertIn(f"bestvideo[height<=?{height}]", parts.format_for_mpv())
            self.assertEqual(played(picture(1920, 1080)), 1920)  # there is nothing smaller

    def test_quality_is_chosen_in_the_list_of_sources(self):
        self.patch(players, "intel_mac", return_value=True)
        self.patch(watch, "get_country", lambda: "MA")
        self.patch(watch, "find_sources", lambda *args: [sources.Source("YouTube", "play", "page")])
        self.patch(builtins, "input", mock.Mock(side_effect=["v", "2", "v", "", "1"]))  # the second time Enter keeps it
        self.assertEqual(watch.pick_source(Title("Show", "movie"), None, [], download=False).url, "page")
        self.assertEqual(re.findall(r"v\) Picture quality: (\d+)p", self.out.getvalue()), ["1080", "720", "720"])
        self.assertEqual(parts.quality(), 720)
        settings.put("watch_quality", "something else")
        self.assertEqual(parts.quality(), 1080)
        self.out.truncate(0)
        self.patch(builtins, "input", mock.Mock(side_effect=["v", "1"]))
        watch.pick_source(Title("Show", "movie"), None, [], download=True)
        self.assertNotIn("Picture quality", self.out.getvalue())  # downloads ask for it themselves

    def test_sound_of_a_part(self):
        def track(name, language, giver, quality=3, codec="mp4a.40", note=""):
            return {"format_id": name, "url": f"u?c={giver}&x", "language_preference": language, "quality": quality,
                    "vcodec": "none", "acodec": codec, "format_note": note}
        tracks = [track("139", 10, "TV", quality=2), track("english", 5, "TV"), track("right", 10, "TV"),
                  track("drc", 10, "TV", quality=4, note="medium, DRC"), track("else", 10, "VISION"), track("opus", 10, "TV", codec="opus")]
        picture = {"url": "p?a=1&c=TV", "format_id": "399"}
        info = {"duration": 1, "formats": tracks, "requested_formats": [picture, tracks[-1]]}
        self.assertEqual([s["format_id"] for s in parts._streams([info])[0]], ["399", "right"])
        info["formats"] = tracks[-1:]
        self.assertEqual([s["format_id"] for s in parts._streams([info])[0]], ["399", "opus"])

    def test_subtitles_of_parts_are_joined(self):
        self.patch(arabic_subs, "CACHE_DIR", self.dir)
        texts = {"1": "1\n00:00:01,000 --> 00:00:12,000\n[سجن] مرحبا\n", "2": "WEBVTT\n\n00:02.000 --> 00:03.000\nنعم\n"}
        self.patch(arabic_subs, "_fetch", side_effect=lambda url: texts.get(url, "").encode() or None)
        both = [{"duration": 10, "formats": [{"url": "x", "vcodec": "h", "acodec": "a"}]}] * 2
        found = parts.captions(both, [Captions(arabic="1"), Captions(arabic="2")])
        with open(arabic_subs.get_arabic("", found)[0], encoding="utf-8") as f:
            self.assertEqual(f.read(), "1\n00:00:01,000 --> 00:00:10,000\n[سجن] مرحبا\n\n2\n00:00:12,000 --> 00:00:13,000\nنعم\n")
        self.assertEqual(parts.captions(both, [Captions(arabic="1"), Captions(arabic="3")]), Captions())

    def test_captions(self):
        track = lambda url: [{"ext": "json3", "url": "no"}, {"ext": "vtt", "url": url}]
        found = sources.captions_of({"subtitles": {"en-US": track("e")}, "automatic_captions": {"ar": track("a")}})
        self.assertEqual((found.arabic, found.english, found.arabic_auto), ("", "e", "a"))


class Folder(Quiet):
    def test_relative_names_go_in_the_home_folder(self):
        with mock.patch.dict(os.environ, {"HOME": self.dir}), mock.patch("builtins.input", return_value="Movies"):
            self.assertEqual(ui.ask_folder("?"), os.path.join(self.dir, "Movies"))


class Picking(Quiet):
    def setUp(self):
        super().setUp()
        self.episodes = [Episode(n) for n in range(1, 6)]

    def test_parse(self):
        numbers = lambda raw: [e.number for e in picker.parse_episodes(raw, self.episodes)]
        self.assertEqual(numbers("2"), [2])
        self.assertEqual(numbers("2 - 4"), [2, 3, 4])
        for bad in ("9", "x", "1-", "-1", "4-2"):
            self.assertEqual(numbers(bad), [], bad)

    def test_all_episodes_can_be_picked(self):
        with mock.patch.object(picker, "prompt", side_effect=["1-5"]):
            self.assertEqual(picker.pick_episodes(self.episodes, allow_range=True), self.episodes)

    def shown(self, names, watched=()):
        """What the list of episodes looks like."""
        self.out.seek(0)
        self.out.truncate()
        with mock.patch.object(picker, "prompt", return_value="1"):
            picked = picker.pick_episodes([Episode(n, name=name) for n, name in enumerate(names, 1)], False, set(watched))
        self.assertEqual([e.number for e in picked], [1])
        return [line.strip() for line in self.out.getvalue().splitlines() if re.match(r"  (?:\d+\)|Episode|Last)", line)]

    def test_episodes_without_names_get_one_line(self):
        for names in ([""] * 16, [f"Episode {n}" for n in range(1, 17)], [f"Episode #1.{n}" for n in range(1, 17)],
                      ["Ep. 1", "", "TBA", *[" "] * 13]):
            self.assertEqual(self.shown(names), ["Episodes 1–16"], names[0])
        self.assertEqual(self.shown([""] * 16, ["1:2", "1:3"]), ["Episodes 1–16", "Last watched: 3"])
        self.assertEqual(self.shown(["Episode 1"]), ["Episode 1"])

    def test_episodes_with_names_are_listed(self):
        self.assertEqual(self.shown(["Appear", "Episode 2"], ["1:1"]), ["1) Appear  ✓ watched", "2) Episode 2"])
        for name in ("Episode 1: Burns", "Epilogue", "500 Million Game I", "Episode One"):
            self.assertEqual(self.shown([name]), [f"1) {name}"])
        self.assertEqual(self.shown(["Name"] * 61), ["Episodes 1–61"])

    def test_gaps_become_separate_ani_cli_runs(self):
        self.assertEqual(anime.episode_args([Episode(n) for n in (1, 2, 4, 6, 7)]), ["1-2", "4", "6-7"])

    def test_safe_filename(self):
        self.assertEqual(players.safe_filename("Your Name."), "Your Name")
        self.assertEqual(players.safe_filename("Fate/Zero: ?"), "Fate-Zero- -")


class Shim(Quiet):
    def test_episode_is_read_from_the_window_title(self):
        read = lambda title, by_episode: player_shim.current_episode(by_episode, [title, "url"])
        self.assertEqual(read("--force-media-title=Show Episode 2", {"1": "a"}), "2")
        self.assertEqual(read("--force-media-title=Show - S2 EP3", {"1:1": "a"}), "2:3")
        self.assertIsNone(read("--other", {"1": "a"}))
        self.assertIsNone(read("--force-media-title=Show Episode 2", {}))

    def test_helpers(self):
        self.assertEqual((player_shim.following("5"), player_shim.following("2:9")), ("6", "2:10"))
        self.assertEqual(player_shim.english_from(["x", "--sub-file=https://a/b?c=d"]), "https://a/b?c=d")
        self.assertEqual(player_shim.english_from(["--sub-file=/tmp/x"]), "")

    def test_filters_that_give_a_blue_picture_are_avoided_on_intel_macs(self):
        for system, machine, player, avoided in (("darwin", "x86_64", "mpv", True), ("darwin", "arm64", "mpv", False),
                                                 ("linux", "x86_64", "mpv", False), ("darwin", "x86_64", "vlc", False)):
            with self.subTest(f"{system} {machine} {player}"):
                self.patch(players.sys, "platform", system)
                self.patch(players.platform, "machine", lambda: machine)
                self.assertEqual("--scale=catmull_rom" in players.picture_options(player), avoided)
                self.assertEqual("--hwdec-codecs=h264,hevc" in players.picture_options(player), avoided)

    def test_vlc_gets_subtitles_and_sound_in_one_option(self):
        subtitle, sound = "https://a/b.vtt", "https://a/sound.m3u8"
        for value, english, left in ((f"{subtitle}#{sound}", subtitle, sound), (subtitle, subtitle, ""), (sound, "", sound), ("", "", "")):
            with self.subTest(value):
                args = ["video", f":input-slave={value}"]
                self.assertEqual(player_shim.english_from(args), english)
                self.assertEqual(player_shim.without_english(args, english) if english else args, ["video", f":input-slave={left}"])

    def test_env_puts_a_plainly_named_player_first(self):
        env = players.player_env(self.dir, ("vlc", "/Applications/VLC.app/Contents/MacOS/VLC"), "x")
        first = env["PATH"].split(os.pathsep)[0]
        self.assertTrue(os.access(os.path.join(first, "vlc"), os.X_OK))


class OldAniCli(Quiet):
    NEW = 'version_number="5.2.4"\n'

    def setUp(self):
        super().setUp()
        self.path = os.path.join(self.dir, "ani-cli")
        with open(self.path, "w") as f:  # updates itself like the real one, and otherwise finds nothing
            f.write('version_number="4.10.4"\n[ "$1" = -U ] && printf \'version_number="5.2.4"\\n\' > "$0" && exit 0\nexit 1\n')
        self.patch(anime.urllib.request, "urlopen", lambda url, timeout: io.BytesIO(self.NEW.encode()))

    def test_update_is_offered(self):
        self.patch(anime, "ask_yes_no", lambda text, default: False)
        self.assertFalse(anime.update_ani_cli(self.path))
        self.assertIn("4.10.4, the newest is 5.2.4", self.out.getvalue())
        self.patch(anime, "ask_yes_no", lambda text, default: True)
        self.assertTrue(anime.update_ani_cli(self.path))
        self.assertFalse(anime.update_ani_cli(self.path))  # nothing newer any more

    def test_tries_again_after_the_update(self):
        for name, value in (("ensure_ani_cli", self.path), ("ensure_command", True), ("ensure_player", ("mpv", "/bin/echo")),
                            ("pick_quality", "best"), ("get_arabic", []), ("ask_yes_no", True)):
            self.patch(anime, name, lambda *args, value=value: value)
        run = self.patch(anime.subprocess, "run", mock.Mock(wraps=anime.subprocess.run))
        self.assertEqual(anime.run_ani_cli(Title("Show", "series", episodes=[Episode(1)]), [Episode(1)], None), [])
        self.assertEqual([call.args[0][2] for call in run.mock_calls if call.args], ["-q", "-U", "-q"])


class OwnLinks(Quiet):
    def setUp(self):
        super().setUp()
        self.patch(my_links, "FILE", os.path.join(self.dir, "links.json"))
        self.show = Title("Show", "series", imdb_id="tt1", episodes=[Episode(n, season=s) for s in (1, 2) for n in (1, 2, 3)])
        self.lists = {"https://a/list": self.playlist("Show E1", "Show E3", "Show E2")}
        self.patch(video_download, "get_video_info", lambda url, **more: self.lists.get(url))

    def playlist(self, *names):
        return {"_type": "playlist", "title": "Show", "entries": [{"title": n, "url": f"https://v/{n}"} for n in names]}

    def answers(self, *given):
        self.patch(builtins, "input", mock.Mock(side_effect=given))

    def test_a_list_is_pasted_once(self):
        self.answers("https://a/list")
        found = my_links.ask(self.show, self.show.episodes[1])
        self.assertEqual((found.kind, found.url), ("play", "https://v/Show E2"))
        self.assertEqual([s.url for s in my_links.find(self.show, self.show.episodes[2])], ["https://v/Show E3"])
        self.assertEqual(my_links.find(self.show, self.show.episodes[4]), [])  # season 2 is another list
        self.assertEqual(my_links.find(Title("Other", "series", imdb_id="tt2"), Episode(1)), [])

    def test_a_list_without_numbers(self):
        videos = my_links.videos_of(self.playlist("Pilot", "The Fall"))
        self.assertEqual(my_links.the_right_one(videos, self.show, Episode(2), 1)["title"], "The Fall")
        self.assertIsNone(my_links.the_right_one(videos, self.show, Episode(3), 1))
        self.lists["https://a/list"] = self.playlist("Show E7", "Special")
        self.answers("https://a/list", "9", "2")
        self.assertEqual(my_links.ask(self.show, self.show.episodes[0]).url, "https://v/Special")

    def test_names_of_videos(self):
        for text, expected in (
            ("Çukur 2. Bölüm", ("Çukur", "", None, 2)), ("Tüm Sezonlar - Çukur", ("Çukur", "", None, None)),
            ("ENG SUB《陈情令 The Untamed》EP02——主演：肖战", ("The Untamed", "", None, 2)),
            ("[ENG SUB] EP. 02 The Story of  Yanxi Palace", ("The Story of Yanxi Palace", "", None, 2)),
            ("مسلسل الهيبة | الحلقة 2 | بطولة تيم حسن - FULL HD", ("الهيبة", "", None, 2)),
            ("مسلسل باب الحارة الجزء الثاني الحلقة 3 الثالثة", ("باب الحارة", "", 2, 3)),
            ("Night of the Living Dead | Full Movie (1968)", ("Night of the Living Dead", "1968", None, None)),
            ("The Adventures of Robin Hood (1955) S1E2 'The Moneylender'", ("The Adventures of Robin Hood", "1955", 1, 2)),
        ):
            name = watch_link.name_of(text)
            self.assertEqual((name.title, name.year, name.season, name.episode), expected)

    def test_a_link_copied_from_a_mix(self):
        opened = []
        self.patch(video_download, "get_video_info", lambda url, **more: opened.append(url))
        for url in ("youtube.com/watch?v=x&list=RDx&start_radio=1", "https://youtu.be/x?list=WL&t=5", "https://a/watch?v=x&list=PLx", "https://a/playlist?list=RDx"):
            my_links.open_link(url)
        self.assertEqual(opened, ["https://youtube.com/watch?v=x&start_radio=1", "https://youtu.be/x?t=5", "https://a/watch?v=x&list=PLx", "https://a/playlist?list=RDx"])

    def test_a_list_of_all_seasons(self):
        videos = [{"title": f"Show {n}. Bölüm", "url": str(n), "duration": 7000} for n in range(1, 7)]
        videos.insert(0, {"title": "Show 5. Bölüm Fragmanı", "url": "trailer", "duration": 60})
        pick = lambda index, season: my_links.the_right_one(videos, self.show, self.show.episodes[index], season)["url"]
        self.assertEqual([pick(1, 1), pick(4, 1), pick(4, 2)], ["2", "5", "5"])
        self.assertEqual(my_links.the_right_one(videos[1:4], self.show, self.show.episodes[4], 2)["url"], "2")  # only season 2

    def test_a_single_video_is_not_remembered(self):
        self.lists["https://a/one"] = {"title": "One", "webpage_url": "https://a/one?full"}
        self.answers("https://a/one")
        source = my_links.ask(self.show, self.show.episodes[0])
        self.assertEqual(source.url, "https://a/one?full")
        self.assertEqual(watch.resolve(source)[1]["title"], "One")  # opened once
        self.assertEqual(watch.resolve(source), ("", {}))  # later it is opened again, because addresses expire
        self.assertFalse(os.path.exists(my_links.FILE))

    def test_the_list_of_sources_offers_it_apart(self):
        self.patch(watch, "get_country", lambda: "MA")
        self.patch(watch, "find_sources", lambda *args: [])
        self.answers("")  # nothing was found: Enter goes back
        self.assertIsNone(watch.pick_source(self.show, self.show.episodes[0], [], download=False))
        self.assertIn("Nothing was found that plays here", self.out.getvalue())
        self.answers("l", "", "l", "https://a/list")  # changed their mind once
        self.assertEqual(watch.pick_source(self.show, self.show.episodes[0], [], download=False).url, "https://v/Show E1")
        self.answers("")
        self.assertTrue(watch.pick_source(self.show, self.show.episodes[1], [], download=False).label.startswith("Your list — "))

    def test_from_the_main_menu(self):
        seen = []
        self.patch(watch, "watch", lambda title, episode, tools, source: seen.append((title.name, episode and episode.number, source.url)))
        self.patch(watch_link, "identify", lambda name: self.show)
        self.patch(watch_link.movies, "tools", lambda title: [])
        self.patch(sys, "argv", ["watch_link.py", "https://a/list"])
        self.answers("y", "1", "3")  # a series, season 1, episode 3
        watch_link.main()
        self.lists["https://a/one"] = {"title": "Show S01E02"}
        self.patch(sys, "argv", ["watch_link.py", "https://a/one"])
        self.answers("y")
        watch_link.main()
        self.answers("n")  # not a film: only the subtitles of the video itself
        watch_link.main()
        self.assertEqual(seen, [("Show", 3, "https://v/Show E3"), ("Show", 2, "https://a/one"), ("Show S01E02", None, "https://a/one")])


class PaidServices(Quiet):
    def test_crunchyroll_is_not_called_free(self):
        offers = [{"monetizationType": kind, "standardWebURL": f"https://{name}.com", "package": {"clearName": name}}
                  for kind, name in (("ADS", "Crunchyroll"), ("ADS", "Tubi"))]
        node = {"content": {"externalIds": {"imdbId": "tt1"}}, "offers": offers}
        self.patch(sources, "fetch_json", lambda *args: {"data": {"popularTitles": {"edges": [{"node": node}]}}})
        labels = [s.label for s in sources.on_official_services(sources.on_justwatch(Title("Show", "series", imdb_id="tt1"), "MA"))]
        self.assertTrue(labels[0].startswith("Tubi — official, free with ads"), labels)
        self.assertTrue(labels[1].startswith("Crunchyroll — official, subscription"), labels)

    def test_titles_without_a_number_are_known_by_name_and_year(self):
        def node(name, year, kind="SHOW", number=None):
            return {"node": {"objectType": kind, "content": {"title": name, "originalReleaseYear": year, "externalIds": {"imdbId": number}}}}

        chief = Title("Chief of Staff", "series", year="2019–2019", imdb_id="tt1")
        answer = self.patch(sources, "fetch_json")
        for nodes, found in (([node("Chief of War", 2019), node("Chief of Staff", 2019, "MOVIE"), node("Chief of Staff", 2019)], [2]),
                             ([node("Chief of Staff", 2024), node("Chief of Staff", 2019, number="tt2")], []),
                             ([node("Chief of Staff", 2019), node("Another name", 2018, number="tt1")], [1])):
            answer.return_value = {"data": {"popularTitles": {"edges": nodes}}}
            self.assertEqual(sources.on_justwatch(chief, "MA"), [nodes[i]["node"] for i in found])

    def test_enter_never_picks_a_paid_service(self):
        paid = sources.Source("Crunchyroll — official, subscription (opens in the browser)", "browser")
        self.patch(watch, "get_country", lambda: "MA")
        self.patch(watch, "find_sources", lambda *args: [paid])
        self.patch(builtins, "input", lambda text: "")
        tool = sources.Source("ani-cli", "tool")
        self.assertIs(watch.pick_source(Title("Show", "movie"), None, [tool], download=False), tool)


class Viu(Quiet):
    def setUp(self):
        super().setUp()
        page = lambda **data: f'<script id="__NEXT_DATA__" type="application/json">{json.dumps({"props": {"pageProps": data}})}</script>'
        series = lambda *names: {'$"CATEGORY_DETAIL",0': [{"data": {"series": [
            {"name": name, "product_id": number, "user_level": level} for name, number, level in names]}}], "OTHER": {"data": 1}}
        korean = "https://www.viu.com/ott/ma/en/category/865/Korean-Series"
        self.pages = {
            "https://www.viu.com/ott/ma/en": '<a href="/ott/ma/en/category/865/Korean-Series"> <a href="/ott/ma/en/category/718/Turkish-Series">',
            korean: page(totalItems=5, fallback=series(("Connection", "14", 0), ("Taxi Driver - Season 3", "33", 2))),
            f"{korean}?page=2": page(totalItems=5, fallback=series(("Taxi Driver S2 Special: Crew", "20", 0), ("Saeq Ojrah - Taxi Driver S3", "34", 2))),
            f"{korean}?page=3": page(totalItems=5, fallback=series(("Saeq Ojrah - Taxi Driver S1", "16", 0))),
            "https://www.viu.com/ott/ma/en/vod/14/": page(episodeOne={"product_id": "1"}, altProducts=[
                {"languageFlagId": "6", "productId": "914", "copyrightValidCountryCodes": ["eg", "ma"]}]),
            "https://www.viu.com/ott/ma/ar/vod/914/": page(episodeOne={"product_id": "901"}),
            **{f"https://www.viu.com/ott/ma/en/vod/{n}/": page(episodeOne={"product_id": f"{n}1"}, altProducts=[
                {"languageFlagId": "6", "productId": "7", "copyrightValidCountryCodes": ["ae"]}]) for n in (16, 33, 34)},
        }
        self.get = self.patch(viu, "fetch_page", side_effect=lambda url: self.pages.get(url, ""))

    def find(self, name, season=1, country="KR", offers=()):
        known = [{"content": {"productionCountries": [country]}, "offers": [{"package": {"clearName": o}} for o in offers]}]
        return [(s.label.split(" (")[0], s.url.removeprefix("https://www.viu.com/ott/ma/"))
                for s in sources.on_viu(Title(name, "series"), Episode(5, season=season), known, "MA")]

    def test_series_are_found_and_start_at_the_first_episode(self):
        self.assertEqual(self.find("Connection"), [("Viu — official, free with ads", "ar/vod/901/")])
        self.assertEqual(self.find("Taxi Driver", 3), [("Viu — official, subscription", "en/vod/331/"),
                                                       ("Viu with Arabic voices — official, subscription", "en/vod/341/")])
        self.assertEqual(self.find("Taxi Driver"), [("Viu with Arabic voices — official, free with ads", "en/vod/161/")])
        self.assertEqual(self.find("Taxi Driver", 2), [])  # only something about it
        self.assertEqual(self.find("Connection", country="US"), [])  # another show with this name
        self.assertEqual(self.find("Connection", offers=["Viu"]), [])  # JustWatch has it already

    def test_the_list_is_kept(self):
        self.assertEqual(len(viu.series("MA", "ko")), 5)
        count = self.get.call_count
        self.assertEqual(len(viu.series("MA", "ko")), 5)
        self.assertEqual(self.get.call_count, count)

    def test_countries_without_viu_and_broken_pages(self):
        self.assertEqual(viu.series("FR", "ko"), [])
        self.assertEqual(viu.series("MA", "tr"), [])  # its page can't be read
        self.pages["https://www.viu.com/ott/ma/en/vod/14/"] = '<script id="__NEXT_DATA__">{oops</script>'
        self.assertEqual(self.find("Connection"), [])
        self.assertEqual(len(viu.series("MA", "ko")), 5)

    def test_seasons_in_names(self):
        for name, wanted in (("Taxi Driver - Season 3", ("Taxi Driver", 3)), ("Taxi Driver S2", ("Taxi Driver", 2)), ("School 2017", ("School 2017", 1)),
                             ("Good Partner - S2", ("Good Partner", 2)), ("The K2", ("The K2", 1))):
            self.assertEqual(viu.name_and_season(name), wanted)


class MovCli(Quiet):
    def test_broken_settings_leave_the_other_sources(self):
        importlib.import_module("mov_cli.config")  # before find_spec is replaced
        self.patch(movies.importlib.util, "find_spec", lambda name: True)
        with mock.patch("mov_cli.config.Config", side_effect=FileNotFoundError):
            self.assertEqual(movies.tools(Title("Film", "movie")), [])
        with mock.patch("mov_cli.config.Config", return_value=mock.Mock(plugins={"a": "a-plugin"})):
            self.assertEqual(len(movies.tools(Title("Film", "movie"))), 1)


class VideoDownload(Quiet):
    FORMATS = [
        {"format_id": "sb0", "vcodec": "none", "acodec": "none"},
        {"format_id": "160", "vcodec": "avc1", "acodec": "none", "height": 144},
        {"format_id": "18", "vcodec": "avc1", "acodec": "mp4a", "height": 360},
        {"format_id": "136", "vcodec": "avc1", "acodec": "none", "height": 1080},
        {"format_id": "137", "vcodec": "avc1", "acodec": "none", "height": 1080},
    ]

    def test_default_quality_is_the_best(self):
        with mock.patch("builtins.input", return_value=""):
            self.assertEqual(video_download.choose_quality(self.FORMATS), "137")

    def test_sound_is_added_only_when_missing(self):
        build = lambda i: video_download.build_single_video_opts({"formats": self.FORMATS}, "/d", "mp4", i)["format"]
        self.assertEqual(build("18"), "18")
        self.assertTrue(build("137").startswith("137+bestaudio"))

    def test_playlist_limit_must_be_a_number(self):
        for answers, limit in ((["ten", "10"], 10), (["0", "-3", ""], None), ([""], None)):
            self.patch(builtins, "input", mock.Mock(side_effect=answers))
            self.assertEqual(video_download.get_playlist_limit(), limit)

    def test_several_links(self):
        path = os.path.join(self.dir, "my links.txt")
        with open(path, "w") as f:
            f.write("https://a.com/3\n\nb.com/4\n")
        self.patch(builtins, "input", mock.Mock(side_effect=["https://a.com/1 https://a.com/2", "https://a.com/1", "hello", path, ""]))
        self.assertEqual(video_download.get_urls(), ["https://a.com/1", "https://a.com/2", "https://a.com/3", "https://b.com/4"])

    def test_one_bad_link_does_not_stop_the_others(self):
        infos = {"a": {"title": "Same"}, "b": None, "c": {"title": "Same"}, "d": {"_type": "playlist"}}
        self.patch(video_download, "get_video_info", infos.get)
        run = self.patch(video_download, "run_download", mock.Mock(return_value=True))
        video_download.download_several(list("abcd"), self.dir, "mp4", 720)
        self.assertEqual([os.path.basename(call.args[1]["outtmpl"]) for call in run.mock_calls],
                         ["%(title)s.%(ext)s", "%(title)s [%(id)s].%(ext)s"])
        self.assertIn("Downloaded 2 of 4", self.out.getvalue())

    def test_failure_is_reported(self):
        opts = {"quiet": True, "no_warnings": True, "ignoreerrors": True, "retries": 0, "extractor_retries": 0}
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertFalse(video_download.run_download("http://127.0.0.1:9/none.mp4", opts))


class DarkMode(Quiet):
    GRAY = pdf_dark_mode.STYLES["1"]

    def convert(self, doc, style=GRAY):
        result = os.path.join(self.dir, "out.pdf")
        with pymupdf.open("pdf", doc.tobytes()) as source:
            pdf_dark_mode.convert_pdf_to_dark_mode(source, result, style)
        return pymupdf.open(result)

    @staticmethod
    def pixels(page):
        pix = page.get_pixmap(alpha=False)
        return np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, 3).astype(int)

    @staticmethod
    def picture(array):
        array = np.ascontiguousarray(np.clip(array, 0, 255).astype(np.uint8))
        return pymupdf.Pixmap(pymupdf.csRGB, array.shape[1], array.shape[0], array.tobytes(), False)

    def light_photo(self):
        """Mostly bright, like a snowy scene, but with no flat paper colour."""
        shade = np.linspace(110, 250, 100)[:, None, None] + np.linspace(-20, 20, 100)[None, :, None]
        return self.picture(np.broadcast_to(shade + [10, 0, -10], (100, 100, 3)))

    def assertColour(self, pixel, colour, delta=3):
        for got, wanted in zip(pixel, colour):
            self.assertAlmostEqual(got, wanted, delta=delta, msg=f"{pixel} is not {colour}")

    def test_every_style_maps_paper_and_ink(self):
        for style in pdf_dark_mode.STYLES.values():
            doc = pymupdf.open()
            page = doc.new_page(width=200, height=200)
            page.draw_rect((50, 50, 150, 150), color=None, fill=(0, 0, 0))
            shown = self.pixels(self.convert(doc, style)[0])
            self.assertColour(shown[10, 10], [255 * c for c in style.background])
            self.assertColour(shown[100, 100], [255 * c for c in style.text])

    def test_photos_keep_their_colours_at_every_rotation(self):
        for rotation in (0, 90, 180, 270):
            doc = pymupdf.open()
            page = doc.new_page(width=300, height=200)
            page.insert_text((20, 30), "Some text")
            page.insert_image((150, 50, 250, 150), pixmap=self.light_photo())
            page.set_cropbox(pymupdf.Rect(10, 10, 290, 190))
            page.set_rotation(rotation)
            before = self.pixels(page)
            result = self.convert(doc)
            after = self.pixels(result[0])
            photo = pymupdf.Rect(145, 45, 235, 135) * page.rotation_matrix  # a little inside its edges
            x0, y0, x1, y1 = map(int, photo.normalize())
            self.assertLess(abs(after - before)[y0:y1, x0:x1].max(), 4, f"rotation {rotation}")
            self.assertColour(after[3, 3], (30, 30, 30))
            self.assertIn("Some text", result[0].get_text())

    def test_diagrams_turn_dark(self):
        drawing = np.full((100, 100, 3), 255)
        drawing[20:80, 48:52] = 0
        doc = pymupdf.open()
        doc.new_page(width=300, height=200).insert_image((100, 50, 200, 150), pixmap=self.picture(drawing))
        self.assertColour(self.pixels(self.convert(doc)[0])[60, 110], (30, 30, 30))

    def test_scanned_page_loses_its_paper_colour(self):
        scan = np.full((400, 300, 3), (232, 220, 192))
        scan[100:300:20, 60:240] = (70, 60, 50)
        doc = pymupdf.open()
        doc.new_page(width=300, height=400).insert_image((0, 0, 300, 400), pixmap=self.picture(scan))
        shown = self.pixels(self.convert(doc)[0])
        self.assertColour(shown[50, 50], (30, 30, 30), 6)
        self.assertGreater(shown[120, 150].min(), 190)  # faded ink becomes bright text

    def test_dark_pages_stay_as_they_are(self):
        doc = pymupdf.open()
        page = doc.new_page(width=200, height=200)
        page.draw_rect(page.rect, color=None, fill=(0.1, 0.1, 0.2))
        self.assertColour(self.pixels(self.convert(doc)[0])[100, 100], (26, 26, 51))

    def test_previews(self):
        doc = pymupdf.open()
        doc.new_page().insert_text((50, 50), "Hello")
        pictures = pdf_dark_mode.make_previews(doc)
        self.assertEqual([p.key for p in pictures], list(pdf_dark_mode.STYLES))
        self.assertTrue(all(p.png.startswith(b"\x89PNG") for p in pictures))


class RightToLeft(Quiet):
    @staticmethod
    def page(*lines):
        """A page whose letters are given from left to right, 10 points each. "|" joins letters in one shape."""
        blocks = []
        for row, shapes in enumerate(lines):
            chars = []
            for i, shape in enumerate(shapes):
                first, *others = shape.split("|")
                chars += [{"c": c, "bbox": (i * 10 + 10, row * 20, i * 10 + 10, row * 20 + 12)} for c in reversed(others)]
                chars.append({"c": first, "bbox": (i * 10, row * 20, i * 10 + 10, row * 20 + 12)})
            line = {"spans": [{"size": 12, "chars": chars}], "bbox": (0, row * 20, len(shapes) * 10, row * 20 + 12), "dir": (1, 0)}
            blocks.append({"lines": [line]})
        return mock.Mock(get_text=lambda *a, **k: {"blocks": blocks})

    def read(self, *lines):
        return right_to_left.read_page(self.page(*lines)).rstrip("\n").split("\n")

    def test_reading_order(self):
        self.assertEqual(self.read("ملاس"), ["سالم"])
        self.assertEqual(self.read("5.52 رعسلا"), ["السعر 5.52"])  # numbers go from left to right
        self.assertEqual(self.read("ةعئار Clean Code باتك"), ["كتاب Clean Code رائعة"])
        self.assertEqual(self.read("one word: مالس in it"), ["one word: سلام in it"])

    def test_brackets_stored_either_way(self):
        self.assertEqual(self.read("(حيضوت) نوثياب"), ["بايثون (توضيح)"])
        self.assertEqual(self.read(")حيضوت( نوثياب"), ["بايثون (توضيح)"])

    def test_letters_that_share_a_shape(self):
        self.assertEqual(self.read(["م", "ل|ا", "س"]), ["سلام"])
        self.assertEqual(self.read(["م", "ا|ل", "س"]), ["سلام"])  # stored the other way round
        self.assertEqual(self.read(["م", "\ufefb", "س"]), ["سلام"])
        self.assertEqual(self.read([".", "ل|ل|ه", "ا"]), ["الله."])

    def test_accents_and_shapes_stored_from_right_to_left(self):
        """As InDesign does it: accents after their letter, but extra letters before their shape."""
        def line(*letters):  # (letter, left edge, width)
            chars = [{"c": c, "bbox": (x, 0, x + width, 12)} for c, x, width in letters]
            return {"spans": [{"size": 12, "chars": chars}], "bbox": (0, 0, 60, 12), "dir": (1, 0)}
        accents = line(("ي", 50, 10), ("\u064f", 50, 0), ("و", 40, 10), ("ل", 30, 10), ("\u064e", 31, 0), ("د", 20, 11))
        shapes = line(("س", 50, 10), ("ا", 50, 0), ("ل", 40, 10), ("م", 30, 10))
        both = line(("ك", 50, 10), ("ل", 40, 10), ("ا", 40, 0), ("م", 30, 10), ("ت", 20, 10), ("\u064f", 20, 0))
        page = mock.Mock(get_text=lambda *a, **k: {"blocks": [{"lines": [x]} for x in (accents, shapes, shapes, both)]})
        self.assertEqual(right_to_left.read_page(page).split("\n")[:4], ["يُولَد", "سلام", "سلام", "كلماتُ"])

    def test_letters_are_searchable(self):
        self.assertEqual(self.read("\ufe8f\ufe8e\ufe98\ufedb"), ["كتاب"])
        self.assertEqual(self.read("باـــتك"), ["كتاب"])


class PdfToText(Quiet):
    def pdf(self, name="book.pdf", text="Hello world, this is a page of text.", **options):
        path = os.path.join(self.dir, name)
        with pymupdf.open() as doc:
            page = doc.new_page()
            if text:
                page.insert_text((50, 50), text)
            else:
                page.insert_image(page.rect, pixmap=pymupdf.Pixmap(pymupdf.csGRAY, 60, 80, b"\xf0" * 4800, False))
            doc.save(path, **options)
        return path

    def run_with(self, *answers):
        self.patch(builtins, "input", mock.Mock(side_effect=[*answers, EOFError]))
        pdf_to_text.main()
        return self.out.getvalue()

    def saved(self, name="book.txt"):
        with open(os.path.join(self.dir, name), encoding="utf-8") as f:
            return f.read()

    def test_existing_file_is_kept(self):
        path = self.pdf()
        notes = os.path.join(self.dir, "book.txt")
        with open(notes, "w") as f:
            f.write("my notes")
        self.run_with(path, "")
        self.assertEqual(self.saved(), "my notes")
        self.assertIn("Hello world", self.saved("book (2).txt"))
        self.run_with(path, notes, "n", os.path.join(self.dir, "other"))
        self.assertEqual(self.saved(), "my notes")
        self.assertIn("Hello world", self.saved("other.txt"))

    def test_locked_pdf_asks_for_the_password(self):
        path = self.pdf(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="a", owner_pw="b")
        self.assertIn("not the right password", self.run_with(path, "wrong", "a", ""))
        self.assertIn("Hello world", self.saved())

    def test_path_dragged_into_the_terminal(self):
        self.run_with(self.pdf("my book.pdf").replace(" ", "\\ "), "")
        self.assertIn("Hello world", self.saved("my book.txt"))

    def test_scanned_pages_are_recognised(self):
        self.patch(pdf_to_text.scans, "ask_language_for", lambda count, total: ("eng",))
        self.patch(pdf_to_text.scans, "prepare", lambda languages: True)
        self.patch(pdf_to_text.scans, "_tesseract", lambda png, languages: "Words from the picture\n")
        self.run_with(self.pdf(text=""), "")
        self.assertEqual(self.saved(), "Words from the picture\n")

    def test_enter_skips_a_few_illustrations_but_reads_a_scanned_book(self):
        self.patch(pdf_to_text.scans.settings, "FILE", os.path.join(self.dir, "settings.json"))
        self.patch(builtins, "input", lambda text: "")
        self.assertEqual(pdf_to_text.scans.ask_language_for(3, 70), ())
        self.assertEqual(pdf_to_text.scans.ask_language_for(70, 70), ("eng",))

    def test_nothing_is_saved_without_text(self):
        self.patch(pdf_to_text.scans, "ask_language_for", lambda count, total: ())
        self.assertIn("nothing was saved", self.run_with(self.pdf(text=""), ""))
        self.assertEqual(os.listdir(self.dir), ["book.pdf"])

    def test_folder(self):
        self.patch(pdf_to_text.scans, "ask_language", lambda: ())
        self.pdf("a.pdf"), self.pdf("b.pdf"), self.pdf("b_dark.pdf")
        self.pdf("locked.pdf", encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="a", owner_pw="b")
        with open(os.path.join(self.dir, "a.txt"), "w") as f:
            f.write("my notes")
        with open(os.path.join(self.dir, "broken.pdf"), "w") as f:
            f.write("nothing")
        said = self.run_with(self.dir, "")
        self.assertIn("4 PDFs in this folder", said)
        self.assertIn("Converted: 1, already there: 1", said)
        self.assertIn("Not converted: broken.pdf, locked.pdf", said)
        self.assertEqual(self.saved("a.txt"), "my notes")
        self.assertIn("Hello world", self.saved("b.txt"))

    def picture_book(self, pages=1, above="The text above it.", below="The text below it."):
        """Each page has text, a picture and more text. All pages have the same background."""
        path = os.path.join(self.dir, "book.pdf")
        with pymupdf.open() as doc:
            for number in range(pages):
                page = doc.new_page()
                page.insert_image(page.rect, pixmap=pymupdf.Pixmap(pymupdf.csGRAY, 30, 40, b"\xf0" * 1200, False))
                page.insert_text((50, 100), above)
                shade = bytes([number * 20 + 10])
                page.insert_image((50, 150, 350, 350), pixmap=pymupdf.Pixmap(pymupdf.csGRAY, 60, 40, shade * 2400, False))
                page.insert_text((50, 400), below)
            doc.save(path)
        return path

    def test_pictures_are_saved_and_marked_in_the_text(self):
        said = self.run_with(self.picture_book(4), "")
        self.assertIn("4 pictures saved, on pages 1, 2, 3, 4", said)
        self.assertIn("The text above it.\n[Picture: book_pictures/page 2.png]\nThe text below it.", self.saved())
        self.assertEqual(sorted(os.listdir(os.path.join(self.dir, "book_pictures"))), [f"page {n}.png" for n in range(1, 5)])
        self.assertEqual(sorted(os.listdir(self.dir)), ["book.pdf", "book.txt", "book_pictures"])

    def test_a_replaced_text_keeps_other_files_in_its_folder(self):
        folder = os.path.join(self.dir, "book_pictures")
        os.mkdir(folder)
        for name in ("mine.png", "page 1.png"):
            with open(os.path.join(folder, name), "w") as f:
                f.write("old")
        self.run_with(self.picture_book(), "")
        with open(os.path.join(folder, "mine.png")) as f:
            self.assertEqual(f.read(), "old")
        self.assertGreater(os.path.getsize(os.path.join(folder, "page 1.png")), 3)

    def test_pages_that_are_not_read_are_saved_as_pictures(self):
        path = self.pdf(text="")
        with pymupdf.open(path) as doc:
            doc.new_page().insert_text((50, 50), "This page has enough words to be a normal page.")
            doc.saveIncr()
        self.patch(pdf_to_text.scans, "ask_language_for", lambda count, total: ())
        self.assertIn("1 picture saved, on page 1; 1 page with only a picture not read)", self.run_with(path, ""))
        self.assertTrue(self.saved().startswith("[Picture: book_pictures/page 1.png]\n\nThis page"), self.saved())
        self.patch(pdf_to_text.scans, "ask_language_for", lambda count, total: ("eng",))
        self.patch(pdf_to_text.scans, "prepare", lambda languages: True)
        self.patch(pdf_to_text.scans, "_tesseract", lambda png, languages: "Words from the picture\n")
        self.run_with(path, "read")
        self.assertTrue(self.saved("read.txt").startswith("Words from the picture\n\nThis page"))

    def test_a_failure_leaves_no_file_behind(self):
        self.patch(pdf_to_text, "read_document", mock.Mock(side_effect=RuntimeError("damaged page")))
        self.assertIn("damaged page", self.run_with(self.pdf(), ""))
        self.assertEqual(os.listdir(self.dir), ["book.pdf"])

    def test_file_given_after_the_command(self):
        self.patch(sys, "argv", ["tool", self.pdf()])
        self.run_with("")
        self.assertIn("Hello world", self.saved())

    def test_words_cut_at_the_line_end(self):
        join = pdf_to_text.join_split_words
        self.assertEqual(join("region propos-\nals which are"), "region proposals\nwhich are")
        self.assertEqual(join("a real-time car, real-\ntime too"), "a real-time car, real-time\ntoo")
        self.assertEqual(join("state-of-\nthe-art work"), "state-of-the-art\nwork")
        self.assertEqual(join("pages 12-\n15 and Jean-\nPaul"), "pages 12-\n15 and Jean-\nPaul")

    def test_cut_words_keep_a_hyphen_of_their_own(self):
        join = pdf_to_text.join_split_words
        self.assertEqual(join("A specific platform, platform-\nspecific code"), "A specific platform, platform-specific\ncode")
        self.assertEqual(join("On the back ground, the back-\nground and background"), "On the back ground, the background\nand background")
        self.assertEqual(join("in accessible words, in-\naccessible"), "in accessible words, inaccessible\n")
        self.assertEqual(join("how can it ever work, how-\never"), "how can it ever work, however\n")
        for text, result in (("non-\nallocated", "non-allocated"), ("Self-\ncontained", "Self-contained"), ("non-\nsense", "nonsense"),
                             ("self-\nishness", "selfishness"), ("full-\nness", "fullness"), ("platform-\nspecific", "platformspecific")):
            self.assertEqual(join(text), result + "\n")


class FolderOfPdfs(Quiet):
    def setUp(self):
        super().setUp()
        self.source, self.target = os.path.join(self.dir, "books"), os.path.join(self.dir, "texts")

    def add(self, *names, text="Some words"):
        for name in names:
            path = os.path.join(self.source, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with pymupdf.open() as doc:
                doc.new_page().insert_text((50, 50), text)
                doc.save(path)


class PdfFolders(FolderOfPdfs):
    def convert(self, *answers):
        """What the tool makes of the folder, and what it asked."""
        before = set(ui.files_in(self.dir))
        self.patch(sys, "argv", ["tool", self.source])
        asked = self.patch(builtins, "input", mock.Mock(side_effect=answers))
        pdf_files.run("Text", "", ".txt", lambda first, many: pdf_to_text.convert)
        self.assertEqual(asked.call_count, len(answers))
        return sorted(os.path.relpath(f, self.dir) for f in set(ui.files_in(self.dir)) - before)

    def test_subfolders_are_asked_about(self):
        self.add("a.pdf", "b.pdf", "one/c.pdf", "one/two/d.pdf")
        self.assertEqual(self.convert("n", ""), ["books/a.txt", "books/b.txt"])
        self.assertIn("2 PDFs in this folder, 2 in its subfolders.", self.out.getvalue())
        self.assertEqual(self.convert("", ""), ["books/one/c.txt", "books/one/two/d.txt"])
        self.assertIn("Converted: 2, already there: 2", self.out.getvalue())

    def test_no_question_without_subfolders(self):
        self.add("a.pdf", "b.PDF")
        self.assertEqual(self.convert(""), ["books/a.txt", "books/b.txt"])

    def test_only_in_subfolders(self):
        self.add("one/subject.pdf", "two/subject.pdf")
        self.assertEqual(self.convert("n", ""), [])  # asks for another folder
        self.assertEqual(self.convert("y", ""), ["books/one/subject.txt", "books/two/subject.txt"])

    def test_another_folder_gets_the_same_subfolders(self):
        self.add("a.pdf", "one/subject.pdf", "two/subject.pdf")
        self.add("empty/scan.pdf", text="")
        self.patch(pdf_to_text.scans, "ask_language", lambda: None)
        self.assertEqual(self.convert("y", self.target), ["texts/a.txt", "texts/one/subject.txt", "texts/two/subject.txt"])
        self.assertEqual(sorted(os.listdir(self.target)), ["a.txt", "one", "two"])  # no empty or unfinished folder

    def test_hidden_files_and_own_results_are_left_out(self):
        self.add("a.pdf", "b.pdf", ".c.pdf", ".hidden/d.pdf", "one/a_dark.pdf", "a_searchable (2).pdf")
        self.assertEqual(self.convert(""), ["books/a.txt", "books/b.txt"])

    def test_a_damaged_file_is_named_with_its_folder(self):
        self.add("one/subject.pdf", "two/subject.pdf")
        with open(os.path.join(self.source, "two", "subject.pdf"), "w") as f:
            f.write("no PDF")
        self.assertEqual(self.convert("y", ""), ["books/one/subject.txt"])
        self.assertIn("Not converted: two/subject.pdf", self.out.getvalue())


class PdfCommands(FolderOfPdfs):
    def setUp(self):
        super().setUp()
        self.patch(sys, "stdin", sys.stdin)  # the command closes it
        self.patch(builtins, "input", mock.Mock(side_effect=EOFError))

    def run_command(self, *given):
        """The exit code, and the files that are new."""
        before = set(ui.files_in(self.dir))
        self.patch(sys, "argv", ["pdf_commands.py", *given])
        with contextlib.redirect_stderr(io.StringIO()) as self.progress:
            try:
                code = pdf_commands.main()
            except SystemExit as e:
                code = e.code
            finally:
                if getattr(sys.stdin, "name", "") == os.devnull:
                    sys.stdin.close()
        return code, sorted(os.path.relpath(f, self.dir) for f in set(ui.files_in(self.dir)) - before)

    def test_one_file(self):
        self.add("a.pdf")
        pdf = os.path.join(self.source, "a.pdf")
        for given, wanted in (
            (["text", pdf], "books/a.txt"),
            (["text", pdf, "--to", os.path.join(self.dir, "b.txt")], "b.txt"),
            (["text", pdf, "--to", self.target], "texts/a.txt"),
            (["dark", pdf, "--look", "Black"], "books/a_dark.pdf"),
            (["epub", pdf, "--to", self.target], "texts/a.epub"),
        ):
            with self.subTest(given):
                self.assertEqual(self.run_command(*given), (0, [wanted]))
        self.assertNotIn("Page", self.out.getvalue())
        self.assertIn("Page 1/1", self.progress.getvalue())

    def test_a_folder(self):
        self.add("a.pdf", "one/subject.pdf", "two/subject.pdf")
        self.assertEqual(self.run_command("text", self.source), (0, ["books/a.txt"]))
        self.assertIn("Left out: 2 in its subfolders", self.out.getvalue())
        self.assertEqual(self.run_command("text", self.source, "--subfolders", "--to", self.target),
                         (0, ["texts/a.txt", "texts/one/subject.txt", "texts/two/subject.txt"]))

    def test_results_are_only_replaced_when_asked(self):
        self.add("a.pdf")
        pdf, result = os.path.join(self.source, "a.pdf"), os.path.join(self.source, "a.txt")
        for path in (pdf, self.source):
            for options, wanted in (([], "mine"), (["--replace"], "Some words\n")):
                with open(result, "w") as f:
                    f.write("mine")
                self.assertEqual(self.run_command("text", path, *options)[0], 0)
                with open(result) as f:
                    self.assertEqual(f.read(), wanted)
        with open(pdf, "rb") as f:
            before = f.read()
        self.assertEqual(self.run_command("dark", pdf, "--to", pdf, "--replace"), (1, []))
        with open(pdf, "rb") as f:
            self.assertEqual(f.read(), before)

    def test_exit_codes(self):
        self.add("good/a.pdf", "mixed/a.pdf", "mixed/broken.pdf", "empty/scan.pdf")
        self.add("empty/scan.pdf", text="")
        with open(os.path.join(self.source, "mixed", "broken.pdf"), "w") as f:
            f.write("no PDF")
        for name, wanted in (("good", 0), ("mixed", 1), ("mixed/broken.pdf", 1), ("missing.pdf", 1), ("empty", 3), ("", 3)):
            with self.subTest(name):
                self.assertEqual(self.run_command("text", os.path.join(self.source, name))[0], wanted)
        for given in (["text"], ["dark", "a.pdf", "--look", "pink"], ["searchable", "a.pdf"]):
            self.assertEqual(self.run_command(*given), (2, []))

    def test_scanned_pages_need_a_language(self):
        with pymupdf.open() as doc:
            doc.new_page().insert_text((50, 50), "A page with real text on it")
            page = doc.new_page()
            page.insert_image(page.rect, pixmap=pymupdf.Pixmap(pymupdf.csGRAY, pymupdf.IRect(0, 0, 60, 80), False))
            os.mkdir(self.source)
            doc.save(pdf := os.path.join(self.source, "a.pdf"))
        prepare = self.patch(pdf_commands.scans, "prepare", mock.Mock(side_effect=lambda languages: print("50%") or True))
        self.patch(pdf_commands.scans, "read_pages", lambda doc, numbers, *rest, **more: {n: "Words of the scan" for n in numbers})
        self.assertEqual(self.run_command("text", pdf)[0], 0)
        self.assertIn("; 1 page with only a picture not read)", self.out.getvalue())
        prepare.assert_not_called()
        self.assertEqual(self.run_command("text", pdf, "--language", "Arabic", "--replace")[0], 0)
        prepare.assert_called_with(("ara", "eng"))
        self.assertNotIn("50%", self.out.getvalue())
        with open(os.path.join(self.source, "a.txt")) as f:
            self.assertIn("Words of the scan", f.read())
        prepare.side_effect = lambda languages: False
        self.assertEqual(self.run_command("text", pdf, "--language", "arabic", "--replace")[0], 1)


class LinkAddresses(Quiet):
    def read(self, *pages, rotation=0):
        """Each page: its HTML, or a list of (place, address) for links on an empty page with a picture."""
        with pymupdf.open() as doc:
            for content in pages:
                page = doc.new_page()
                if isinstance(content, str):
                    page.insert_htmlbox((50, 50, 250, 400), content)
                else:
                    page.insert_text((50, 40), "A page with a picture")
                    page.insert_image((50, 100, 250, 300), pixmap=pymupdf.Pixmap(pymupdf.csGRAY, 60, 80, bytes(range(240)) * 20, False))
                    for place, address in content:
                        page.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(place), "uri": address})
                page.set_rotation(rotation)
            saved = doc.tobytes()
        with pymupdf.open("pdf", saved) as doc:
            return pdf_to_text.read_document(doc, ())[0]

    def test_address_comes_after_the_words(self):
        page = '<p>Take <a href="https://gnu.org/bash">bash</a> as a reference (or <a href="https://a.com/x">this.)</a></p>'
        text = "Take bash (https://gnu.org/bash) as a reference (or this (https://a.com/x).)"
        for rotation in (0, 90, 180, 270):
            self.assertEqual(" ".join(self.read(page, rotation=rotation).split()), text, rotation)

    def test_link_over_two_lines_gets_one_address(self):
        text = self.read('<p>Read <a href="https://a.com/x">a long title that needs more than one line</a> today.</p>')
        self.assertEqual(" ".join(text.split()), "Read a long title that needs more than one line (https://a.com/x) today.")

    def test_printed_address_is_not_repeated(self):
        self.assertEqual(self.read('<p><a href="https://www.example.org/">example.org</a></p>'), "example.org")
        self.assertEqual(self.read('<p><a href="https://a.com/b">Here</a>: http://a.com/b.</p>'), "Here: http://a.com/b.")
        self.assertEqual(self.read('<p><a href="https://a.com">Home</a>: https://a.com/b</p>'), "Home (https://a.com): https://a.com/b")
        self.assertEqual(self.read('<p><a href="https://a.com">Home</a>: my@a.com</p>'), "Home (https://a.com): my@a.com")

    def test_mail_addresses_and_useless_links(self):
        self.assertEqual(self.read('<p><a href="mailto:me@a.com?subject=Hi">Write</a> or <a href="javascript:x()">print</a></p>'),
                         "Write (me@a.com) or print")

    def test_header_gets_its_address_once(self):
        page = '<p><a href="https://shop.com">My shop</a></p>'
        self.assertEqual(self.read(page, page, page), "My shop (https://shop.com)\n\nMy shop\n\nMy shop")

    def test_link_of_a_picture(self):
        text = self.read([((50, 100, 250, 300), "https://a.com/photo")])
        self.assertEqual(text, "A page with a picture\n\x000\x00\n[Link: https://a.com/photo]")

    def test_arabic(self):
        page = """<p dir="rtl">اقرأ <a href="https://a.com/1">هنا</a> ثم <a href="https://a.com/2">هنا</a> من فضلك</p>"""
        self.assertIn("هنا (https://a.com/1) ثم هنا (https://a.com/2) من", " ".join(self.read(page).split()))

    def test_scanned_page(self):
        with pymupdf.open() as doc:
            page = doc.new_page()
            page.insert_image(page.rect, pixmap=pymupdf.Pixmap(pymupdf.csGRAY, 60, 80, b"\xf0" * 4800, False))
            for y, address in ((100, "https://a.com/hidden"), (200, "https://a.com/printed")):
                page.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(50, y, 150, y + 20), "uri": address})
            saved = doc.tobytes()
        self.patch(pdf_to_text.scans, "prepare", return_value=True)
        self.patch(pdf_to_text.scans, "read_pages", return_value={0: "Words, and a.com/printed"})
        with pymupdf.open("pdf", saved) as doc:
            self.assertEqual(pdf_to_text.read_document(doc, ("eng",))[0], "Words, and a.com/printed\n[Link: https://a.com/hidden]")


class Typewriter(Quiet):
    """Letters of Courier in size 10 are 6 points wide."""

    def read(self, *lines, font="cour"):
        with pymupdf.open() as doc:
            page = doc.new_page()
            for x, y, text in lines:
                page.insert_text((x, y), text, fontname=font, fontsize=10)
            return "".join(text for _, text in typewriter.read_blocks(page))

    def test_spaces_come_back(self):
        code = (50, 100, "int main()"), (50, 112, "{"), (74, 124, "return 0;"), (50, 136, "}")
        self.assertEqual(self.read(*code), "int main()\n{\n    return 0;\n}\n")
        cub3d = (98, 100, "1111"), (98, 112, "1001"), (50, 124, "111111111001"), (50, 136, "111111111111")
        self.assertEqual(self.read(*cub3d), " " * 8 + "1111\n" + " " * 8 + "1001\n111111111001\n111111111111\n")

    def test_stored_spaces_are_not_doubled(self):
        self.assertEqual(self.read((50, 100, "{"), (50, 112, "    return 0;"), (74, 124, "}")), "{\n    return 0;\n    }\n")

    def test_a_wide_space_does_not_cut_a_row(self):
        self.assertEqual(self.read((50, 100, "int a;"), (134, 100, "// one"), (50, 112, "int b;")), "int a;        // one\nint b;\n")

    def test_normal_text_is_not_indented(self):
        self.assertEqual(self.read((90, 100, "A title"), (50, 124, "Some text"), font="helv"), "A title\nSome text\n")

    def test_only_lines_that_belong_together_are_compared(self):
        with pymupdf.open() as doc:
            page = doc.new_page()
            for x, y, text, font, size in ((50, 100, "Files:", "helv", 10), (110, 100, "main.cpp,", "cour", 10), (50, 112, "a.cpp", "cour", 10),
                                           (90, 140, "A note in", "cour", 12), (90, 154, "a box", "cour", 12)):
                page.insert_text((x, y), text, fontname=font, fontsize=size)
            text = "".join(text for _, text in typewriter.read_blocks(page))
        self.assertEqual(text, "Files:\nmain.cpp,\na.cpp\nA note in\na box\n")

    def test_font_names(self):
        for name, typed in (("LMMono8,monospace", True), ("LiberationMono", True), ("*Courier New", True), ("SourceCodePro", True),
                            ("ArialUnicodeMS", False), ("MonotypeCorsiva", False), ("LMRoman12,serif", False)):
            self.assertEqual(bool(typewriter.FONT.search(name)), typed, name)


class Figures(Quiet):
    def found(self, draw, caption=""):
        with pymupdf.open() as doc:
            page = doc.new_page()
            page.insert_text((60, 320), caption or "Some text below it")
            draw(page)
            return len(figures.find_figures(page, frames=False))

    def test_only_real_drawings_count(self):
        def table(page):
            for y in range(100, 301, 40):
                page.draw_line((50, y), (350, y))
                page.insert_text((60, y + 20), "a cell")
            for x in (50, 200, 350):
                page.draw_line((x, 100), (x, 300))

        def note(page):
            page.draw_rect((50, 100, 350, 160), fill=(1, 1, 0))
            page.insert_text((120, 130), "Take care")
            for size in (5, 10, 15):
                page.draw_circle((80, 130), size)

        def boxes_with_arrows(page):
            for y in (100, 180, 260):
                page.draw_rect((50, y, 350, y + 40))
                page.insert_text((60, y + 20), "a box")
                if y < 260:
                    page.draw_line((102, y + 40), (102, y + 80))
                    page.draw_line((98, y + 74), (102, y + 80))

        def bars(page):
            page.draw_rect((50, 100, 350, 300))
            for x, height in ((80, 50), (160, 90), (240, 150)):
                page.draw_rect((x, 300 - height, x + 40, 300), fill=(0, 0, 1))
                page.insert_text((x, 295), "bar", color=(1, 1, 1))

        self.assertEqual([self.found(draw) for draw in (table, note, boxes_with_arrows, bars)], [0, 0, 1, 1])
        self.assertEqual(self.found(table, "Figure 3: what a table looks like"), 1)


class Searchable(Quiet):
    WORDS = [[("Hello", 100, 100, 150, 112), ("world", 155, 100, 200, 112)],
             [("كتاب", 300, 200, 340, 214), ("هذا", 345, 200, 370, 214)]]

    def scan(self, rotation=0, crop=None):
        doc = pymupdf.open()
        page = doc.new_page(width=500, height=700)
        page.insert_image(page.rect, pixmap=pymupdf.Pixmap(pymupdf.csGRAY, 50, 70, b"\xf0" * 3500, False))
        if crop:
            page.set_cropbox(crop)
        page.set_rotation(rotation)
        return doc

    def test_words_are_over_their_picture(self):
        for rotation in (0, 90, 180, 270):
            for crop in (None, pymupdf.Rect(20, 30, 480, 660)):
                with self.subTest(rotation=rotation, crop=crop):
                    doc = self.scan(rotation, crop)
                    before = doc[0].get_pixmap().samples
                    text_layer.TextLayer(doc).add(doc[0], self.WORDS)
                    page = pymupdf.open("pdf", doc.tobytes())[0]
                    self.assertEqual(page.get_pixmap().samples, before)
                    found = page.search_for("Hello world")[0] * page.rotation_matrix
                    for got, wanted in zip(found, (100, 100, 200, 112)):
                        self.assertAlmostEqual(got, wanted, delta=1.5)
                    self.assertTrue(page.search_for("هذا كتاب"))

    def test_letters_are_stored_as_they_are_drawn(self):
        self.assertEqual(text_layer.as_drawn("Hello"), "Hello")
        self.assertEqual(text_layer.as_drawn("كتاب"), "باتك")
        self.assertEqual(text_layer.as_drawn("(عام2024"), "2024ماع)")

    def test_result_is_no_longer_a_scan(self):
        self.patch(searchable_pdf.scans, "read_pages", lambda doc, numbers, *rest: {n: self.WORDS for n in numbers})
        for style in (None, pdf_dark_mode.STYLES["2"]):
            out = os.path.join(self.dir, "out.pdf")
            self.assertIn("4 words", searchable_pdf.make_searchable(self.scan(), out, ("eng",), style))
            with pymupdf.open(out) as doc:
                self.assertIn("Hello world", doc[0].get_text())
                self.assertEqual(doc[0].get_pixmap().pixel(250, 350)[0] < 40, bool(style))

    def test_normal_pdf_is_left_alone(self):
        doc = pymupdf.open()
        doc.new_page().insert_text((50, 50), "This page has real text already.")
        with self.assertRaises(pdf_files.NothingToDo):
            searchable_pdf.check(doc)


class Epub(Quiet):
    LONG = "This is a sentence that is long enough to fill the line of a page in a normal book, and it goes"

    def convert(self, doc, **options):
        out = os.path.join(self.dir, "book.epub")
        said = pdf_to_epub.convert(pymupdf.open("pdf", doc.tobytes()), out, **options)
        with zipfile.ZipFile(out) as book:
            self.assertEqual(book.infolist()[0].filename, "mimetype")
            self.files = {n: book.read(n) for n in book.namelist()}
        for name, data in self.files.items():
            if name.endswith((".xhtml", ".opf", ".ncx", ".xml")):
                xml.etree.ElementTree.fromstring(data)  # raises if it isn't well-formed
        self.text = "".join(d.decode() for n, d in self.files.items() if "chapter" in n)
        return said

    def book(self, pages=6, outline=False):
        doc = pymupdf.open()
        for n in range(1, pages + 1):
            page = doc.new_page(width=500, height=700)
            page.insert_text((50, 40), f"{n}   My running title", fontsize=9)
            page.insert_text((245, 680), str(n), fontsize=9)
            y = 100
            if n % 2:
                page.insert_text((50, y), f"Chapter {n}", fontsize=22)
                y += 40
            for k in range(3):
                page.insert_text((50, y + 14 * k), self.LONG[:88], fontsize=10)
            page.insert_text((50, y + 42), "on to a short end." if n % 2 else "and it is never finish-", fontsize=10)
            page.insert_text((50, y + 80), "A second & <last> paragraph.", fontsize=10) if n % 2 else None
        if outline:
            doc.set_toc([[1, "One", 1], [2, "Inside", 2], [1, "Two", 4], [1, "Three", 5]])
        return doc

    def test_paragraphs_and_chapters(self):
        self.assertIn("3 chapters", self.convert(self.book()))
        self.assertNotIn("running title", self.text)
        self.assertNotRegex(self.text, r"<p>\W*\d\W*</p>")
        self.assertIn(f"{self.LONG[:88].strip()} on to a short end.</p>", self.text)
        self.assertIn("A second &amp; &lt;last&gt; paragraph.", self.text)
        self.assertIn(b"Chapter 3", self.files["OEBPS/nav.xhtml"])

    def test_outline_becomes_the_table_of_contents(self):
        self.convert(self.book(outline=True))
        nav = self.files["OEBPS/nav.xhtml"].decode()
        self.assertRegex(nav, r'One</a><ol><li><a href="[^"]+">Inside</a></li></ol></li><li><a href="[^"]+">Two')
        for file, place in re.findall(r'href="(chapter\d+\.xhtml)#(p\d+)"', nav):
            self.assertIn(f'id="{place}"'.encode(), self.files["OEBPS/" + file])

    def test_pictures_are_kept(self):
        doc = self.book()
        photo = pymupdf.Pixmap(pymupdf.csRGB, 40, 40, bytes(range(256)) * 18 + bytes(192), False)
        doc[1].insert_image(pymupdf.Rect(100, 300, 300, 450), pixmap=photo)
        self.assertIn("1 picture", self.convert(doc))
        self.assertIn('<img src="images/', self.text)

    def test_headings_are_not_running_titles(self):
        doc = pymupdf.open()
        for n in range(1, 7):
            page = doc.new_page(width=500, height=700)
            page.insert_text((50, 60), f"Article {n}", fontsize=18)
            page.insert_text((50, 100), self.LONG, fontsize=9)
        self.convert(doc)
        self.assertEqual(len(re.findall("Article \\d</h", self.text)), 6)

    def test_arabic_book_opens_from_right_to_left(self):
        page = pdf_to_epub.Page(0, pymupdf.Rect(0, 0, 500, 700),
                                [[pdf_to_epub.Line("هذا كتاب قصير", pymupdf.Rect(300, 100, 450, 112), 10)]])
        self.patch(pdf_to_epub, "read_page", lambda p: page)
        self.convert(self.book(pages=1))
        self.assertIn(b'page-progression-direction="rtl"', self.files["OEBPS/content.opf"])
        self.assertIn(b'dir="rtl"', self.files["OEBPS/chapter1.xhtml"])

    def test_symbols_of_a_font_are_not_taken_for_marks(self):
        lines = [["one \ue000\ue0ff\u00ad"], ["Two \ue003"]]
        page = pdf_to_epub.Page(0, pymupdf.Rect(0, 0, 500, 700), [
            [pdf_to_epub.Line(pdf_to_epub._clean(text), pymupdf.Rect(50, 100 + 50 * i, 400, 112 + 50 * i), 10)]
            for i, (text,) in enumerate(lines)])
        self.patch(pdf_to_epub, "read_page", lambda p: page)
        self.convert(self.book(pages=1))
        self.assertIn("<p>one</p>\n<p>Two</p>", self.text)

    def test_scanned_book(self):
        doc = pymupdf.open()
        page = doc.new_page()
        page.insert_image(page.rect, pixmap=pymupdf.Pixmap(pymupdf.csGRAY, 60, 80, b"\xf0" * 4800, False))
        self.patch(pdf_to_epub.scans, "prepare", lambda languages: True)
        rows = ["level block_num par_num line_num left top width height text".split(),
                "5 1 1 1 200 200 300 40 Words".split(), "5 1 1 2 200 250 300 40 joined.".split(),
                "5 1 2 1 200 330 300 40 Another".split()]
        self.patch(pdf_to_epub.scans, "_tesseract", lambda *args: "\n".join("\t".join(row) for row in rows))
        self.convert(doc, languages=("eng",))
        self.assertIn("<p>Words joined.</p>\n<p>Another</p>", self.text)


class OwnVideo(Quiet):
    def setUp(self):
        super().setUp()
        random.seed(4)
        self.english = self.cues("What do you want, the car is there and it is yours")
        self.patch(video_subtitles, "human_arabic", lambda subtitle_id: self.files)
        self.patch(video_subtitles, "subtitle_links", lambda subtitle_id: {"ara": [], "eng": ["link"]})
        self.patch(video_subtitles, "fetch_subtitle", lambda url, arabic: translate.to_srt(self.english))
        self.patch(video_subtitles.translate, "ensure_ready", lambda: True)
        self.patch(video_subtitles.translate, "translate_subtitle", lambda text: text.replace("What do you want", "ماذا تريد"))
        self.own = self.patch(video_subtitles, "own_subtitles", mock.Mock(return_value=video_subtitles.Own()))
        self.files = []

    @staticmethod
    def cues(text):
        starts, t = [], 5.0
        for _ in range(400):
            t += random.uniform(2, 9)
            starts.append(t)
        return [(s, s + random.uniform(1, 2), text) for s in starts]

    def save(self, name, cues):
        self.files.append(os.path.join(self.dir, name))
        with open(self.files[-1], "w") as f:
            f.write(translate.to_srt([(a, b, "مرحبا") for a, b, _ in cues]))

    def speech(self, cues, noise):
        """The sound of someone saying these cues."""
        signal = sync.cue_signal(cues, int(cues[-1][1] * sync.RATE) + 100)
        return signal + np.random.default_rng(4).normal(0, noise, len(signal))

    def check(self, text, about):
        result = video_subtitles.make_arabic("film.mkv", "movie/tt1")
        self.assertIn(about, result.about)
        got = translate.parse_cues(result.text)
        self.assertIn(text, got[200][2])
        self.assertAlmostEqual(got[200][0], self.english[200][0], delta=0.25)

    def test_arabic_is_moved_to_fit_the_english_in_the_video(self):
        self.own.return_value = video_subtitles.Own(english=translate.to_srt(self.english))
        self.save("other film", self.cues("x"))
        self.save("late and slow", [(a * 25 / 23.976 + 12, b * 25 / 23.976 + 12, t) for a, b, t in self.english])
        self.check("مرحبا", "moved")

    def test_translates_when_no_arabic_belongs_to_the_video(self):
        self.own.return_value = video_subtitles.Own(english=translate.to_srt(self.english))
        self.save("other film", self.cues("x"))
        self.check("ماذا تريد", "translated from the English ones in your video")

    def test_fitted_to_the_sound(self):
        self.patch(video_subtitles.sync, "speech_signal", lambda video: self.speech(self.english, 2))
        self.save("early", [(a - 4, b - 4, t) for a, b, t in self.english])
        self.check("مرحبا", "moved +4.0 s to fit")

    def fit(self, sounds):
        """Fit the saved subtitles the way the background process does it."""
        job = os.path.join(self.dir, "job.json")
        done = os.path.join(self.dir, "fitted.txt")
        with open(job, "w", encoding="utf-8") as f:
            json.dump({"video": "v", "files": self.files, "sounds": sounds, "done": done}, f)
        self.patch(sys, "argv", ["fitting.py", job])
        self.patch(fitting.shutil, "which", return_value="ffmpeg")  # not on every computer, and the sound is made up here
        fitting.main()
        return done

    def test_the_right_subtitles_are_found_while_the_video_plays(self):
        self.save("other", self.cues("x"))
        self.save("early", [(a - 4, b - 4, t) for a, b, t in self.english])
        whole = self.speech(self.english, 2)
        half = len(whole) // 2 // sync.RATE * sync.RATE
        sounds = {"one": whole[:half], "two": whole[half:], "refused": None}
        self.patch(sync, "speech_signal", side_effect=lambda link: sounds[link])
        self.assertEqual(fitting.known("v", self.files), [])
        done = self.fit([(["refused", "one"], half / sync.RATE), (["two"], (len(whole) - half) / sync.RATE)])
        with open(done, encoding="utf-8") as f:
            path, did = f.read().split("\n")[:2]
        self.assertEqual(did, "another version, moved +4.0 s")
        self.assertEqual(fitting.known("v", self.files)[0], path)  # the next time it is ready at once
        with open(path, encoding="utf-8") as f:
            self.assertAlmostEqual(translate.parse_cues(f.read())[200][0], self.english[200][0], delta=0.25)

    def test_every_part_can_start_a_little_later(self):
        whole, cut = self.speech(self.english, 2), 900 * sync.RATE
        parts = [whole[:cut], np.concatenate([self.speech(self.cues("x"), 2)[:5 * sync.RATE], whole[cut:]])]  # 5 s more in between
        found = sync.best_fit_of_parts(self.english, parts)
        self.assertIsInstance(found, sync.PartsFit)
        self.assertTrue(found.heard)
        self.assertEqual([round(fit.shift) for fit in found.fits], [0, 5])
        moved = {text: start for start, _, text in found.move([(100, 101, "first"), (1200, 1201, "second"), (9999, 9999.5, "too late")])}
        self.assertAlmostEqual(moved["first"], 100, delta=0.25)
        self.assertAlmostEqual(moved["second"], 1205, delta=0.25)
        self.assertNotIn("too late", moved)
        self.assertIsInstance(sync.best_fit_of_parts(self.english, [whole[:cut], whole[cut:]]), sync.Fit)
        self.assertFalse(sync.best_fit_of_parts(self.cues("x"), parts).heard)

    def test_nothing_changes_when_the_sound_does_not_tell(self):
        self.save("other", self.cues("x"))
        self.patch(sync, "speech_signal", side_effect=lambda link: self.speech(self.english, 2) if link == "a" else None)
        for sounds in ([(["a"], 0)], [(["refused"], 0)]):
            self.assertFalse(os.path.exists(self.fit(sounds)))
            self.assertEqual(fitting.known("v", self.files), [])

    def test_which_videos_are_listened_to(self):
        track = lambda name, **more: {"url": name, "vcodec": "none", "acodec": "opus", "protocol": "https", **more}
        info = {"formats": [track("large", abr=128, language_preference=10), track("small", abr=48, language_preference=10),
                            track("dub", abr=30, language_preference=-1), track("list", abr=5, language_preference=10, protocol="m3u8")]}
        self.assertEqual(fitting.sound_of([info], [60], ["played"]), [(["small", "played"], 60)])
        self.assertEqual(fitting.sound_of([info, {}], [60, 60], ["a", "b"]), [])
        self.assertFalse(fitting.needed([]))
        self.assertFalse(fitting.needed(["/x/video-1a/arabic-own.ar.srt"]))
        self.assertTrue(fitting.needed(["/x/series-tt1-1-1/arabic-1.ar.srt"]))
        start = self.patch(fitting, "start", return_value=["--script=x"])
        self.assertEqual(watch.listen(sources.Source("x", "tool"), {}, ["/x/a.srt"], self.dir), start.return_value)
        self.assertEqual(start.call_args.args[2], [])  # its sound isn't known, so nothing is started

    def test_says_when_the_timing_is_unknown(self):
        self.patch(video_subtitles.sync, "speech_signal", lambda video: self.speech(self.cues("x"), 2))
        self.save("same", self.english)
        self.check("مرحبا", "couldn't be checked")

    def test_file_names(self):
        for path, wanted in {
            "Breaking.Bad.S02E03.720p.BluRay.x264-GRP.mkv": ("Breaking Bad", "", 2, 3),
            "[SubsPlease] Sousou no Frieren - 05 (1080p) [ABCD1234].mkv": ("Sousou no Frieren", "", None, 5),
            "/x/The Wire/Season 1/03.mkv": ("The Wire", "", 1, 3),
            "1917.2019.1080p.mkv": ("1917", "2019", None, None),
            "Blade Runner 2049 (2017).mkv": ("Blade Runner 2049", "2017", None, None),
        }.items():
            with self.subTest(path):
                self.assertEqual(tuple(vars(video_subtitles.read_name(path)).values()), wanted)


class Setup(Quiet):
    def missing(self, *lines):
        path = os.path.join(self.dir, "requirements.txt")
        with open(path, "w") as f:
            f.write("\n".join(lines))
        return check_setup.missing(path)

    def test_everything_needed_is_here(self):
        self.assertEqual(check_setup.missing(), [])

    def test_only_missing_or_old_packages_are_reported(self):
        self.assertEqual(self.missing("# note", "--only-binary PyMuPDF", "numpy>=1.26", "PyMuPDF<2"), [])
        self.assertEqual(self.missing("numpy>=999", "no-such-package", "yt-dlp"), ["numpy", "no-such-package"])

    def test_packages_behind_an_extra_count(self):
        self.patch(check_setup.metadata, "requires", lambda name: ["no-such-package; extra == 'default'", "other-missing"])
        self.assertEqual(self.missing("yt-dlp[default]"), ["yt-dlp"])
        self.assertEqual(self.missing("yt-dlp"), [])


class Menu(Quiet):
    def test_everything_is_lined_up(self):
        self.patch(history, "FILE", os.path.join(self.dir, "none.json"))
        lines = main.menu_text().split("\n")
        self.assertEqual({len(line) for line in lines[:4]}, {len(lines[0])})
        options = [line for line in lines if line[3:4] in main.TOOLS]
        self.assertEqual(len(options), len(main.TOOLS))
        self.assertEqual(len({line.index(about) for line, (_, about, _) in zip(options, main.TOOLS.values())}), 1)

    def test_downloader_can_be_cancelled(self):
        self.patch(builtins, "input", mock.Mock(side_effect=["1", EOFError]))
        self.patch(video_download.signal, "signal", mock.Mock())
        video_download.main()
        self.assertIn("Cancelled", self.out.getvalue())

    def test_choices(self):
        self.patch(history, "FILE", os.path.join(self.dir, "none.json"))
        self.patch(main, "run_python_script", mock.Mock())
        self.patch(builtins, "input", mock.Mock(side_effect=["99", "4", "q"]))
        self.assertFalse(main.main_menu())
        main.run_python_script.assert_called_once_with("pdf_to_text.py")
        self.assertTrue(main.main_menu())

    def test_given_after_the_command(self):
        self.patch(history, "FILE", os.path.join(self.dir, "none.json"))
        self.patch(os, "environ", {**os.environ, "TOOLKIT_FROM": self.dir})
        os.mkdir(os.path.join(self.dir, "show"))
        for name in ("my book.pdf", "notes.doc", "show/01.mkv"):
            open(os.path.join(self.dir, name), "w").close()
        self.patch(builtins, "input", lambda text: "2")
        for given, wanted in (
            (["my book.pdf"], ("pdf_dark_mode.py", os.path.join(self.dir, "my book.pdf"))),
            (["."], ("pdf_dark_mode.py", self.dir)),
            (["show"], ("video_subtitles.py", os.path.join(self.dir, "show"))),
            (["show/01.mkv"], ("video_subtitles.py", os.path.join(self.dir, "show", "01.mkv"))),
            (["https://a.com/1", "www.b.com/2"], ("video_download.py", "https://a.com/1", "www.b.com/2")),
            (["2"], ("anime.py",)),
            (["notes.doc"], None), (["c"], None), (["missing.pdf"], None), (["a.pdf", "b.pdf"], None),
        ):
            with self.subTest(given):
                run = self.patch(main, "run_python_script", mock.Mock())
                main.open_directly(given)
                self.assertEqual(run.mock_calls, [mock.call(*wanted)] if wanted else [])


    def test_commands_for_scripts(self):
        self.patch(os, "environ", {**os.environ, "TOOLKIT_FROM": self.dir})
        run = self.patch(main, "run_python_script", mock.Mock(return_value=3))
        for given in (["text", "a.pdf"], ["epub", "books", "--subfolders"], ["dark"]):
            with self.assertRaises(SystemExit) as stopped:
                main.open_directly(given)
            self.assertEqual(stopped.exception.code, 3)
            run.assert_called_with("pdf_commands.py", *given)

    def test_ctrl_c_is_left_to_the_tool(self):
        tool = self.patch(main.subprocess, "Popen", mock.MagicMock()).return_value.__enter__.return_value
        tool.wait.side_effect = [KeyboardInterrupt, 5]
        self.assertEqual(main.run_python_script("main.py"), 5)

    def test_answers_sent_in_advance_reach_the_tool(self):
        tool = "import sys; sys.path.insert(0, sys.argv[1]); import ui; print(ui.prompt('B'), ui.prompt('C', 'nothing'))"
        menu = ("import subprocess, sys; sys.path.insert(0, sys.argv[1]); import ui; print(ui.prompt('A'), flush=True); "
                "subprocess.run([sys.executable, '-c', sys.argv[2], sys.argv[1]])")
        done = subprocess.run([sys.executable, "-c", menu, os.path.dirname(main.__file__), tool],
                              input="one\nكتاب.pdf\n".encode(), capture_output=True, env={**os.environ, "PYTHONUTF8": "1"})
        self.assertEqual(done.stdout.decode().split("\n")[:2], ["  A: one", "  B:   C [nothing]: كتاب.pdf nothing"])


class Paths(Quiet):
    def test_typed_paths_start_where_the_toolkit_was_started(self):
        self.patch(os, "environ", {**os.environ, "TOOLKIT_FROM": self.dir})
        open(os.path.join(self.dir, "a b.pdf"), "w").close()
        for typed in ("a b.pdf", "'a b.pdf'", "a\\ b.pdf", "./a b.pdf", os.path.join(self.dir, "a b.pdf")):
            self.assertEqual(ui.typed_path(typed), os.path.join(self.dir, "a b.pdf"))
        self.assertEqual(ui.typed_path("~"), os.path.expanduser("~"))
        self.assertEqual(ui.typed_path(" "), "")


class History(Quiet):
    def setUp(self):
        super().setUp()
        self.patch(history, "FILE", os.path.join(self.dir, "history.json"))
        self.show = Title("Frieren", "series", year="2023", anilist={"id": 7}, episodes=[Episode(1), Episode(2), Episode(3)])
        self.source = sources.Source("YouTube — Frieren 1", "play", "https://example.com/1")

    def record(self, number, position, duration=1400.0):
        episode = self.show.episodes[number - 1]
        return history.record(self.show, episode, f"Frieren - Episode {number}", self.source, position, duration)

    def test_stopped_in_the_middle(self):
        self.assertFalse(self.record(1, 760))
        self.assertEqual(history.describe(history.latest()), "Frieren - Episode 1, at 12:40")
        self.assertIn("c) Continue", main.menu_text())
        self.assertIn("at 12:40", main.menu_text())
        self.show.name = "A very long name of a show that never ends"
        self.record(1, 760)
        self.assertIn("at 12:40", main.menu_text())
        self.assertEqual(len({len(line) for line in main.menu_text().split("\n")[:4]}), 1)

    def test_finished_goes_to_the_next_episode(self):
        self.assertTrue(self.record(1, 1390))
        self.assertEqual(history.describe(history.latest()), "Frieren, next: episode 2")
        self.record(2, 100)
        self.assertEqual(len(history.entries()), 1)
        self.assertEqual(history.watched(self.show), {"1:1"})
        self.record(3, 1400)
        self.assertIsNone(history.latest())  # the last one, so there is nothing to continue
        self.assertEqual(history.watched(self.show), {"1:1", "1:3"})

    def test_a_short_look_changes_nothing(self):
        self.record(1, 760)
        self.record(2, 5)
        self.assertEqual(history.latest()["episode"]["number"], 1)

    def test_damaged_file(self):
        with open(history.FILE, "w") as f:
            f.write("{not json")
        self.assertEqual(history.entries(), [])
        self.assertNotIn("Continue", main.menu_text())

    def resume(self, *stops):
        """Continue the latest entry. Returns what was played, as (episode, source, start)."""
        seen, stops = [], iter(stops)
        def play(source, subtitle_id, start, anime):
            seen.append((source.url, start))
            return next(stops)
        self.patch(watch, "play", play)
        self.patch(watch, "refresh_anime", lambda title: None)
        self.patch(watch, "pick_source", lambda title, episode, tools, download: sources.Source("new", "play", f"new{episode.number}"))
        self.patch(watch, "load_anime_details", lambda title: title.episodes.extend(self.show.episodes) or True)
        self.patch(watch, "ask_yes_no", lambda text, default: True)
        watch.resume(history.latest(), lambda title: [])
        return seen

    def test_resume_same_source_then_next_episode(self):
        self.record(1, 760)
        self.assertEqual(self.resume((1395, 1400), (500, 1400)), [("https://example.com/1", 755), ("new2", 0)])
        self.assertEqual(history.describe(history.latest()), "Frieren - Episode 2, at 8:20")

    def test_resume_with_a_dead_link_keeps_the_moment(self):
        self.record(1, 760)
        self.assertEqual(self.resume(None, (0, 0), (900, 1400)),
                         [("https://example.com/1", 755), ("new1", 755), ("new1", 755)])

    def test_episodes_played_in_ani_cli(self):
        tool = sources.Source("ani-cli", "tool")
        watch.remember_played(self.show, tool, [("1", 1390, 1400), ("2", 300, 1400), ("9", 5, 0)])
        self.assertEqual(history.describe(history.latest()), "Frieren - Episode 2, at 5:00")
        self.assertEqual(history.watched(self.show), {"1:1"})


class SkipSongs(Quiet):
    def setUp(self):
        super().setUp()
        self.patch(os, "environ", dict(os.environ))
        self.patch(settings, "FILE", os.path.join(self.dir, "settings.json"))
        self.popen = self.patch(skip_songs.subprocess, "Popen", mock.Mock())

    def test_times_are_saved_for_the_player(self):
        song = lambda kind, first, last: {"skipType": kind, "interval": {"startTime": first, "endTime": last}, "episodeLength": 1420}
        self.patch(arabic_subs, "fetch_json", lambda url: {"results": [song("op", 60, 150.5), song("recap", 0, 9), song("ed", 9, 3)]})
        skip_songs.find(5, 2)
        skip_songs.arguments("mpv", 5, 2)
        with open(os.environ["TOOLKIT_SKIP"]) as f:
            self.assertEqual(f.read(), "op 60 150.5 1420\n")
        self.popen.assert_not_called()  # known already
        self.patch(arabic_subs, "fetch_json", lambda url: None)
        skip_songs.find(5, 3)
        self.assertFalse(os.path.exists(skip_songs._file(5, 3)))

    def test_who_gets_the_script(self):
        self.assertEqual(skip_songs.arguments("vlc", 5, 2), [])
        self.assertEqual(skip_songs.arguments("mpv", 0, 2), [])  # not an anime
        self.assertEqual(skip_songs.arguments("iina", 5, 2), [f"--mpv-script={skip_songs.SCRIPT}"])
        self.assertEqual(self.popen.call_count, 1)
        self.assertEqual(os.environ["TOOLKIT_SKIP_HOW"], "auto")
        skip_songs.arguments("mpv", 5, 1)
        self.assertEqual(os.environ["TOOLKIT_SKIP_HOW"], "key")  # the first episode is never cut without asking
        self.assertEqual([(skip_songs.change(), skip_songs.how())[1] for _ in range(3)], ["key", "off", "auto"])
        settings.put("skip_songs", "off")
        self.assertEqual(skip_songs.arguments("mpv", 5, 2), [])


class Following(Quiet):
    def setUp(self):
        super().setUp()
        self.patch(history, "FILE", os.path.join(self.dir, "history.json"))
        self.aired, self.reachable = 3, True
        self.links = {"ara": ["x"], "eng": []}
        self.patch(following, "refresh_anime", lambda title: None)
        self.patch(following, "load_anime_details", self.load)
        self.patch(following, "load_details", self.load)
        self.patch(following, "subtitle_links", lambda subtitle_id, ask_again: self.links)
        self.show = Title("Frieren", "series", anilist={"id": 7})
        self.load(self.show)

    def load(self, title):
        # the season of the newest episode isn't known yet, as it often is
        title.episodes = [Episode(n, f"id{n}", season=2 if n < self.aired else 1) for n in range(1, self.aired + 1)] if self.reachable else []
        return bool(title.episodes)

    def news(self):
        following.check(everything=True)
        return following.describe(following.entries()[0])

    def test_new_episodes(self):
        following.follow(self.show)
        following.follow(self.show)
        self.assertEqual(len(following.entries()), 1)
        self.assertEqual(self.news(), "nothing new")
        self.aired = 4
        self.assertEqual(self.news(), "episode 4 is new, Arabic subtitles ready")
        self.assertIn("l) My list", main.menu_text())
        self.assertIn("Frieren: episode 4 is new", main.menu_text())
        self.aired, self.links = 6, {"ara": [], "eng": ["x"]}
        self.assertEqual(self.news(), "3 new episodes (4–6), Arabic by translation")
        self.load(self.show)
        history.record(self.show, self.show.episodes[4], "Frieren - Episode 5", sources.Source("a", "play"), 99, 100)
        self.assertEqual(following.describe(following.entries()[0]), "episode 6 is new, Arabic by translation")
        following.seen(self.show)
        self.assertEqual(self.news(), "nothing new")
        following.unfollow(self.show)
        self.assertEqual(following.entries(), [])

    def test_before_the_first_episode(self):
        show = Title("New", "series", anilist={"id": 8, "status": "NOT_YET_RELEASED"})
        self.reachable = False
        following.follow(show)
        self.assertEqual(self.news(), "not out yet")
        self.assertGreater(following.entries()[0]["checked"], following.time.time() - 60)
        self.aired, self.reachable = 1, True
        self.assertEqual(self.news(), "episode 1 is new, Arabic subtitles ready")

    def test_without_a_connection_it_asks_again_soon(self):
        following.follow(self.show)
        self.reachable = False
        self.assertEqual(self.news(), "nothing new")
        waits = following.entries()[0]["checked"] + following.CHECK_EVERY - following.time.time()
        self.assertTrue(500 < waits <= following.AFTER_FAILING, waits)

    def test_background_check_only_when_it_is_time(self):
        popen = self.patch(following.subprocess, "Popen", mock.Mock())
        following.check_in_background()
        following.follow(self.show)
        following.check_in_background()
        popen.assert_not_called()
        self.patch(following, "CHECK_EVERY", -1)
        popen.return_value.wait.side_effect = following.subprocess.TimeoutExpired("x", 1)
        following.check_in_background()
        popen.assert_called_once()

    def test_menu_stays_in_line(self):
        for name in ("A", "A very long name of a show that never seems to end"):
            self.aired = 3
            following.follow(Title(name, "series", imdb_id=f"tt{len(name)}", episodes=[Episode(3, season=2)]))
            self.aired = 5
            following.check(everything=True)
            self.assertEqual(len({len(line) for line in main.menu_text().split("\n")[:4]}), 1)
            self.assertLessEqual(max(map(len, main.menu_text().split("\n"))), len(main.menu_text().split("\n")[0]) + 2)

    def test_days(self):
        now = following.datetime.now().replace(hour=12, minute=30, second=5)
        day = 86400
        self.assertEqual(following._day(now.timestamp()), "today at 12:30")
        self.assertEqual(following._day(now.timestamp() + day), "tomorrow at 12:30")
        self.assertRegex(following._day(now.timestamp() + 5 * day), r"^on \w+ \d\d \w+$")

    def test_the_action_menu_changes_the_list_and_the_songs(self):
        self.patch(settings, "FILE", os.path.join(self.dir, "settings.json"))
        self.patch(builtins, "input", mock.Mock(side_effect=["5", "6", "1"]))
        self.assertEqual(picker.pick_action(self.show), "watch")
        self.assertTrue(following.is_followed(self.show))
        self.assertEqual(skip_songs.how(), "key")
        self.assertIn("Remove it from my list", self.out.getvalue())

    def test_watching_from_the_list(self):
        following.follow(self.show)
        self.aired = 5
        following.check(everything=True)
        self.patch(my_list, "refresh_anime", lambda title: None)
        self.patch(my_list, "load_anime_details", self.load)
        seen = self.patch(my_list.watch, "watch", mock.Mock())
        self.patch(builtins, "input", mock.Mock(side_effect=["1", "1", "1", "3", "1", "3", "q", "1", "2", "q"]))
        my_list.main()  # watch the new one; seen; look and go back; remove
        self.assertEqual([call.args[1].number for call in seen.mock_calls], [4])
        self.assertEqual(following.entries(), [])


class SameTitle(Quiet):
    def test_a_series_that_ended_since_is_the_same(self):
        entry = {"title": {"name": "A", "kind": "series", "year": "2020–", "imdb_id": "tt1", "anilist": None}}
        self.assertTrue(history.same(entry, Title("A", "series", year="2020–2026", imdb_id="tt1")))
        self.assertFalse(history.same(entry, Title("A", "series", year="2020–", imdb_id="tt1", anilist={"id": 3})))


class CheckUp(Quiet):
    def checks(self, **results):
        self.patch(check_up, "CHECKS", {name: lambda result=result: result for name, result in results.items()})

    def test_everything_works(self):
        self.checks(One=check_up.Result(True, "fine"), Two=check_up.Result(None, "not needed"))
        check_up.main()
        self.assertIn("✓ One   fine", self.out.getvalue())
        self.assertIn("Everything works", self.out.getvalue())

    def test_offers_to_fix(self):
        fix = mock.Mock()
        self.checks(One=check_up.Result(False, "broken", "Update it.", fix), Two=check_up.Result(False, "offline", "Try later."))
        asked = self.patch(check_up, "ask_yes_no", mock.Mock(return_value=True))
        check_up.main()
        fix.assert_called_once()
        asked.assert_called_once_with("One: Update it now?", "y")
        self.assertIn("2 of 2 need attention", self.out.getvalue())

    def test_a_broken_check_is_reported(self):
        self.assertIs(check_up.safely(lambda: 1 / 0).ok, False)

    def test_blue_picture(self):
        self.patch(check_up, "find_player", lambda names: ("mpv", "mpv"))
        self.patch(check_up, "_run", lambda *args: mock.Mock(stdout="Warning: x\nmpv v0.40.0 Copyright"))
        for own, clean, wanted in (([], [], "✓ mpv v0.40.0"), (["e"], [], "mpv.conf"), (["e"], ["e"], "Update"), (None, None, "Update")):
            with self.subTest(wanted):
                self.patch(check_up, "_picture_errors", lambda path, *options: clean if "--no-config" in options else own)
                result = check_up.player()
                self.assertIn(wanted, f"{'✓' if result.ok else '✗'} {result.text} {result.advice}")

    def test_old_and_silent_programs(self):
        self.patch(check_up.anime, "check_ani_cli", lambda: "ani-cli")
        for versions, stdout, ok, text in ((((4, 1), (5, 2)), "", False, "4.1 is old, the newest is 5.2"), (((5, 2), (5, 2)), "https://x", True, "finds"),
                                           (((5, 2), ()), "", False, "finds nothing")):
            self.patch(check_up.anime, "versions", lambda path: versions)
            self.patch(check_up, "_run", lambda *args, **options: mock.Mock(stdout=stdout))
            self.assertEqual(check_up.ani_cli().ok, ok)
            self.assertIn(text, check_up.ani_cli().text)


class SelfUpdate(Quiet):
    def test_only_a_newer_version_restarts(self):
        """The part of run.sh that updates the toolkit, with a copy of git that only pretends."""
        with open(os.path.join(os.path.dirname(main.__file__), "run.sh")) as f:
            part = re.search(r"^update_toolkit\(\) \{.*?^\}", f.read(), re.M | re.S)[0]
        os.mkdir(os.path.join(self.dir, ".git"))
        fake = """git() { case "$*" in *upstream*) return $UPSTREAM ;; "rev-parse HEAD") cat version ;; pull*) $PULL ;; *log*) echo "    • news" ;; esac; }
                  exec() { echo "again: $*"; }"""
        for upstream, pull, wanted in (("1", "true", "can't update itself"), ("0", "false", "stays as it is"), ("0", "true", "already the newest"),
                                       ("0", "cp newer version", "again: bash /x/run.sh --update a b.pdf")):
            for name, text in (("version", "old"), ("newer", "new")):
                with open(os.path.join(self.dir, name), "w") as f:
                    f.write(text)
            done = subprocess.run(["bash", "-ec", f"{fake}\n{part}\nupdate_toolkit 'a b.pdf'"], cwd=self.dir, capture_output=True, text=True,
                                  env={**os.environ, "UPSTREAM": upstream, "PULL": pull, "SCRIPT_DIR": "/x", "TOOLKIT_FROM": "."})
            self.assertIn(wanted, done.stdout, done.stderr)


class Settings(Quiet):
    def test_saving_one_keeps_the_others(self):
        self.patch(settings, "FILE", os.path.join(self.dir, "new", "settings.json"))
        settings.put("dark_style", "2")
        settings.put("country", "MA")
        self.assertEqual((settings.get("dark_style"), settings.get("country"), settings.get("other", "x")), ("2", "MA", "x"))


class Download(Quiet):
    def test_damaged_file_is_refused(self):
        source, target = os.path.join(self.dir, "a"), os.path.join(self.dir, "new", "b")
        with open(source, "wb") as f:
            f.write(b"data")
        with self.assertRaises(ValueError):
            downloads.download("file://" + source, target, "0" * 64, "Downloading")
        self.assertEqual(os.listdir(os.path.dirname(target)), [])
        downloads.download("file://" + source, target, hashlib.sha256(b"data").hexdigest(), "Downloading")
        self.assertEqual(os.listdir(os.path.dirname(target)), ["b"])


class PictureMenu(Quiet):
    PICTURES = [picture_menu.Picture(k, n, "", b"\x89PNG" + k.encode()) for k, n in (("1", "Gray"), ("2", "Warm"))]

    def choose(self, on_open=lambda url: None, typed="", last=""):
        """Run the menu with a fake browser, and a terminal where `typed` is already entered."""
        terminal, keyboard = os.openpty()
        os.write(terminal, typed.encode())
        stdin = os.fdopen(keyboard)
        self.addCleanup(os.close, terminal)
        self.addCleanup(stdin.close)
        self.patch(sys, "stdin", stdin)
        self.patch(picture_menu, "_open_browser", lambda url: on_open(url) or True)
        return picture_menu.choose("Pick <one>", "book & co.pdf", self.PICTURES, last)

    def test_click(self):
        seen = {}

        def browser(url):
            get = lambda address, data=None: urllib.request.urlopen(address, data, timeout=5).read()
            seen["page"], seen["picture"] = get(url).decode(), get(url + "0/2.png")
            with self.assertRaises(urllib.error.HTTPError) as error:
                get(url.rsplit("/", 2)[0] + "/guess/0/2", b"")
            error.exception.close()
            self.assertIn("Pick", get(url + "0/9", b"").decode())  # an unknown picture just shows the page again
            seen["done"] = get(url + "0/2", b"").decode()

        self.assertEqual(self.choose(browser), "2")
        self.assertIn("Pick &lt;one&gt;", seen["page"])
        self.assertIn("book &amp; co.pdf", seen["page"])
        self.assertEqual(seen["picture"], b"\x89PNG2")
        self.assertIn("Warm it is", seen["done"])
        self.assertNotIn("last used", seen["page"])  # nothing was used before

    def test_typing_works_too(self):
        self.assertEqual(self.choose(typed="7\n2\n"), "2")
        self.assertEqual(self.choose(typed="\n"), "1")
        self.assertEqual(self.choose(typed="\n", last="2"), "2")

    def test_several_questions_in_one_tab(self):
        pages, threads = [], []

        def browser(url):
            def click_through():
                for step, key in enumerate("212"):
                    if step == 1:  # an old page can't answer the new question
                        pages.append(urllib.request.urlopen(url + "0/1", b"", timeout=5).read().decode())
                    pages.append(urllib.request.urlopen(f"{url}{step}/{key}", b"", timeout=5).read().decode())
            threads.append(threading.Thread(target=click_through))
            threads[0].start()

        def pictures(chosen):
            asked.append(list(chosen))
            return self.PICTURES

        asked, picked = [], []
        steps = [picture_menu.Step(f"Question {i}", "", pictures, picked.append) for i in range(3)]
        self.patch(picture_menu, "choose_steps", mock.Mock(wraps=picture_menu.choose_steps))
        self.patch(picture_menu, "choose", lambda *args: picture_menu.choose_steps(steps))
        self.assertEqual(self.choose(browser), ["2", "1", "2"])
        threads[0].join(5)
        self.assertEqual((asked, picked), ([[], ["2"], ["2", "1"]], ["2", "1", "2"]))
        for page, text in zip(pages, ("Question 1", "Question 1", "Question 2", "Warm it is"), strict=True):
            self.assertIn(text, page)


class SubtitleLook(Quiet):
    def setUp(self):
        super().setUp()
        self.patch(settings, "FILE", os.path.join(self.dir, "settings.json"))

    def test_nothing_chosen_changes_nothing(self):
        self.assertEqual(subtitle_look.arguments("vlc", "vlc"), [])

    def test_every_player_gets_it(self):
        subtitle_look.save({"size": "3", "font": "Tahoma", "background": "3"})
        self.patch(subtitle_look, "known", lambda path, options: options)
        self.assertIn("--sub-font=Tahoma", subtitle_look.arguments("mpv", "mpv"))
        self.assertIn("--mpv-sub-font=Tahoma", subtitle_look.arguments("iina", "iina"))
        self.assertIn("--freetype-background-opacity=255", subtitle_look.arguments("vlc", "vlc"))
        subtitle_look.save(None)
        self.assertEqual(subtitle_look.arguments("mpv", "mpv"), [])

    def test_options_an_old_mpv_does_not_know_are_left_out(self):
        self.patch(subtitle_look.subprocess, "run", lambda *a, **k: mock.Mock(stdout=" --sub-font-size   Float\n --sub-font  String\n"))
        self.assertEqual(subtitle_look.known("old mpv", ["--sub-font=A", "--sub-border-style=background-box"]), ["--sub-font=A"])


if __name__ == "__main__":
    unittest.main()
