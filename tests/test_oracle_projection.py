"""Include the separately importable Oracle component in Fedora offline checks."""
from pathlib import Path
import subprocess
import sys
import unittest


class OracleProjectionTests(unittest.TestCase):
    def test_isolated_oracle_projection_offline_suite(self):
        component = Path(__file__).resolve().parents[1] / "components" / "oracle_projection"
        result = subprocess.run(
            [sys.executable, "-I", "-S", "-B", "-m", "unittest", "discover", "-s", str(component)],
            capture_output=True, text=True, timeout=30, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
