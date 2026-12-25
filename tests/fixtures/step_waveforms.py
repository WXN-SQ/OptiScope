"""Deterministic synthetic TI CCS captures; no lab data or external inputs."""

from pathlib import Path

STANDARD_NAME = "Kp~0.5_Ki~0.1_Kd~0.08.dat"
STANDARD_HEADER = "1651 9 4030d84 0 7d0 5"
REF = 46286.0
INITIAL = 39112.0
AMPLITUDE = REF - INITIAL


def write_capture(
    path: Path,
    ref: list[float],
    fdk: list[float],
    *,
    header: str | None = None,
    fdk_first: bool = False,
) -> Path:
    trace = [*fdk, *ref] if fdk_first else [*ref, *fdk]
    lines = [] if header is None else [header]
    lines.extend(str(value) for value in trace)
    path.write_text("\n".join(lines) + "\n", encoding="ascii", newline="\n")
    return path


def generate(directory: Path) -> dict[str, Path]:
    # After the ramp reaches 85%, the next sample lands exactly at ref. This
    # makes the final band entry unambiguous without assuming a band denominator.
    ramp = [INITIAL + AMPLITUDE * i / 80 if i <= 68 else REF for i in range(1000)]
    # Deterministic alternating noise during the tail (zero mean), 43-unit
    # steady-state error, and a single peak 300 units above the reference.
    noisy = ramp[:101] + [REF + 300] + [
        REF - 43 + (3 if i % 2 == 0 else -3) for i in range(102, 1000)
    ]
    captures = {
        "standard": write_capture(
            directory / STANDARD_NAME, [REF] * 1000, ramp, header=STANDARD_HEADER
        ),
        "same_ref": write_capture(
            directory / "Kp~0.6_Ki~0.1_Kd~0.08.dat", [REF] * 1000, noisy,
            header=STANDARD_HEADER,
        ),
        "other_ref": write_capture(
            directory / "other-ref.dat", [REF + 100] * 1000,
            [value + 100 for value in ramp], header=STANDARD_HEADER,
        ),
        "fdk_first": write_capture(
            directory / "fdk-first.dat", [5.0, 5.0], [1.0, 5.0],
            header="1651 9 4030d84 0 4 5", fdk_first=True,
        ),
        "custom_x": write_capture(
            directory / "custom-x.dat", [5.0, 5.0], [1.0, 5.0, 901.0, 902.0],
            header="1651 9 4030d84 0 6 5",
        ),
        "negative": write_capture(
            directory / "negative.dat", [2.0] * 10,
            [12.0, 10.0, 6.0, 1.0, 2.0, 2.0, 2.0, 2.0, 2.0, 2.0],
            header="1651 9 4030d84 0 14 5",
        ),
        "zero": write_capture(
            directory / "zero.dat", [5.0] * 10, [5.0] * 10,
            header="1651 9 4030d84 0 14 5",
        ),
        "header_mismatch": write_capture(
            directory / "header-mismatch.dat", [5.0, 5.0], [1.0, 5.0],
            header="1651 9 4030d84 0 a 5",
        ),
        "headerless": write_capture(
            directory / "headerless.dat", [5.0, 5.0], [1.0, 5.0]
        ),
    }
    for key, contents in {
        "empty": "",
        "header_only": STANDARD_HEADER + "\n",
        "odd": "header\n1\n2\n3\n",
        "nonnumeric": "header\n1\nnot-a-number\n",
        "nan": "header\n1\nNaN\n",
        "inf": "header\n1\ninf\n",
        "insufficient": "header\n5\n1\n",
    }.items():
        path = directory / f"{key}.dat"
        path.write_text(contents, encoding="ascii", newline="\n")
        captures[key] = path
    return captures
