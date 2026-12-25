from pathlib import Path

from tests.fixtures.step_waveforms import INITIAL, REF, STANDARD_HEADER, STANDARD_NAME, generate


def test_generated_captures_are_reproducible(captures):
    generated_again = Path("second-generation")
    generated_again.mkdir()
    other = generate(generated_again)
    assert captures.keys() == other.keys()
    assert all(path.read_bytes() == other[key].read_bytes() for key, path in captures.items())
    path = captures["standard"]
    lines = path.read_text(encoding="ascii").splitlines()
    assert path.name == STANDARD_NAME
    assert lines[0] == STANDARD_HEADER
    assert len(lines) == 2001
    assert list(map(float, lines[1:1001])) == [REF] * 1000
    feedback = list(map(float, lines[1001:]))
    assert feedback[0] == INITIAL and feedback[-1] == REF
    assert feedback == sorted(feedback)
