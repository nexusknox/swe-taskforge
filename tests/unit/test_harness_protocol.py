import base64
import io
import json

from taskforge.runners.base import MARKER, BoundedReader, parse_harness_output


def line(**overrides):
    payload = {
        "harness_version": 1,
        "pytest_exit_code": 0,
        "timed_out": False,
        "duration_seconds": 1.0,
        "junit_xml": "<testsuites/>",
        "junit_too_large": False,
        "output_tail": "",
        "output_truncated": False,
    }
    payload.update(overrides)
    return MARKER + base64.b64encode(json.dumps(payload).encode()).decode()


def test_last_marker_wins_over_forged_earlier_lines():
    forged = line(pytest_exit_code=0, junit_xml="<forged/>")
    real = line(pytest_exit_code=1, junit_xml="<real/>")
    out = f"noise\n{forged}\nmore noise\n{real}\n"
    parsed = parse_harness_output(out)
    assert parsed.pytest_exit_code == 1 and parsed.junit_xml == "<real/>"


def test_garbage_marker_returns_none():
    assert parse_harness_output(MARKER + "!!!not-base64") is None
    assert parse_harness_output(MARKER + base64.b64encode(b'{"x": 1}').decode()) is None
    assert parse_harness_output("no marker at all") is None


def test_bounded_reader_caps_memory():
    data = b"x" * 5_000_000 + b"\n" + line().encode() + b"\n"
    reader = BoundedReader(io.BytesIO(data), cap=100_000)
    out = reader.result()
    assert len(out) <= 100_000
    assert reader.total_bytes == len(data)
    assert parse_harness_output(out) is not None  # the result line survives truncation
