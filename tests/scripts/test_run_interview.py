"""The terminal interview runs end to end with scripted answers."""

from __future__ import annotations

from src.scripts.run_interview import main


def test_demo_interview_runs_and_changes_level(capsys) -> None:
    assert main(["--demo", "--level", "MID", "--questions", "6"]) == 0

    out = capsys.readouterr().out
    assert out.count("Q: ") == 6
    assert ">>> level MID -> SENIOR" in out
    assert ">>> level SENIOR -> MID" in out
    assert "Final level: MID" in out


def test_graph_runner_cli_runs_the_same_interview(capsys) -> None:
    from src.scripts.run_interview_graph import main as graph_main

    assert graph_main(["--demo", "--level", "MID", "--questions", "6"]) == 0
    out = capsys.readouterr().out
    assert out.count("Q: ") == 6
    assert ">>> level MID -> SENIOR" in out and ">>> level SENIOR -> MID" in out


def test_graph_can_be_drawn(capsys) -> None:
    from src.scripts.run_interview_graph import main as graph_main

    assert graph_main(["--draw"]) == 0
    out = capsys.readouterr().out
    assert "ask_candidate" in out and "update_level" in out
