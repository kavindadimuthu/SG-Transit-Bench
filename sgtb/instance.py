"""Load SG-Transit-Bench instances and route sets."""
from dataclasses import dataclass, field
from pathlib import Path
import json
import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import shortest_path


@dataclass
class Instance:
    name: str
    path: Path
    nodes: pd.DataFrame          # local node index = row position
    links: pd.DataFrame          # undirected links i<j with time_s
    meta: dict
    _drive: np.ndarray = field(default=None, repr=False)
    _hourly: pd.DataFrame = field(default=None, repr=False)

    @property
    def n(self):
        return len(self.nodes)

    @property
    def street_times_s(self):
        """n x n link times in seconds (inf where no link, 0 on the diagonal)."""
        T = np.full((self.n, self.n), np.inf)
        T[self.links.i, self.links.j] = self.links.time_s
        T[self.links.j, self.links.i] = self.links.time_s
        np.fill_diagonal(T, 0)
        return T

    @property
    def drive_times_s(self):
        """All-pairs shortest travel times over the street graph (same as Floyd-Warshall in
        Holliday et al.'s code)."""
        if self._drive is None:
            L = self.links
            A = csr_matrix((L.time_s, (L.i, L.j)), shape=(self.n, self.n))
            self._drive = shortest_path(A, method="D", directed=False)
        return self._drive

    @property
    def hourly(self):
        """Hourly OD base table (day_type, hour, o, d, trips_month); see sgtb.od."""
        if self._hourly is None:
            from .od import read_hourly   # imported here so `python -m sgtb.od` runs cleanly
            self._hourly = read_hourly(self.path)
        return self._hourly

    @property
    def days(self):
        """Days of each day type in the source month, e.g. {'weekday': 22, 'weekend': 8}."""
        return self.meta["demand"]["days"]

    def demand(self, window=None, unit="per_day"):
        """n x n OD matrix for a window: a period name such as 'weekday_am_peak', or
        'weekday:06-10' (see sgtb.od). Default: weekday daily, trips per day."""
        from .od import od_matrix
        return od_matrix(self, window, unit)

    def hourly_stack(self, day_type="weekday", unit="per_day", merge_night=False):
        """(24, n, n) array, one OD matrix per hour (20 steps with merge_night); see sgtb.od."""
        from .od import hourly_stack
        return hourly_stack(self, day_type, unit, merge_night)

    @property
    def periods(self):
        """Predefined window names with their statistics for this instance."""
        return list(self.meta["demand"]["periods"])

    def baseline_routes(self):
        return read_routes(self.path / "baseline_routes.txt")


def load_instance(path):
    path = Path(path)
    meta = json.loads((path / "instance.json").read_text())
    nodes = pd.read_csv(path / "nodes.csv", dtype={"stops": str})
    links = pd.read_csv(path / "links.csv")
    return Instance(meta["name"], path, nodes, links, meta)


def read_routes(path):
    """Routes: one per line, 0-based node indices separated by spaces or commas.
    Lines starting with '#' are ignored. A .pkl/.pt file saved by Holliday et al.'s code
    (a tensor of shape [n_routes, max_len] padded with -1) is also accepted."""
    path = Path(path)
    if path.suffix in (".pkl", ".pt"):
        import torch  # optional dependency
        t = torch.load(path, map_location="cpu")
        t = t.squeeze(0) if t.ndim == 3 else t
        return [[int(v) for v in r if v >= 0] for r in t.tolist()]
    routes = []
    for line in path.read_text().splitlines():
        line = line.split("#")[0].replace(",", " ").strip()
        if line:
            routes.append([int(v) for v in line.split()])
    return routes


def write_routes(path, routes, header=None):
    lines = [f"# {h}" for h in (header or [])]
    lines += [" ".join(map(str, r)) for r in routes]
    Path(path).write_text("\n".join(lines) + "\n")
