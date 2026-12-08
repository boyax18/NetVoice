import contextlib
import io
import unittest

from server.main import main


class MainTests(unittest.TestCase):
    def test_main_reports_foundation_readiness(self) -> None:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            result = main()

        self.assertEqual(result, 0)
        self.assertIn("NetVoice server foundation ready", output.getvalue())


if __name__ == "__main__":
    unittest.main()
