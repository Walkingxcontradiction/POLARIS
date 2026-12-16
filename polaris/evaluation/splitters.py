"""Cross-validation splitters that respect spatial and temporal dependence.

Why this module exists
----------------------
Neighbouring grid cells share weather, share infrastructure and, because event
reports are smoothed over a radius, often share labels. Random k-fold
cross-validation puts a cell's immediate neighbours in the training set while
testing on the cell itself, which lets a flexible model score well by
interpolating rather than generalising. The resulting AUROC can be inflated by
a large margin, and the inflation grows with model flexibility, so random CV
also biases the *comparison* between a simple and a complex model.

:class:`BufferedSpatialBlockCV` prevents this by assigning contiguous blocks of
cells to folds and additionally excluding a buffer ring of cells around each
test block from training. The buffer is the part that is usually omitted and it
matters: without it, the cells immediately across a block boundary are still
near-duplicates of test cells.

:func:`leakage_report` quantifies what the splitter achieved, and that report is
attached to every evaluation result so a reader can verify the claim rather
than take it on trust.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterator, Sequence

import numpy as np

import config
from polaris.utilities.logging_setup import get_logger

log = get_logger("evaluation.splitters")


@dataclass
class BufferedSpatialBlockCV:
    """K-fold CV over contiguous spatial blocks with an exclusion buffer.

    Parameters
    ----------
    n_splits
        Number of folds. Blocks are assigned to folds in a way that balances
        both block count and positive count across folds.
    buffer_cells
        Width, in grid cells, of the ring around each test block whose cells
        are removed from the training set for that fold.
    shuffle
        Whether to randomise the block-to-fold assignment.
    """

    n_splits: int = config.N_SPATIAL_FOLDS
    buffer_cells: int = config.SPATIAL_BUFFER_CELLS
    shuffle: bool = True
    random_state: int = config.RANDOM_SEED
    min_test_positive: int = 3

    _diagnostics: dict[str, Any] = field(default_factory=dict, repr=False)

    def get_n_splits(self, *args: Any, **kwargs: Any) -> int:
        return self.n_splits

    def split(
        self,
        X: np.ndarray | None = None,
        y: np.ndarray | None = None,
        groups: np.ndarray | None = None,
        rows: np.ndarray | None = None,
        cols: np.ndarray | None = None,
    ) -> Iterator[tuple[np.ndarray, np.ndarray]]:
        """Yield (train_idx, test_idx) with buffered exclusion.

        ``groups`` are block ids. ``rows`` and ``cols`` are the grid coordinates
        of each sample and are required for the buffer: without them the
        splitter cannot tell which training cells are spatially adjacent to a
        test block, and it falls back to plain block CV with a warning.
        """
        if groups is None:
            raise ValueError("BufferedSpatialBlockCV requires block ids in `groups`")
        groups = np.asarray(groups, dtype=int)
        n = groups.size
        y_arr = np.zeros(n) if y is None else np.asarray(y, dtype=float).ravel()

        fold_of_block = self._assign_blocks_to_folds(groups, y_arr)

        have_coords = rows is not None and cols is not None
        if not have_coords and self.buffer_cells > 0:
            log.warning(
                "no row/col coordinates supplied, so the %d-cell exclusion buffer "
                "cannot be applied. Falling back to unbuffered block CV, which "
                "leaves adjacent cells across block boundaries in the training "
                "set and will be optimistically biased.",
                self.buffer_cells,
            )
        if have_coords:
            rows = np.asarray(rows, dtype=int)
            cols = np.asarray(cols, dtype=int)

        diags: list[dict[str, Any]] = []
        for f in range(self.n_splits):
            test_blocks = [b for b, fl in fold_of_block.items() if fl == f]
            test_mask = np.isin(groups, test_blocks)
            test_idx = np.flatnonzero(test_mask)
            if test_idx.size == 0:
                continue

            train_mask = ~test_mask
            n_buffered = 0
            if have_coords and self.buffer_cells > 0:
                tr = rows[test_idx]
                tc = cols[test_idx]
                # a training cell is excluded if it lies within the Chebyshev
                # buffer distance of any test cell
                buf = self.buffer_cells
                test_set = set(zip(tr.tolist(), tc.tolist()))
                excl = set()
                for r0, c0 in test_set:
                    for dr in range(-buf, buf + 1):
                        for dc in range(-buf, buf + 1):
                            excl.add((r0 + dr, c0 + dc))
                excl -= test_set
                if excl:
                    cand = np.flatnonzero(train_mask)
                    keys = list(zip(rows[cand].tolist(), cols[cand].tolist()))
                    drop = np.array([k in excl for k in keys], dtype=bool)
                    n_buffered = int(drop.sum())
                    train_mask[cand[drop]] = False

            train_idx = np.flatnonzero(train_mask)
            n_test_pos = int(y_arr[test_idx].sum())
            diags.append({
                "fold": f,
                "n_test_blocks": len(test_blocks),
                "n_train": int(train_idx.size),
                "n_test": int(test_idx.size),
                "n_buffered_out": n_buffered,
                "n_test_positive": n_test_pos,
                "n_train_positive": int(y_arr[train_idx].sum()),
                "test_positive_rate": round(float(y_arr[test_idx].mean()), 4),
                "underpowered": n_test_pos < self.min_test_positive,
            })
            if n_test_pos < self.min_test_positive:
                log.warning(
                    "fold %d has only %d positive test cells; metrics for this "
                    "fold will be unstable", f, n_test_pos,
                )
            yield train_idx, test_idx

        self._diagnostics = {
            "folds": diags,
            "n_splits": self.n_splits,
            "buffer_cells": self.buffer_cells if have_coords else 0,
            "buffer_applied": bool(have_coords and self.buffer_cells > 0),
            "total_buffered_out": sum(d["n_buffered_out"] for d in diags),
            "n_underpowered_folds": sum(1 for d in diags if d["underpowered"]),
        }

    def _assign_blocks_to_folds(
        self, groups: np.ndarray, y: np.ndarray
    ) -> dict[int, int]:
        """Balance folds on both block count and positive count."""
        blocks = np.unique(groups)
        pos = np.array([y[groups == b].sum() for b in blocks])
        order = np.argsort(-pos)
        if self.shuffle:
            rng = np.random.default_rng(self.random_state)
            # shuffle within positive-count ties so assignment is not degenerate
            noise = rng.random(blocks.size) * 1e-6
            order = np.argsort(-(pos + noise))

        # greedy: assign the next-heaviest block to the currently lightest fold
        load = np.zeros(self.n_splits)
        counts = np.zeros(self.n_splits)
        out: dict[int, int] = {}
        for i in order:
            f = int(np.lexsort((counts, load))[0])
            out[int(blocks[i])] = f
            load[f] += pos[i]
            counts[f] += 1
        return out

    @property
    def diagnostics(self) -> dict[str, Any]:
        return dict(self._diagnostics)


@dataclass
class TemporalHoldout:
    """Train on earlier events, test on later ones.

    For multi-event configurations only. With a single event window there is no
    temporal dimension to hold out, and :meth:`split` says so rather than
    inventing a split, because a temporal claim from single-event data would be
    unsupportable.
    """

    event_column: str = "event_key"
    n_test_events: int = 1

    def split(
        self, event_ids: Sequence[Any], event_order: Sequence[Any] | None = None
    ) -> Iterator[tuple[np.ndarray, np.ndarray]]:
        ids = np.asarray(event_ids)
        uniq = list(dict.fromkeys(event_order if event_order is not None else sorted(set(ids.tolist()))))
        if len(uniq) < 2:
            log.warning(
                "temporal holdout requires at least 2 events but got %d. No "
                "temporal validation is possible and none will be reported.",
                len(uniq),
            )
            return
        # yield the last n_test_events as test sets, most recent first, each with
        # all strictly-earlier events as training. At least one training event
        # must remain, so k never reaches 0.
        last = len(uniq) - 1
        first = max(last - self.n_test_events + 1, 1)
        for k in range(last, first - 1, -1):
            test_events = uniq[k:k + 1]
            train_events = uniq[:k]
            if not train_events:
                continue
            yield (
                np.flatnonzero(np.isin(ids, train_events)),
                np.flatnonzero(np.isin(ids, test_events)),
            )


def leakage_report(
    train_idx: np.ndarray,
    test_idx: np.ndarray,
    rows: np.ndarray,
    cols: np.ndarray,
    groups: np.ndarray | None = None,
) -> dict[str, Any]:
    """Quantify spatial proximity between a training and test split.

    Reports the minimum Chebyshev cell distance from any test cell to any
    training cell and the fraction of test cells with a training neighbour
    within one and two cells. A split with ``min_distance_cells`` of 0 shares
    cells; 1 means immediately adjacent and still leaky; 2 or more means the
    buffer did its job.
    """
    rows = np.asarray(rows, dtype=int)
    cols = np.asarray(cols, dtype=int)
    tr = set(zip(rows[train_idx].tolist(), cols[train_idx].tolist()))
    te = list(zip(rows[test_idx].tolist(), cols[test_idx].tolist()))

    if not tr or not te:
        return {"min_distance_cells": None, "note": "empty split"}

    overlap = sum(1 for k in te if k in tr)
    within1 = 0
    within2 = 0
    for r0, c0 in te:
        found1 = found2 = False
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                if (r0 + dr, c0 + dc) in tr:
                    found1 = True
                    break
            if found1:
                break
        for dr in range(-2, 3):
            for dc in range(-2, 3):
                if (r0 + dr, c0 + dc) in tr:
                    found2 = True
                    break
            if found2:
                break
        within1 += int(found1)
        within2 += int(found2)

    n_te = len(te)
    min_d = 0 if overlap else (1 if within1 else (2 if within2 else 3))
    out = {
        "n_train": int(len(tr)),
        "n_test": n_te,
        "n_identical_cells": overlap,
        "frac_test_with_train_neighbour_1cell": round(within1 / n_te, 4),
        "frac_test_with_train_neighbour_2cell": round(within2 / n_te, 4),
        "min_distance_cells": min_d,
        "min_distance_note": (
            "0 means train and test share cells (invalid). 1 means immediately "
            "adjacent cells remain in training (leaky). 2 or more means a buffer "
            "was applied and worked. The value is capped at 3 to keep this check "
            "cheap."
        ),
    }
    if groups is not None:
        groups = np.asarray(groups, dtype=int)
        out["n_shared_blocks"] = int(
            np.intersect1d(np.unique(groups[train_idx]), np.unique(groups[test_idx])).size
        )
    if overlap:
        out["verdict"] = "INVALID: train and test overlap"
    elif within1:
        out["verdict"] = "LEAKY: adjacent cells in training set; increase buffer_cells"
    else:
        out["verdict"] = "OK: no training cell within one cell of any test cell"
    return out
