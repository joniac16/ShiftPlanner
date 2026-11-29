"""ShiftPlanner front end (Streamlit).

Run it with:
    streamlit run app.py

Six screens, chosen in the sidebar menu, in two groups (Plan and View):
  - Plan assignments:  choose the range of weeks, the objective, overwrite
                       and weights, run `plan_weeks` and see the report of
                       every week (uncovered slots, and the unassigned
                       operators as a table with their shifts and training);
                       download the planned weeks (.zip, or one .json per
                       week).
  - Modify assignments: swap two operators in a planned week, check it
                       against the rules and replace its history file
                       (only if valid, after confirming).
  - View assignments:  one week of the history as a table of lines x shifts,
                       its coverage (cells not fully covered in red) and all
                       its assignments (qualified operators in specialist
                       slots in yellow); download that week's .json.
  - View source data:  operators and their training, lines, and each week's
                       demand and availability (every table shown whole).
  - View operator rotation: where the chosen operators worked, week after
                       week (operator and name columns pinned), colored by line.
  - View line rotation: who worked on each chosen line and shift (lines
                       chosen directly or through a restricted group), week
                       after week (line and shift columns pinned).

The app only displays data and calls functions of `library/`; all the logic
(and its tests) lives there.
"""

import base64
import contextlib
import io
import json
import zipfile
from dataclasses import fields
from pathlib import Path

import pandas as pd
import streamlit as st

from library.loader import (
    DataError,
    load_availabilities,
    load_demands,
    load_history,
    load_lines,
    load_operators,
    load_planning_input,
)
from library.models import Assignment, MatchWeights, WeekAllocation
from library.planner import plan_weeks
from library.solver import validate_week
from library.utils import iso_week_to_date, sort_iso_weeks
from library.writer import save_week

SHIFT_ORDER = ["Morning", "Afternoon", "Night"]
ROLE_ORDER = ["specialist", "qualified", "assistant"]
WEIGHT_LABELS = {
    "specialist_slot_specialist": "Specialist slot filled by a specialist",
    "specialist_slot_qualified": "Specialist slot filled by a qualified operator (last resort)",
    "qualified_slot_qualified": "Qualified slot filled by a qualified operator",
    "qualified_slot_specialist": "Qualified slot filled by a specialist",
    "assistant_slot_untrained": "Assistant slot filled by an untrained operator",
    "assistant_slot_trained": "Assistant slot filled by a trained operator (waste of training)",
}


# --- Helpers -------------------------------------------------------------------


def source_weeks(data_dir: Path) -> list[str]:
    """Weeks that have a demand in source/demands.json, chronologically."""
    path = data_dir / "source" / "demands.json"
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as f:
        return sort_iso_weeks(list(json.load(f)))


def shift_sort_key(shift: str):
    return (SHIFT_ORDER.index(shift) if shift in SHIFT_ORDER else len(SHIFT_ORDER), shift)


def full_table(table, **options) -> None:
    """Show a table (DataFrame or Styler) tall enough for every row, so there is
    no vertical scroll inside it. Extra options go to `st.dataframe`."""
    rows = len(table.data) if hasattr(table, "data") else len(table)
    st.dataframe(table, hide_index=True, height=35 * (rows + 1) + 3, **options)


def week_file(data_dir: Path, period: str) -> Path:
    """Path of a planned week in the history: <data_dir>/history/<period>.json."""
    return data_dir / "history" / f"{period}.json"


def weeks_zip(data_dir: Path, periods: list[str]) -> bytes:
    """A .zip with the history files of the given weeks (2027-W5.json, ...)."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for period in periods:
            archive.write(week_file(data_dir, period), arcname=f"{period}.json")
    return buffer.getvalue()


def weights_form(key: str) -> MatchWeights:
    """One number input per edge weight, with the defaults of MatchWeights."""
    defaults = MatchWeights()
    values = {}
    for field in fields(MatchWeights):
        values[field.name] = st.number_input(
            WEIGHT_LABELS[field.name], min_value=0.0, value=float(getattr(defaults, field.name)),
            step=0.5, key=f"{key}-{field.name}",
        )
    return MatchWeights(**values)


# --- Screens -------------------------------------------------------------------


def plan_screen(data_dir: Path) -> None:
    st.header("Plan assignments")
    st.write("Plans every week of the range in order and saves them to the history, "
             "only if all of them can be planned.")

    weeks = source_weeks(data_dir)
    planned = {w.period for w in load_history(data_dir)}
    pending = [w for w in weeks if w not in planned] or weeks
    # Default range: the weeks with data that are not in the history yet.
    first = iso_week_to_date(pending[0]).isocalendar() if pending else (2027, 1, 1)
    last = iso_week_to_date(pending[-1]).isocalendar() if pending else first

    with st.form("plan"):
        c1, c2, c3, c4 = st.columns(4)
        start_year = c1.number_input("Start year", value=int(first[0]), step=1)
        start_week = c2.number_input("Start week", min_value=1, max_value=53, value=int(first[1]))
        end_year = c3.number_input("End year", value=int(last[0]), step=1)
        end_week = c4.number_input("End week", min_value=1, max_value=53, value=int(last[1]))

        objective = st.radio("Objective", ["Maximum number of covered slots, then highest weight",
                                           "Highest weight only"])
        overwrite = st.checkbox("Overwrite weeks already in the history")
        with st.expander("Edge weights"):
            weights = weights_form("plan")
        submitted = st.form_submit_button("Plan", type="primary")

    if weeks:
        st.caption(f"Weeks with data in source: {', '.join(weeks)}")

    if submitted:
        st.session_state.pop("last_plan", None)
        printed = io.StringIO()
        try:
            with contextlib.redirect_stdout(printed):
                results = plan_weeks(
                    int(start_year), int(start_week), int(end_year), int(end_week),
                    data_dir=data_dir, weights=weights,
                    maximize_matches=objective.startswith("Maximum number"), overwrite=overwrite,
                )
        except DataError as error:
            st.error(str(error))
            return
        # Kept in the session so the report stays on screen when a download
        # button reruns the page.
        st.session_state["last_plan"] = {
            "data_dir": str(data_dir), "results": results, "warnings": printed.getvalue().splitlines(),
        }

    last_plan = st.session_state.get("last_plan")
    if not last_plan or last_plan["data_dir"] != str(data_dir):
        return
    results = last_plan["results"]
    periods = [r.allocation.period for r in results]

    for line in last_plan["warnings"]:
        st.warning(line)
    st.success(f"Planned and saved {len(results)} week(s) to {data_dir / 'history'}.")
    st.download_button(
        f"Download planned weeks (.zip, {len(periods)} file(s))",
        data=weeks_zip(data_dir, periods),
        file_name=f"{periods[0]}_to_{periods[-1]}.zip" if len(periods) > 1 else f"{periods[0]}.zip",
        mime="application/zip", type="primary", on_click="ignore",
    )

    operators = load_operators(data_dir)
    for result in results:
        allocation = result.allocation
        title, button = st.columns([4, 1], vertical_alignment="bottom")
        title.subheader(allocation.period)
        button.download_button(
            "Download .json", data=week_file(data_dir, allocation.period).read_bytes(),
            file_name=f"{allocation.period}.json", mime="application/json",
            key=f"download-{allocation.period}", on_click="ignore",
        )
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Assignments", len(allocation.assignments))
        c2.metric("Uncovered slots", len(result.uncovered_slots))
        c3.metric("Unassigned operators", len(result.unassigned_operators))
        c4.metric("Total weight", f"{result.total_weight:g}")
        if result.uncovered_slots:
            st.write("Uncovered slots (0 candidates: nobody could take it; more: its candidates were needed elsewhere):")
            st.dataframe(pd.DataFrame(
                [{"slot": slot, "candidates": n} for slot, n in result.uncovered_slots.items()]),
                hide_index=True)
        if result.unassigned_operators:
            with st.expander("Unassigned operators"):
                availabilities = load_availabilities(allocation.period, data_dir)
                rows = []
                for operator_id in result.unassigned_operators:
                    operator = operators.get(operator_id)
                    availability = availabilities.get(operator_id)
                    rows.append({
                        "operator": operator_id,
                        "name": operator.name if operator else "?",
                        "available shifts": ", ".join(availability.shifts) if availability else "",
                        "training": ", ".join(f"{line}: {level}" for line, level in operator.lines.items())
                                    if operator and operator.lines else "no training",
                    })
                full_table(pd.DataFrame(rows))


def schedule_screen(data_dir: Path) -> None:
    st.header("View assignments")
    history = load_history(data_dir)
    if not history:
        st.info("The history is empty.")
        return

    period = st.selectbox("Week", [w.period for w in history], index=len(history) - 1)
    week = next(w for w in history if w.period == period)
    st.download_button(
        "Download this week (.json)", data=week_file(data_dir, period).read_bytes(),
        file_name=f"{period}.json", mime="application/json", on_click="ignore",
    )
    operators = load_operators(data_dir)
    lines = load_lines(data_dir)

    # Lines x shifts table, with names and roles.
    cells: dict[tuple[str, str], list[str]] = {}
    for a in week.assignments:
        name = operators[a.operator].name if a.operator in operators else a.operator
        cells.setdefault((a.line, a.shift), []).append((ROLE_ORDER.index(a.role), f"{name} ({a.role})"))
    shifts = sorted({shift for _, shift in cells}, key=shift_sort_key)
    table = pd.DataFrame(
        {shift: [" · ".join(t for _, t in sorted(cells.get((line, shift), []))) for line in lines] for shift in shifts},
        index=[f"{line_id} - {line.name}" for line_id, line in lines.items()],
    )
    st.subheader(f"{period}: {len(week.assignments)} assignments")
    st.table(table)

    # Coverage against that week's demand, if there is one.
    try:
        demands = load_demands(period, data_dir)
    except DataError:
        demands = []
    if demands:
        covered: dict[tuple[str, str, str], int] = {}
        for a in week.assignments:
            covered[(a.line, a.shift, a.role)] = covered.get((a.line, a.shift, a.role), 0) + 1
        rows = []
        short: list[tuple[int, str]] = []  # (row, role) cells with fewer operators than needed
        for d in demands:
            for s in d.shifts:
                row = {"line": d.line, "shift": s.name}
                for role in ROLE_ORDER:
                    needed = getattr(s.staff, role)
                    got = covered.get((d.line, s.name, role), 0)
                    row[role] = f"{got} / {needed}" if needed else "-"
                    if got < needed:
                        short.append((len(rows), role))
                rows.append(row)

        def highlight_short(table: pd.DataFrame) -> pd.DataFrame:
            styles = pd.DataFrame("", index=table.index, columns=table.columns)
            for row, role in short:
                styles.loc[row, role] = "background-color: #f8d7da; color: #842029; font-weight: bold"
            return styles

        st.write("Coverage (covered / needed):")
        if short:
            st.caption(f"In red: {len(short)} cell(s) not fully covered.")
        # Every row visible, so no red cell is hidden behind a scroll.
        full_table(pd.DataFrame(rows).style.apply(highlight_short, axis=None))

    with st.expander("All assignments, with each operator's level on the line"):
        assignments = pd.DataFrame([{
            "operator": a.operator,
            "name": operators[a.operator].name if a.operator in operators else "?",
            "line": a.line, "shift": a.shift, "role (slot)": a.role,
            "level on the line": operators[a.operator].lines.get(a.line, "no training") if a.operator in operators else "?",
        } for a in week.assignments])
        # Qualified operators covering a specialist slot (the last-resort option).
        last_resort = (assignments["role (slot)"] == "specialist") & (assignments["level on the line"] == "qualified")

        def highlight_last_resort(row: pd.Series) -> list[str]:
            style = "background-color: #fff3cd; color: #664d03" if last_resort[row.name] else ""
            return [style] * len(row)

        if last_resort.any():
            st.caption(f"In yellow: {int(last_resort.sum())} qualified operator(s) covering a specialist slot.")
        full_table(assignments.style.apply(highlight_last_resort, axis=1))


def data_screen(data_dir: Path) -> None:
    st.header("View source data")
    try:
        lines = load_lines(data_dir)
        operators = load_operators(data_dir)
    except (DataError, FileNotFoundError) as error:
        st.error(str(error))
        return

    tab_operators, tab_lines, tab_week = st.tabs(["Operators", "Lines", "Weekly data"])

    with tab_operators:
        st.write(f"{len(operators)} operators. Level on each line (empty: no training, assistant only).")
        full_table(pd.DataFrame([
            {"id": o.id, "name": o.name, **{line_id: o.lines.get(line_id, "") for line_id in lines}}
            for o in operators.values()]))

    with tab_lines:
        full_table(pd.DataFrame([{
            "id": line.id, "name": line.name,
            "restricted group": line.restricted_group.id if line.restricted_group else "",
            "max consecutive weeks": line.restricted_group.max_consecutive_weeks if line.restricted_group else None,
            "min rest weeks": line.restricted_group.min_rest_weeks if line.restricted_group else None,
        } for line in lines.values()]))

    with tab_week:
        weeks = source_weeks(data_dir)
        if not weeks:
            st.info("No weekly data.")
            return
        period = st.selectbox("Week", weeks, key="data-week")
        data = load_planning_input(period, data_dir)
        st.subheader("Demand")
        full_table(pd.DataFrame([
            {"line": d.line, "shift": s.name, **{role: getattr(s.staff, role) for role in ROLE_ORDER}}
            for d in data.demands for s in d.shifts]))
        st.subheader("Availability")
        rows = []
        for o in operators.values():
            availability = data.availabilities.get(o.id)
            shifts = availability.shifts if availability else []
            rows.append({"id": o.id, "name": o.name, "shifts": ", ".join(shifts) or "not available"})
        absent = sum(1 for r in rows if r["shifts"] == "not available")
        st.write(f"{len(rows) - absent} available, {absent} not available.")
        full_table(pd.DataFrame(rows))


def week_range(history: list, key: str) -> list:
    """Slider to choose a range of history weeks; returns the chosen weeks."""
    periods = [w.period for w in history]
    if len(periods) < 2:
        return history
    first, last = st.select_slider("Weeks", options=periods, value=(periods[0], periods[-1]), key=key)
    return [w for w in history if periods.index(first) <= periods.index(w.period) <= periods.index(last)]


LINE_COLORS = ["#dbeafe", "#dcfce7", "#fef3c7", "#fce7f3", "#ede9fe", "#ccfbf1", "#ffedd5", "#e0e7ff"]


def operator_key(operator_id: str):
    """Sort OP2 before OP10."""
    return (0, int(operator_id[2:])) if operator_id[2:].isdigit() else (1, operator_id)


def operator_rotation_screen(data_dir: Path) -> None:
    st.header("View operator rotation")
    st.write("Where each chosen operator worked, week after week, to see how they rotate between lines.")

    history = load_history(data_dir)
    if not history:
        st.info("The history is empty.")
        return
    lines = load_lines(data_dir)
    operators = load_operators(data_dir)

    ids = sorted(operators, key=operator_key)
    chosen = st.multiselect("Operators", ids, default=ids,
                            format_func=lambda o: f"{o} - {operators[o].name}")
    if not chosen:
        st.info("Choose at least one operator.")
        return
    weeks = week_range(history, key="operator-rotation-weeks")

    # (operator, week) -> (line, "line · shift · role")
    where: dict[tuple[str, str], tuple[str, str]] = {}
    for week in weeks:
        for a in week.assignments:
            where[(a.operator, week.period)] = (a.line, f"{a.line} · {a.shift} · {a.role}")

    rows, line_of_cell = [], {}
    for operator_id in chosen:
        row = {"operator": operator_id, "name": operators[operator_id].name}
        for week in weeks:
            line_id, text = where.get((operator_id, week.period), ("", ""))
            row[week.period] = text
            line_of_cell[(len(rows), week.period)] = line_id
        row["weeks assigned"] = sum(1 for week in weeks if (operator_id, week.period) in where)
        rows.append(row)

    color = {line_id: LINE_COLORS[i % len(LINE_COLORS)] for i, line_id in enumerate(lines)}

    def color_by_line(table: pd.DataFrame) -> pd.DataFrame:
        styles = pd.DataFrame("", index=table.index, columns=table.columns)
        for (row, period), line_id in line_of_cell.items():
            if line_id:
                styles.loc[row, period] = f"background-color: {color[line_id]}; color: #1f2937"
        return styles

    st.write(f"{len(rows)} operator(s) in {len(weeks)} week(s). Each cell: line · shift · role, colored by line; "
             "empty: no assignment that week.")
    columns = {
        "operator": st.column_config.TextColumn(pinned=True),
        "name": st.column_config.TextColumn(pinned=True),
        # Week columns wide enough to read "L3 · Afternoon · specialist" whole.
        **{week.period: st.column_config.TextColumn(width=200) for week in weeks},
    }
    full_table(pd.DataFrame(rows).style.apply(color_by_line, axis=None), column_config=columns)


def line_rotation_screen(data_dir: Path) -> None:
    st.header("View line rotation")
    st.write("Who worked on each chosen line and shift, week after week, to see how the people on a line rotate.")

    history = load_history(data_dir)
    if not history:
        st.info("The history is empty.")
        return
    lines = load_lines(data_dir)

    # Restricted groups: group id -> (group, its lines).
    groups: dict[str, tuple] = {}
    for line in lines.values():
        if line.restricted_group is not None:
            groups.setdefault(line.restricted_group.id, (line.restricted_group, []))[1].append(line.id)

    modes = ["By restricted group", "By lines"] if groups else ["By lines"]
    mode = st.radio("Choose", modes, horizontal=True)
    if mode == "By restricted group":
        group_id = st.selectbox("Restricted group", list(groups))
        group, chosen = groups[group_id]
        st.caption(f"{group_id}: lines {', '.join(chosen)}; at most {group.max_consecutive_weeks} consecutive "
                   f"week(s) in the group, then at least {group.min_rest_weeks} week(s) of rest.")
    else:
        chosen = st.multiselect("Lines", list(lines), default=list(lines)[:1])
    if not chosen:
        st.info("Choose at least one line.")
        return
    weeks = week_range(history, key="line-rotation-weeks")

    st.caption("Lines: " + ", ".join(
        f"{line_id} ({lines[line_id].restricted_group.id})" if lines[line_id].restricted_group
        else f"{line_id} (no restricted group)" for line_id in chosen))

    # (line, shift) -> week -> [(role, operator)]
    people: dict[tuple[str, str], dict[str, list[tuple[str, str]]]] = {}
    for week in weeks:
        for a in week.assignments:
            if a.line in chosen:
                people.setdefault((a.line, a.shift), {}).setdefault(week.period, []).append((a.role, a.operator))
    if not people:
        st.info("Nobody worked on these lines in the chosen weeks.")
        return

    short_role = {"specialist": "S", "qualified": "Q", "assistant": "A"}
    rows, line_of_row = [], []
    for line_id in chosen:
        for shift in sorted({sh for (ln, sh) in people if ln == line_id}, key=shift_sort_key):
            row = {"line": line_id, "shift": shift}
            for week in weeks:
                found = sorted(people[(line_id, shift)].get(week.period, []),
                               key=lambda x: (ROLE_ORDER.index(x[0]), operator_key(x[1])))
                row[week.period] = ", ".join(f"{op} ({short_role[role]})" for role, op in found)
            rows.append(row)
            line_of_row.append(line_id)

    color = {line_id: LINE_COLORS[i % len(LINE_COLORS)] for i, line_id in enumerate(lines)}

    def color_by_line(table: pd.DataFrame) -> pd.DataFrame:
        styles = pd.DataFrame("", index=table.index, columns=table.columns)
        for row, line_id in enumerate(line_of_row):
            for week in weeks:
                if table.loc[row, week.period]:
                    styles.loc[row, week.period] = f"background-color: {color[line_id]}; color: #1f2937"
        return styles

    st.write(f"{len(rows)} line/shift row(s) in {len(weeks)} week(s). Each cell: the operators who worked "
             "there that week, with their role (S = specialist, Q = qualified, A = assistant); empty: nobody.")
    columns = {
        "line": st.column_config.TextColumn(pinned=True),
        "shift": st.column_config.TextColumn(pinned=True),
        **{week.period: st.column_config.TextColumn(width=260) for week in weeks},
    }
    full_table(pd.DataFrame(rows).style.apply(color_by_line, axis=None), column_config=columns)


def modify_screen(data_dir: Path) -> None:
    st.header("Modify assignments")
    st.write("Change a planned week by swapping two operators, then replace its file in the history. "
             "The week is checked against all the rules; an invalid week cannot be saved.")

    history = load_history(data_dir)
    if not history:
        st.info("The history is empty.")
        return
    operators = load_operators(data_dir)

    saved = st.session_state.pop("modify-saved", None)
    if saved:
        st.success(f"{saved} saved to {week_file(data_dir, saved)}.")
        st.download_button(f"Download {saved}.json", data=week_file(data_dir, saved).read_bytes(),
                           file_name=f"{saved}.json", mime="application/json", on_click="ignore")

    period = st.selectbox("Week", [w.period for w in history], index=len(history) - 1, key="modify-week")
    original = next(w for w in history if w.period == period).assignments

    # Working copy of the week, kept in the session while swapping.
    state_key = f"modify::{data_dir}::{period}"
    if state_key not in st.session_state:
        st.session_state[state_key] = [Assignment(**a.__dict__) for a in original]
    working: list[Assignment] = st.session_state[state_key]

    def name(operator_id: str) -> str:
        return operators[operator_id].name if operator_id in operators else "?"

    def describe(operator_id: str) -> str:
        slot = next((a for a in working if a.operator == operator_id), None)
        where = f"{slot.line} · {slot.shift} · {slot.role}" if slot else "no assignment"
        return f"{operator_id} - {name(operator_id)} ({where})"

    # --- Swap -----------------------------------------------------------------
    st.subheader("Swap two operators")
    st.caption("Both assigned: they exchange their slots. If the second operator has no assignment this week, "
               "they take the first operator's slot and the first one is left without assignment.")
    assigned = sorted({a.operator for a in working}, key=operator_key)
    everyone = sorted(operators, key=operator_key)
    c1, c2, c3 = st.columns([5, 5, 1], vertical_alignment="bottom")
    first = c1.selectbox("Operator", assigned, format_func=describe, key=f"swap-a::{state_key}")
    second = c2.selectbox("Swap with", [o for o in everyone if o != first], format_func=describe,
                          key=f"swap-b::{state_key}")
    if c3.button("Swap", type="primary"):
        for a in working:
            if a.operator == first:
                a.operator = second
            elif a.operator == second:
                a.operator = first
        st.rerun()

    # --- Current state of the week -------------------------------------------------
    changed = [i for i, (a, b) in enumerate(zip(working, original)) if a.operator != b.operator]
    st.subheader(f"{period}: {len(working)} assignments")
    table = pd.DataFrame([{
        "operator": a.operator, "name": name(a.operator), "line": a.line, "shift": a.shift, "role (slot)": a.role,
        "level on the line": operators[a.operator].lines.get(a.line, "no training") if a.operator in operators else "?",
        "before": original[i].operator if i in changed else "",
    } for i, a in enumerate(working)])

    def highlight_changes(row: pd.Series) -> list[str]:
        style = "background-color: #dbeafe; color: #1e3a8a" if row.name in changed else ""
        return [style] * len(row)

    if changed:
        st.caption(f"In blue: {len(changed)} changed assignment(s); 'before' shows who had the slot.")
    full_table(table.style.apply(highlight_changes, axis=1),
               column_config={"operator": st.column_config.TextColumn(pinned=True),
                              "name": st.column_config.TextColumn(pinned=True)})

    # --- Check and save ----------------------------------------------------------------
    allocation = WeekAllocation(period=period, assignments=[Assignment(**a.__dict__) for a in working])
    try:
        validate_week(allocation, load_planning_input(period, data_dir))
        valid, problem = True, ""
    except DataError as error:
        valid, problem = False, str(error)

    if not changed:
        st.info("No changes yet.")
        return
    if valid:
        st.success("The modified week follows all the rules.")
    else:
        st.error(f"The modified week breaks a rule, so it cannot be saved: {problem}")

    if st.button("Undo all changes"):
        del st.session_state[state_key]
        st.rerun()

    target = week_file(data_dir, period)
    later = [w.period for w in history if iso_week_to_date(w.period) > iso_week_to_date(period)]
    st.warning(f"Saving will replace {target}.")
    if later:
        st.warning(f"Later weeks are already in the history ({', '.join(later)}). They were planned with the "
                   f"previous version of {period} and may no longer follow the restricted group rules.")
    confirm = st.checkbox(f"I understand that {target.name} will be replaced", key=f"confirm::{state_key}")
    if st.button("Save", type="primary", disabled=not (valid and confirm)):
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                save_week(allocation, data_dir, overwrite=True)
        except DataError as error:
            st.error(str(error))
            return
        del st.session_state[state_key]
        st.session_state["modify-saved"] = period
        st.rerun()


# --- Logo --------------------------------------------------------------------------

# A small bipartite graph (operators on the left, slots on the right, the matching
# in color) next to the name. Drawn as SVG and passed to st.logo as a data URI,
# so no image file is needed.
LOGO_SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="240" height="48" viewBox="0 0 240 48">
  <rect x="1" y="1" width="46" height="46" rx="11" fill="#1e3a8a"/>
  <g stroke="#93c5fd" stroke-width="1.6" opacity="0.55">
    <line x1="14" y1="13" x2="34" y2="24"/><line x1="14" y1="24" x2="34" y2="13"/>
    <line x1="14" y1="35" x2="34" y2="24"/>
  </g>
  <g stroke="#fbbf24" stroke-width="2.6" stroke-linecap="round">
    <line x1="14" y1="13" x2="34" y2="13"/><line x1="14" y1="24" x2="34" y2="35"/>
    <line x1="14" y1="35" x2="34" y2="24"/>
  </g>
  <g fill="#ffffff"><circle cx="14" cy="13" r="3.6"/><circle cx="14" cy="24" r="3.6"/><circle cx="14" cy="35" r="3.6"/></g>
  <g fill="#fbbf24"><rect x="30.5" y="9.5" width="7" height="7" rx="1.5"/><rect x="30.5" y="20.5" width="7" height="7" rx="1.5"/>
    <rect x="30.5" y="31.5" width="7" height="7" rx="1.5"/></g>
  <text x="58" y="31" font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="22" font-weight="700"
        fill="#1e3a8a">Shift<tspan fill="#d97706">Planner</tspan></text>
</svg>"""

ICON_SVG = LOGO_SVG.split("<text")[0].replace('width="240"', 'width="48"').replace('viewBox="0 0 240 48"', 'viewBox="0 0 48 48"') + "</svg>"


def svg_data_uri(svg: str) -> str:
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode("utf-8")).decode("ascii")


# --- App -----------------------------------------------------------------------

# Sidebar menu, in two groups (user decision): screen function and title of each page.
MENU = {
    "Plan": [(plan_screen, "Plan assignments"), (modify_screen, "Modify assignments")],
    "View": [(schedule_screen, "View assignments"), (data_screen, "View source data"),
             (operator_rotation_screen, "View operator rotation"), (line_rotation_screen, "View line rotation")],
}


def main() -> None:
    st.set_page_config(page_title="ShiftPlanner", layout="wide")
    # Logo above the sidebar menu; the small icon is shown when the sidebar is collapsed.
    st.logo(svg_data_uri(LOGO_SVG), size="large", icon_image=svg_data_uri(ICON_SVG))

    def page(screen, title: str) -> st.Page:
        def run() -> None:
            data_dir = Path(st.session_state.get("data-dir", "data"))
            if not (data_dir / "source").exists():
                st.error(f"No data in {data_dir / 'source'}.")
                return
            screen(data_dir)
        run.__name__ = screen.__name__
        return st.Page(run, title=title, url_path=title.lower().replace(" ", "-"))

    navigation = st.navigation({group: [page(screen, title) for screen, title in pages]
                                for group, pages in MENU.items()})
    st.sidebar.text_input("Data folder", value="data", key="data-dir")
    navigation.run()


main()
