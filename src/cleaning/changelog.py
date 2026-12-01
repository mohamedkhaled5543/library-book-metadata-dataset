"""Cleaning change log + rejected-row collector (feeds reports/cleaning_changelog.csv)."""
import pandas as pd

COLUMNS = ["step", "source", "column", "rule", "rows_affected", "before_example", "after_example"]


class ChangeLog:
    def __init__(self):
        self.rows = []
        self._step = 0

    def add(self, source, column, rule, rows_affected, before="", after=""):
        self._step += 1
        self.rows.append({
            "step": self._step, "source": source, "column": column, "rule": rule,
            "rows_affected": int(rows_affected),
            "before_example": "" if before is None else str(before)[:120],
            "after_example": "" if after is None else str(after)[:120],
        })

    def to_frame(self) -> pd.DataFrame:
        return pd.DataFrame(self.rows, columns=COLUMNS)


def first_example(before: pd.Series, after: pd.Series, mask):
    """Return (before, after) of the first row where mask is True, for the change-log example."""
    idx = mask[mask].index
    if len(idx) == 0:
        return "", ""
    i = idx[0]
    return before.loc[i], after.loc[i]
