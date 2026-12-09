import contextlib
import io
import unittest

import support  # noqa: F401

from server.main import build_config, parse_args


class MainTests(unittest.TestCase):
    def test_defaults(self) -> None:
        config = build_config(parse_args([]))
        self.assertEqual((config.host, config.tcp_port, config.udp_port), ("0.0.0.0", 5000, 5001))
        self.assertEqual(config.hub.groups, ("General", "Staff", "Trainees"))
        self.assertEqual(config.hub.floor_scope, "session")
        self.assertEqual(config.hub.max_talk_ms, 60000)

    def test_options(self) -> None:
        config = build_config(parse_args(["--groups", " A , B ", "--floor", "global", "--max-talk-seconds", "30"]))
        self.assertEqual(config.hub.groups, ("A", "B"))
        self.assertEqual(config.hub.floor_scope, "global")
        self.assertEqual(config.hub.max_talk_ms, 30000)

    def test_invalid_options_rejected(self) -> None:
        for argv in (["--groups", " , "], ["--groups", "A,a"], ["--max-talk-seconds", "1"], ["--floor", "x"]):
            with self.subTest(argv):
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    parse_args(argv)


if __name__ == "__main__":
    unittest.main()
