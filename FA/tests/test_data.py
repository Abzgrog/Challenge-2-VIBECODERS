from __future__ import annotations

import json
import unittest
from datetime import timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from dr_house.data import Incident, parse_events, probability, read_config, read_csv_files, timestamp


DEMO = Path(__file__).resolve().parents[1] / "demo"


class CsvReadingTest(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.root = Path(self.folder.name)

    def tearDown(self):
        self.folder.cleanup()

    def write(self, name: str, text: str, encoding: str = "utf-8") -> Path:
        path = self.root / name
        path.write_bytes(text.encode(encoding))
        return path

    def assertError(self, pattern: str, paths: list[Path]):
        with self.assertRaisesRegex(ValueError, pattern):
            parse_events(read_csv_files(paths))

    def test_demo_files_still_parse(self):
        rows = read_csv_files([DEMO / "operations.csv", DEMO / "materials.csv", DEMO / "drive-history.csv"])
        self.assertGreater(len(parse_events(rows)), 50)
        json.dumps(rows)  # rows go straight to the web UI

    def test_excel_semicolon_export(self):
        path = self.write("excel.csv", "﻿ ID ; at ;Kind;source;reliability;line;value;;\r\n"
                                       "q1;2026-11-23T08:00:00+01:00;quality;mes;0,9; L3 ;4,5;;\r\n"
                                       ";;;;;;;;\r\n\r\n"
                                       "q2;2026-11-23T09:00:00Z;quality;mes;;L3;12;;\r\n")
        rows = read_csv_files([path])
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["value"], "4.5")
        events = parse_events(rows)
        self.assertEqual(events[0].id, "q1")
        self.assertEqual(events[0].at.tzinfo, timezone.utc)
        self.assertEqual(events[0].at.hour, 7)
        self.assertEqual(events[0].reliability, 0.9)
        self.assertEqual(events[0].fields, {"line": "L3", "value": 4.5})
        self.assertEqual(events[1].reliability, 1)

    def test_tab_delimiter_and_windows_1250(self):
        path = self.write("tab.csv", "id\tat\tkind\tsource\tzone\nh1\t2026-11-23T07:15:00Z\tambient\tbudova\tSklad Žilina\n",
                          encoding="cp1250")
        self.assertEqual(parse_events(read_csv_files([path]))[0].fields["zone"], "Sklad Žilina")

    def test_comma_delimited_files_keep_quoted_commas(self):
        path = self.write("c.csv", 'id,at,kind,source,note\nn1,2026-11-23T07:15:00Z,note,log,"1,5"\n')
        self.assertEqual(read_csv_files([path])[0]["note"], "1,5")

    def test_excel_booleans_and_percent_reliability(self):
        path = self.write("b.csv", "id;at;kind;source;reliability;complete\ns1;2026-11-23T08:52:00Z;setup_check;log;95 %;TRUE\n")
        event = parse_events(read_csv_files([path]))[0]
        self.assertEqual(event.reliability, 0.95)
        self.assertIs(event.fields["complete"], True)

    def test_errors_name_file_and_row(self):
        bad = self.write("bad.csv", "id,at,kind,source\nok,2026-11-23T08:00:00Z,a,b\nx,23.11.2026 08:00,a,b\n")
        self.assertError(r"bad\.csv: row 3: event x: Unreadable timestamp '23\.11\.2026 08:00'", [bad])
        naive = self.write("naive.csv", "id,at,kind,source\nx,2026-11-23 08:00,a,b\n")
        self.assertError(r"naive\.csv: row 2: .*no time zone", [naive])
        reliability = self.write("rel.csv", "id,at,kind,source,reliability\nx,2026-11-23T08:00:00Z,a,b,95\n")
        self.assertError(r"rel\.csv: row 2: event x: reliability must be between 0 and 1, got '95' \(percentages", [reliability])
        text = self.write("text.csv", "id,at,kind,source,reliability\nx,2026-11-23T08:00:00Z,a,b,high\n")
        self.assertError(r"text\.csv: row 2: .*number between 0 and 1", [text])
        missing = self.write("missing.csv", "id,at,kind,source\nx,2026-11-23T08:00:00Z,,b\n")
        self.assertError(r"missing\.csv: row 2: event x is missing kind", [missing])
        width = self.write("width.csv", "id,at,kind,source\nx,2026-11-23T08:00:00Z,a\n")
        self.assertError(r"width\.csv: row 2: expected 4 fields like the header, got 3", [width])
        orphan = self.write("orphan.csv", "id,at,kind,source,\nx,2026-11-23T08:00:00Z,a,b,oops\n")
        self.assertError(r"orphan\.csv: row 2: value 'oops' is in a column without a header", [orphan])
        counts = self.write("counts.csv", "id,at,kind,source,produced,scrap\nq,2026-11-23T08:00:00Z,quality,mes,10,11\n")
        self.assertError(r"counts\.csv: row 2: event q: invalid produced/scrap", [counts])

    def test_header_problems(self):
        self.assertError(r"cols\.csv: row 1: missing column\(s\) source", [self.write("cols.csv", "id,at,kind\n")])
        self.assertError(r"dup\.csv: row 1: duplicate column\(s\) line", [self.write("dup.csv", "id,at,kind,source,line,line\n")])
        self.assertError(r"empty\.csv: row 1: file is empty", [self.write("empty.csv", "\n\n")])

    def test_duplicate_ids_across_files(self):
        first = self.write("a.csv", "id,at,kind,source\ne1,2026-11-23T08:00:00Z,a,b\n")
        second = self.write("b.csv", "id;at;kind;source\n\ne1;2026-11-23T09:00:00Z;a;b\n")
        with self.assertRaisesRegex(ValueError, r"b\.csv: row 3: duplicate event id 'e1' \(first seen at .*a\.csv: row 2\)"):
            read_csv_files([first, second])

    def test_duplicate_ids_across_separate_reads(self):
        # The web workspace reads each upload separately, then parses all rows together.
        rows = read_csv_files([self.write("a.csv", "id,at,kind,source\ne1,2026-11-23T08:00:00Z,a,b\n")])
        rows += read_csv_files([self.write("b.csv", "id,at,kind,source\ne1,2026-11-23T09:00:00Z,a,b\n")])
        with self.assertRaisesRegex(ValueError, r"b\.csv: row 2: duplicate event id 'e1' \(first seen at .*a\.csv: row 2\)"):
            parse_events(rows)

    def test_error_prefix_is_the_path(self):
        # local_workspace swaps the temporary path for the uploaded file name using partition(": ").
        path = self.write("p.csv", "id,at,kind,source\nx,nope,a,b\n")
        with self.assertRaises(ValueError) as caught:
            parse_events(read_csv_files([path]))
        self.assertTrue(str(caught.exception).startswith(f"{path}: row 2: "))


class JsonEventsTest(unittest.TestCase):
    def test_plain_dicts_from_the_api(self):
        events = parse_events([{"id": "b", "at": "2026-11-23T08:00:00Z", "kind": "k", "source": "s", "value": 3},
                               {"id": "a", "at": "2026-11-23T08:00:00Z", "kind": "k", "source": "s", "reliability": 0.5}])
        self.assertEqual([event.id for event in events], ["a", "b"])
        self.assertEqual(events[1].fields["value"], 3)

    def test_plain_dict_errors_use_position(self):
        rows = [{"id": "a", "at": "2026-11-23T08:00:00Z", "kind": "k", "source": "s"},
                {"id": "a", "at": "2026-11-23T08:00:00Z", "kind": "k", "source": "s"}]
        with self.assertRaisesRegex(ValueError, r"event #2: duplicate event id 'a' \(first seen at event #1\)"):
            parse_events(rows)
        with self.assertRaisesRegex(ValueError, r"event #1: event must be an object"):
            parse_events(["x"])


class ScalarsTest(unittest.TestCase):
    def test_timestamp(self):
        self.assertEqual(timestamp(" 2026-11-23T09:00:00+01:00 ").hour, 8)
        self.assertEqual(timestamp("2026-11-23T08:00:00.000z").hour, 8)
        for value in ("", None, "tomorrow", "2026-11-23T08:00:00"):
            with self.assertRaises(ValueError):
                timestamp(value)

    def test_probability(self):
        self.assertEqual(probability("0,75", "r"), 0.75)
        self.assertEqual(probability("80%", "r"), 0.8)
        for value in (-0.1, 1.5, "nan", "inf", True, None):
            with self.assertRaisesRegex(ValueError, "^r must"):
                probability(value, "r")

    def test_incident(self):
        incident = Incident.from_dict({"at": "2026-11-23T10:00:00+01:00", "line": " L3 ",
                                       "symptoms": {"high_scrap": "2,5"}, "starting_hypothesis": " "})
        self.assertEqual(incident.line, "L3")
        self.assertEqual(incident.symptoms, {"high_scrap": 2.5})
        self.assertEqual(incident.fields["local_hour"], 10)
        self.assertIsNone(incident.starting_hypothesis)
        with self.assertRaisesRegex(ValueError, "Incident at: .*no time zone"):
            Incident.from_dict({"at": "2026-11-23T10:00:00", "line": "L3", "symptoms": ["high_scrap"]})
        with self.assertRaisesRegex(ValueError, "Incident at: Timestamp is missing"):
            Incident.from_dict({"line": "L3", "symptoms": ["high_scrap"]})
        with self.assertRaisesRegex(ValueError, "positive weight"):
            Incident.from_dict({"at": "2026-11-23T10:00:00Z", "line": "L3", "symptoms": {}})


class ConfigTest(unittest.TestCase):
    def test_invalid_json_names_file_and_position(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "incident.json"
            path.write_text('{\n  "at": "2026-11-23T10:00:00Z",\n}\n', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, r"incident\.json: invalid JSON at line [23]"):
                read_config(path)
            path.write_text("[1, 2]", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "expected an object"):
                read_config(path)
            path.write_bytes(b'\xef\xbb\xbf{"a": 1}')
            self.assertEqual(read_config(path), {"a": 1})


if __name__ == "__main__":
    unittest.main()
