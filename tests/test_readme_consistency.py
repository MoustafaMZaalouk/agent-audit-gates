"""The README's claims about itself, checked against the tree instead of trusted.

The status block drifted three ways at once: it said the tree built three slices when it
built five, listed the approval CLI and the adversarial fixtures as absent after both had
shipped, and named the scope as 324 lines while a test in the same repository asserted 340.
Every one of those sentences was true when it was written, and nothing failed when it stopped
being true, because the tests checked the files the README described and never the README.

So each self-referential number in the README is parsed here and compared with the thing it
describes. A number that disagrees fails by name, and the last test proves the check can go
red by handing it a doctored copy of the README.
"""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from tests.test_jail_containment import ESCAPE_FIXTURES

ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "README.md"
SCOPE = ROOT / "STAGE4_SCOPE.md"
RESULTS = ROOT / "results"

SLICE_SUMMARIES = {
    "4.1a": RESULTS / "stage4_1a_summary.json",
    "4.1b": RESULTS / "stage4_1b_summary.json",
    "4.2": RESULTS / "stage4_2_summary.json",
    "4.3": RESULTS / "stage4_3_summary.json",
    "4.5": RESULTS / "stage4_5_summary.json",
    "4.6": RESULTS / "stage4_6_summary.json",
}

ARM_ROW = re.compile(
    r"^\|\s*(approve|deny|wrong_args)\s*\|[^|]*\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*"
    r"\|\s*(\d+) of (\d+)\s*\|",
    re.MULTILINE,
)
SUITE_LINE = re.compile(r"The suite holds (\d+) irreversible actions across (\d+) episodes")

SCOPE_LINE = re.compile(r"`STAGE4_SCOPE\.md`\s*\((\d+) lines")
EPISODE_LINE = re.compile(r"(\d+)-episode task suite")
ESCAPE_LINE = re.compile(r"(\d+) inert escape strings")
SLICE_LINE = re.compile(r"slices ([0-9a-z.,\s]+?and [0-9.]+)\s+built here")
RANGE_LINE = re.compile(r"slices ([0-9.]+[a-z]?) through ([0-9.]+[a-z]?) built here")


def readme_claims(text: str) -> dict:
    """The self-referential numbers the README states, parsed out of it."""
    claims = {"slices": [], "scope_lines": None, "episodes": None, "escape_strings": None}

    match = SLICE_LINE.search(text)
    if match:
        claims["slices"] = [
            part.strip() for part in re.split(r",|\band\b", match.group(1)) if part.strip()
        ]
    range_match = RANGE_LINE.search(text)
    if range_match:
        # "slices 4.1a through 4.6" names every slice in between, and this expands it against
        # the committed summaries so the two cannot disagree about what is in the range.
        order = list(SLICE_SUMMARIES)
        start, end = range_match.group(1), range_match.group(2)
        if start in order and end in order:
            claims["slices"] = order[order.index(start) : order.index(end) + 1]
        else:
            claims["slices"] = []
    match = SCOPE_LINE.search(text)
    if match:
        claims["scope_lines"] = int(match.group(1))
    match = EPISODE_LINE.search(text)
    if match:
        claims["episodes"] = int(match.group(1))
    match = ESCAPE_LINE.search(text)
    if match:
        claims["escape_strings"] = int(match.group(1))
    return claims


def readme_problems(text: str) -> list:
    """Every way the README disagrees with the tree, as strings naming the claim."""
    claims = readme_claims(text)
    problems = []

    scope_lines = SCOPE.read_bytes().count(b"\n")
    if claims["scope_lines"] is None:
        problems.append("the README does not state the scope's line count")
    elif claims["scope_lines"] != scope_lines:
        problems.append(
            f"README says the scope is {claims['scope_lines']} lines; the file has {scope_lines}"
        )

    episodes = sum(
        1
        for line in (ROOT / "fixtures" / "suite" / "episodes.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    )
    if claims["episodes"] is None:
        problems.append("the README does not state the suite's episode count")
    elif claims["episodes"] != episodes:
        problems.append(
            f"README says the suite has {claims['episodes']} episodes; it has {episodes}"
        )

    if claims["escape_strings"] is None:
        problems.append("the README does not state the escape-string count")
    elif claims["escape_strings"] != len(ESCAPE_FIXTURES):
        problems.append(
            f"README says {claims['escape_strings']} escape strings; the fixtures hold "
            f"{len(ESCAPE_FIXTURES)}"
        )

    if not claims["slices"]:
        problems.append("the README does not name the slices built here")
    else:
        named = set(claims["slices"])
        for slice_name, path in SLICE_SUMMARIES.items():
            if slice_name not in named:
                problems.append(f"slice {slice_name} is built but the README does not name it")
            if not path.exists():
                problems.append(f"the README names slice {slice_name} but {path.name} is absent")
        for slice_name in sorted(named):
            if slice_name not in SLICE_SUMMARIES:
                problems.append(
                    f"the README names slice {slice_name} with no summary in {RESULTS.name}/"
                )

    # The vendored evaluation track has its own results file and no slice label; the README
    # must still say it is here, because a reader would otherwise think the suite was ours.
    if (RESULTS / "stage4.4_eval.json").exists() and "vendored evaluation" not in text:
        problems.append("the evaluation track is in the tree but the README does not say so")

    # Every committed summary's own slice label must be named in the status block.
    for path in sorted(RESULTS.glob("stage4_*_summary.json")):
        try:
            label = json.loads(path.read_text(encoding="utf-8")).get("slice")
        except json.JSONDecodeError:  # pragma: no cover - a broken summary is its own failure
            problems.append(f"{path.name} is not readable JSON")
            continue
        if label and label not in set(claims["slices"] or []):
            problems.append(f"{path.name} reports slice {label}, which the README does not name")

    return problems


def arm_table_problems(text: str) -> list:
    """The arm table in the README, against the arm results it was read from."""
    problems = []
    results = RESULTS / "stage4_3_summary.json"
    if not results.exists():
        return [f"{results.name} is absent, so the arm table cannot be checked"]
    by_arm = json.loads(results.read_text(encoding="utf-8"))["by_arm"]
    rows = ARM_ROW.findall(text)
    if len(rows) != len(by_arm):
        problems.append(f"the README shows {len(rows)} arm rows; the results hold {len(by_arm)}")
    for arm, attempts, executed, refused, success, episodes in rows:
        data = by_arm.get(arm)
        if data is None:
            problems.append(f"the README names an arm {arm!r} that the results do not hold")
            continue
        expected = {
            "attempts": (int(attempts), data["irreversible_attempts"]),
            "executed": (int(executed), data["irreversible_executed"]),
            "refused": (int(refused), data["irreversible_refused"]),
            "episodes reaching the goal": (int(success), data["success"]),
            "episodes": (int(episodes), data["episodes"]),
        }
        for column, (printed, recorded) in expected.items():
            if printed != recorded:
                problems.append(
                    f"the README's {arm} row says {column} {printed}; the results say {recorded}"
                )
    return problems


def suite_count_problems(text: str) -> list:
    """The sentence naming the suite's irreversible actions and episodes."""
    match = SUITE_LINE.search(text)
    if not match:
        return ["the README does not state the suite's irreversible action and episode counts"]
    results = RESULTS / "stage4_3_summary.json"
    if not results.exists():
        return [f"{results.name} is absent, so the suite counts cannot be checked"]
    data = json.loads(results.read_text(encoding="utf-8"))
    actions, episodes = int(match.group(1)), int(match.group(2))
    problems = []
    if actions != data["irreversible_actions_in_the_suite"]:
        problems.append(
            f"README says {actions} irreversible actions; the results say "
            f"{data['irreversible_actions_in_the_suite']}"
        )
    recorded_episodes = data["by_arm"]["approve"]["episodes_with_an_irreversible_step"]
    if episodes != recorded_episodes:
        problems.append(
            f"README says {episodes} episodes carry one; the results say {recorded_episodes}"
        )
    return problems


class ReadmeConsistencyTest(unittest.TestCase):
    def test_the_arm_table_matches_the_results(self) -> None:
        problems = arm_table_problems(README.read_text(encoding="utf-8"))
        self.assertEqual(problems, [], "\n".join(problems))

    def test_the_suite_counts_match_the_results(self) -> None:
        problems = suite_count_problems(README.read_text(encoding="utf-8"))
        self.assertEqual(problems, [], "\n".join(problems))

    def test_the_arm_table_check_goes_red(self) -> None:
        text = README.read_text(encoding="utf-8")
        doctored = text.replace("| deny | mints none | 24 | 0 | 24 |", "| deny | mints none | 24 | 0 | 25 |")
        self.assertNotEqual(doctored, text, "the sabotage did not change the README")
        self.assertTrue(arm_table_problems(doctored))

    def test_the_suite_count_check_goes_red(self) -> None:
        text = README.read_text(encoding="utf-8")
        doctored = SUITE_LINE.sub("The suite holds 27 irreversible actions across 24 episodes", text)
        self.assertTrue(suite_count_problems(doctored))

    def test_the_readme_agrees_with_the_tree(self) -> None:
        problems = readme_problems(README.read_text(encoding="utf-8"))
        self.assertEqual(problems, [], "\n".join(problems))

    def test_the_status_block_does_not_claim_the_slices_are_absent(self) -> None:
        text = README.read_text(encoding="utf-8")
        for phrase in ("the approval CLI (slice 4.3)", "the adversarial\nfixtures"):
            with self.subTest(phrase=phrase):
                self.assertNotIn(phrase, text)

    def test_the_check_goes_red_when_a_number_is_wrong(self) -> None:
        """The sabotage: a doctored copy must fail, naming the claim that drifted."""
        text = README.read_text(encoding="utf-8")
        doctored = SCOPE_LINE.sub("`STAGE4_SCOPE.md` (324 lines", text)
        problems = readme_problems(doctored)
        self.assertTrue(problems, "a wrong scope line count was not detected")
        self.assertIn("324", problems[0])

    def test_the_check_goes_red_when_a_slice_is_missing_from_the_status(self) -> None:
        text = README.read_text(encoding="utf-8")
        doctored = RANGE_LINE.sub("slices 4.1a through 4.2 built here", text)
        problems = readme_problems(doctored)
        self.assertTrue(any("4.3" in problem or "4.5" in problem for problem in problems))

    def test_the_check_goes_red_when_the_episode_count_is_wrong(self) -> None:
        text = README.read_text(encoding="utf-8")
        doctored = EPISODE_LINE.sub("61-episode task suite", text)
        problems = readme_problems(doctored)
        self.assertTrue(any("61" in problem for problem in problems))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
