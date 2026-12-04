"""Generate the dummy data of test7 (stress test of plan_weeks).

    python test/planner/plan_weeks/test7/generate_data.py

Writes data/source/ (40 lines, 1000 operators, 104 weeks from 2027-W1) and
data/history/2027-W1..W4 (planned with plan_weeks, so the history follows the
rules). A fixed random seed makes the data the same every time. Not a test:
pytest only collects test_*.py files.
"""
import contextlib
import io
import json
import random
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))  # repository root

SEED = 2027
N_OPERATORS, N_LINES = 1000, 40
SHIFTS = ["Morning", "Afternoon", "Night"]
GROUPS = {"RG1": ([1, 2, 3, 4], 2, 2), "RG2": ([5, 6, 7], 1, 1)}  # lines, max consecutive, min rest


def weeks_from(year, week, count):
    from datetime import date, timedelta
    d = date.fromisocalendar(year, week, 1)
    out = []
    for _ in range(count):
        y, w, _ = d.isocalendar(); out.append(f"{y}-W{w}"); d += timedelta(weeks=1)
    return out


def generate(source: Path, n_weeks: int = 104) -> list[str]:
    rnd = random.Random(SEED)
    source.mkdir(parents=True, exist_ok=True)
    group_of = {l: (g, mx, rest) for g, (ls, mx, rest) in GROUPS.items() for l in ls}
    lines = []
    for i in range(1, N_LINES + 1):
        line = {"id": f"L{i}", "name": f"Line {i}"}
        if i in group_of:
            g, mx, rest = group_of[i]
            line["restricted_group"] = {"id": g, "max_consecutive_weeks": mx, "min_rest_weeks": rest}
        lines.append(line)
    line_ids = [l["id"] for l in lines]

    operators = []
    for i in range(1, N_OPERATORS + 1):
        training = {}
        if rnd.random() < 0.8:
            for line_id in rnd.sample(line_ids, rnd.choice([1, 1, 2, 2, 3])):
                training[line_id] = "specialist" if rnd.random() < 0.2 else "qualified"
        operators.append({"id": f"OP{i}", "name": f"Operator {i}", "lines": dict(sorted(training.items(), key=lambda x: int(x[0][1:])))})

    base_shifts = {o["id"]: sorted(rnd.sample(SHIFTS, rnd.choice([1, 1, 2])), key=SHIFTS.index) for o in operators}
    base_demand = []
    for line_id in line_ids:
        shifts = []
        for shift in SHIFTS[: rnd.choice([1, 2, 3, 3])]:
            shifts.append({"name": shift, "staff": {"specialist": rnd.choice([1, 1, 2]),
                                                    "qualified": rnd.randint(4, 8), "assistant": rnd.randint(0, 3)}})
        base_demand.append({"line": line_id, "shifts": shifts})

    weeks = weeks_from(2027, 1, n_weeks)
    demands, availabilities = {}, {}
    for w in weeks:
        week_demand = []
        for d in base_demand:
            shifts = []
            for s in d["shifts"]:
                staff = dict(s["staff"])
                if rnd.random() < 0.1:  # occasional extra need
                    staff["qualified"] += 1
                shifts.append({"name": s["name"], "staff": staff})
            week_demand.append({"line": d["line"], "shifts": shifts})
        demands[w] = week_demand
        availabilities[w] = [{"operator": o, "shifts": [] if rnd.random() < 0.05 else sh} for o, sh in base_shifts.items()]

    def dump_list(path, items):
        path.write_text("[\n" + ",\n".join("  " + json.dumps(x) for x in items) + "\n]\n", encoding="utf-8")
    dump_list(source / "lines.json", lines)
    dump_list(source / "operators.json", operators)
    (source / "demands.json").write_text("{\n" + ",\n".join(
        f'  "{w}": [\n' + ",\n".join("    " + json.dumps(d) for d in demands[w]) + "\n  ]" for w in weeks) + "\n}\n", encoding="utf-8")
    (source / "availabilities.json").write_text("{\n" + ",\n".join(
        f'  "{w}": [\n' + ",\n".join("    " + json.dumps(a) for a in availabilities[w]) + "\n  ]" for w in weeks) + "\n}\n", encoding="utf-8")
    return weeks


if __name__ == "__main__":
    from library.planner import plan_weeks

    data_dir = Path(__file__).parent / "data"
    shutil.rmtree(data_dir / "source", ignore_errors=True)
    for path in (data_dir / "history").glob("*.json"):
        path.unlink()
    weeks = generate(data_dir / "source")
    with contextlib.redirect_stdout(io.StringIO()):
        history = plan_weeks(2027, 1, 2027, 4, data_dir=data_dir)
    print(f"source: {N_LINES} lines, {N_OPERATORS} operators, weeks {weeks[0]} to {weeks[-1]}")
    print("history:", ", ".join(f"{r.allocation.period} ({len(r.allocation.assignments)} assignments)" for r in history))
