# ShiftPlanner

Automatic allocation of factory staff to production lines and shifts, modelled as a maximum-weight matching in a bipartite graph (operators and slots), solved with [NetworkX](https://networkx.org/).

## Online apps (Streamlit Community Cloud)

| Branch | Environment | App |
|---|---|---|
| `main` | production | <https://shiftplanner-zwrt9xfbaj6xbarynitodx.streamlit.app> |
| `dev` | development | <https://shiftplanner-nk7dbykj2bjhw5sy6l7vug.streamlit.app> |

Each app runs `app.py` from its branch. Changes flow `dev` -> `main`. Weeks planned in an online app are lost when the app restarts. To keep them, use the download buttons (a `.zip` with all the planned weeks, or one `.json` per week) and copy the files into `data/history/`.

## Structure

```
library/        Project functions: models, loader (read JSON), graph (bipartite graph),
                solver (matching), writer (save weeks), planner (plan a range of weeks), utils
test/           Unit tests (pytest): <module>/<function>/testX/ with a test file and its dummy data
data/           The data used by the app and main.py (for now, simulated data):
  source/       lines.json, operators.json (master data);
                demands.json, availabilities.json (weekly data, keyed by ISO week)
  history/      Planned weeks, one JSON per week (written by the solver, read back for later weeks)
  backup/1, 2, 3  A larger simulated data set (6 lines, 65 operators) to play and test with
                (use one as the data folder: --data-dir data/backup/1, or the app's "Data folder" field)
main.py         Command line entry point (plan_weeks)
app.py          Web front end (Streamlit)
start_app.bat   Windows: double-click to start the web front end (uses uv)
```

## Usage

```bash
pip install -r requirements.txt
```

Plan a range of weeks and save them to `data/history/`:

```bash
python main.py --start-year 2027 --start-week 5 --end-year 2027 --end-week 8
```

Options: `--data-dir`, `--maximize matches|weight`, `--overwrite`, and one option per edge weight (see `python main.py --help`).

Or use the web front end (menu: **Plan** - Plan assignments, Modify assignments; **View** - View assignments, View source data, View operator rotation, View line rotation):

```bash
streamlit run app.py
```

On Windows with [uv](https://docs.astral.sh/uv/), double-click `start_app.bat` (or run the same command it uses):

```bash
uv run --python 3.12 --with-requirements requirements.txt streamlit run app.py
```

To go back to the starting point locally, remove the planned weeks that are not in git (the first command only lists them):

```bash
git clean -n data/history
```

```bash
git clean -f data/history
```

Run the tests:

```bash
python -m pytest -v -s
```

The whole suite takes about 2.5 minutes because of the stress test in `test/planner/plan_weeks/test7/` (1000 operators, 100 weeks planned). Its planned weeks stay in that test's `data/history/`; to look at them in the app, use `test/planner/plan_weeks/test7/data` as data folder. Its data can be regenerated with:

```bash
python test/planner/plan_weeks/test7/generate_data.py
```
