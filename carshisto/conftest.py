import sys
from pathlib import Path

# Make the project root importable so `import iaai` works regardless of the
# directory pytest is invoked from.
ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def pytest_configure(config):
    # Registered here as well as in pytest.ini so the marker resolves even when
    # a different ini file is picked up.
    config.addinivalue_line(
        "markers",
        "integration: marks tests that hit the live network / real IAAI login",
    )
