"""Unit test 7 for library.planner.plan_weeks: stress test, 1000 operators and 100 weeks.

Dummy data (made by generate_data.py, fixed random seed):
  - 40 lines ("Line 1".."Line 40"); RG1 = L1-L4 (max 2 consecutive weeks,
    min 2 rest), RG2 = L5-L7 (max 1, min 1).
  - 1000 operators ("Operator 1".."Operator 1000"): 80 % trained on 1-3 lines
    (20 % of those as specialist), 20 % with no training; available 1-2 shifts;
    each week about 5 % of them are absent.
  - About 750 slots per week for about 950 available operators, on purpose not
    a perfect fit: every week some slots stay uncovered and some operators
    are left without an assignment.
  - History 2027-W1 to 2027-W4 (planned with plan_weeks).

The test removes the weeks it is going to write, plans 2027-W5 to 2028-W52
(100 weeks, crossing the year) and checks the whole history (104 weeks)
against the rules with its own code, not with the library's checks:
  - no operator twice in a week; the operator is available on that shift;
  - the role is allowed for the operator's level on the line;
  - no (line, shift, role) has more operators than the demand;
  - covered + uncovered slots = slots asked for, every week;
  - restricted groups: no run of consecutive weeks longer than the maximum,
    and after a run that reaches it, the rest weeks are respected.
It prints a summary and some operators' weeks in RG1, to check by hand.
The 100 planned weeks stay in data/history/ (listed in its .gitignore).
"""

import contextlib
import io
import json
import time
from collections import Counter
from pathlib import Path

from library.planner import plan_weeks
from library.utils import iso_week_to_date, next_iso_week, sort_iso_weeks

DATA_DIR = Path(__file__).parent / "data"
HISTORY = DATA_DIR / "history"
FIRST, LAST = "2027-W5", "2028-W52"
ALLOWED = {"specialist": {"specialist", "qualified", "assistant"},
           "qualified": {"qualified", "specialist", "assistant"},
           None: {"assistant"}}


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_7_plan_weeks():
    weeks = [FIRST]
    while weeks[-1] != LAST:
        weeks.append(next_iso_week(weeks[-1]))
    assert len(weeks) == 100
    for week in weeks:
        (HISTORY / f"{week}.json").unlink(missing_ok=True)

    start = time.time()
    with contextlib.redirect_stdout(io.StringIO()):
        results = plan_weeks(2027, 5, 2028, 52, data_dir=DATA_DIR)
    seconds = time.time() - start

    # --- Independent checks on the 104 weeks of history ---------------------
    lines = {l["id"]: l for l in read(DATA_DIR / "source" / "lines.json")}
    operators = {o["id"]: o for o in read(DATA_DIR / "source" / "operators.json")}
    demands = read(DATA_DIR / "source" / "demands.json")
    availabilities = read(DATA_DIR / "source" / "availabilities.json")
    history = {p.stem: read(p) for p in HISTORY.glob("*.json")}
    periods = sort_iso_weeks(list(history))
    assert len(periods) == 104 and periods[0] == "2027-W1" and periods[-1] == LAST
    assert [r.allocation.period for r in results] == weeks

    total_slots = total_covered = 0
    for period in periods:
        assignments = history[period]["assignments"]
        available = {a["operator"]: set(a["shifts"]) for a in availabilities[period]}
        needed = {(d["line"], s["name"], role): n
                  for d in demands[period] for s in d["shifts"] for role, n in s["staff"].items()}
        ids = [a["operator"] for a in assignments]
        assert len(ids) == len(set(ids)), f"{period}: operator twice"
        count = Counter()
        for a in assignments:
            assert a["shift"] in available.get(a["operator"], set()), f"{period}: {a} not available"
            level = operators[a["operator"]]["lines"].get(a["line"])
            assert a["role"] in ALLOWED[level], f"{period}: {a} role not allowed for level {level}"
            count[(a["line"], a["shift"], a["role"])] += 1
        for key, n in count.items():
            assert n <= needed.get(key, 0), f"{period}: {key} has {n}, needs {needed.get(key, 0)}"
        total_slots += sum(needed.values())
        total_covered += len(assignments)

    for result in results:
        slots = sum(n for d in demands[result.allocation.period] for s in d["shifts"] for n in s["staff"].values())
        assert len(result.allocation.assignments) + len(result.uncovered_slots) == slots

    groups: dict[str, tuple[set, int, int]] = {}
    for line in lines.values():
        g = line.get("restricted_group")
        if g:
            groups.setdefault(g["id"], (set(), g["max_consecutive_weeks"], g["min_rest_weeks"]))[0].add(line["id"])
    for group_id, (group_lines, max_run, min_rest) in groups.items():
        for operator_id in operators:
            worked = [any(a["operator"] == operator_id and a["line"] in group_lines
                          for a in history[p]["assignments"]) for p in periods]
            run = 0
            for i, w in enumerate(worked):
                run = run + 1 if w else 0
                assert run <= max_run, f"{operator_id}: {run} weeks in a row in {group_id} up to {periods[i]}"
                if run == max_run:
                    rest = worked[i + 1:i + 1 + min_rest]
                    assert not any(rest), f"{operator_id}: back in {group_id} too soon after {periods[i]}"

    # --- Summary, to read with pytest -s ---------------------------------------
    uncovered = [len(r.uncovered_slots) for r in results]
    unassigned = [len(r.unassigned_operators) for r in results]
    print(f"\nStress test: planned {len(results)} weeks ({FIRST} to {LAST}) in {seconds:.0f} s "
          f"({seconds / len(results):.1f} s per week)")
    print(f"  {len(operators)} operators, {len(lines)} lines, groups: "
          + ", ".join(f"{g} = {', '.join(sorted(ls, key=lambda x: int(x[1:])))} (max {mx}, rest {rs})"
                      for g, (ls, mx, rs) in groups.items()))
    print(f"  whole history: {total_covered} of {total_slots} slots covered "
          f"({100 * total_covered / total_slots:.1f} %)")
    print(f"  per planned week: uncovered slots {min(uncovered)}-{max(uncovered)}, "
          f"unassigned operators {min(unassigned)}-{max(unassigned)}")
    print("  all rules checked on 104 weeks: OK")

    # A few operators who worked in RG1, to follow by hand: X = a week on L1-L4.
    rg1 = groups["RG1"][0]
    sample = [o for o in operators
              if sum(any(a["operator"] == o and a["line"] in rg1 for a in history[p]["assignments"]) for p in periods) >= 20][:3]
    for operator_id in sample:
        marks = "".join("X" if any(a["operator"] == operator_id and a["line"] in rg1
                                   for a in history[p]["assignments"]) else "." for p in periods)
        print(f"  {operator_id} ({operators[operator_id]['name']}) in RG1, 2027-W1 to {LAST}:\n    {marks}")
