"""A drivable road network as flat arrays: which roads a flood closes, the way around, and which to reopen first.

A big city has ~400,000 road points. As Python graph objects that takes over 1 GB, more than a free server has; as
arrays it is a few tens of MB, and SciPy's compiled Dijkstra answers in well under a second.
"""

from __future__ import annotations

from array import array
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import shapely
from scipy.sparse import coo_matrix, csr_matrix
from scipy.sparse.csgraph import connected_components, dijkstra
from scipy.spatial import cKDTree
from shapely.geometry import mapping
from shapely.ops import linemerge

from app.errors import AnalysisError
from app.services.http import iter_items

EARTH_M = 6_371_009.0
M_PER_DEG = np.pi / 180 * EARTH_M
MAX_WAYS, MAX_POINTS = 400_000, 1_000_000  # Greater Mumbai has 58,000 and 336,000, Delhi 166,000 and 754,000
FORWARD, BACKWARD = {"yes", "true", "1"}, {"-1", "reverse"}


@dataclass
class Roads:
    """Directed road segments u -> v between points, sorted by (u, v), so segment i is also entry i of the CSR matrix."""

    x: np.ndarray
    y: np.ndarray
    u: np.ndarray
    v: np.ndarray
    length: np.ndarray  # metres
    way: np.ndarray  # the OSM way each segment belongs to, an index into names
    names: list[str]

    @property
    def n(self) -> int:
        return len(self.x)

    def distances(self, source: int, weight: np.ndarray | None = None,
                  open_: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray]:
        """Cost from `source` to every point (inf = no way there) and the point before it on the best route."""
        w = self.length if weight is None else weight
        keep = np.ones(len(self.u), bool) if open_ is None else open_
        indptr = np.concatenate(([0], np.cumsum(np.bincount(self.u[keep], minlength=self.n))))
        graph = csr_matrix((w[keep], self.v[keep], indptr), shape=(self.n, self.n))
        return dijkstra(graph, indices=source, return_predecessors=True)

    def nearest(self, lon, lat, among: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray]:
        """The road point nearest each position, and how many metres away it is."""
        ids = np.arange(self.n) if among is None else among
        k = np.cos(np.radians(float(np.mean(self.y))))
        d, i = cKDTree(np.column_stack((self.x[ids] * k, self.y[ids]))).query(
            np.column_stack((np.atleast_1d(lon) * k, np.atleast_1d(lat))))
        return ids[i], d * M_PER_DEG

    def flooded(self, flood: Any) -> np.ndarray:
        """Which segments touch the flood."""
        w, s, e, n = flood.bounds
        x1, x2, y1, y2 = self.x[self.u], self.x[self.v], self.y[self.u], self.y[self.v]
        near = np.flatnonzero((np.minimum(x1, x2) <= e) & (np.maximum(x1, x2) >= w)
                              & (np.minimum(y1, y2) <= n) & (np.maximum(y1, y2) >= s))
        out = np.zeros(len(self.u), bool)
        shapely.prepare(flood)
        for part in np.array_split(near, len(near) // 50_000 + 1):  # in parts: shapes are far bigger than numbers
            ends = np.stack((np.column_stack((x1[part], y1[part])), np.column_stack((x2[part], y2[part]))), axis=1)
            if len(part):
                out[part] = shapely.intersects(flood, shapely.linestrings(ends))
        return out

    def main_part(self, open_: np.ndarray | None = None) -> np.ndarray:
        """The points of the largest piece in which every point can be driven to from every other, using only `open_`
        segments. Routes must start here: from a one-way stub at the edge of the map nothing can be reached."""
        open_ = np.ones(len(self.u), bool) if open_ is None else open_
        m = coo_matrix((np.ones(int(open_.sum()), np.int8), (self.u[open_], self.v[open_])), shape=(self.n, self.n))
        _, label = connected_components(m, directed=True, connection="strong")
        return np.flatnonzero(label == np.bincount(label).argmax())

    def one_way_round(self, segments: np.ndarray) -> np.ndarray:
        """`segments` with each two-way street counted once."""
        a, b = np.minimum(self.u[segments], self.v[segments]), np.maximum(self.u[segments], self.v[segments])
        return segments[np.unique(a.astype(np.int64) * self.n + b, return_index=True)[1]]

    def by_way(self, segments: np.ndarray) -> list[np.ndarray]:
        """`segments` split into one group per street."""
        segments = segments[np.argsort(self.way[segments], kind="stable")]
        return np.split(segments, np.flatnonzero(np.diff(self.way[segments])) + 1) if len(segments) else []

    def segments_on(self, path: list[int]) -> np.ndarray:
        """The segments a route of points runs along."""
        p = np.asarray(path, np.int64)
        return np.searchsorted(self.u.astype(np.int64) * self.n + self.v, p[:-1] * self.n + p[1:])

    def line(self, path: Iterable[int]) -> dict[str, Any]:
        return {"type": "LineString", "coordinates": [[round(float(self.x[i]), 6), round(float(self.y[i]), 6)] for i in path]}

    def shape(self, segments: np.ndarray) -> dict[str, Any]:
        """Segments joined into as few lines as possible, as GeoJSON."""
        ends = [self.line(pair)["coordinates"] for pair in zip(self.u[segments], self.v[segments], strict=True)]
        return mapping(linemerge(ends) if len(ends) > 1 else shapely.LineString(ends[0]))


def route(before: np.ndarray, target: int) -> list[int]:
    """The points from the source to `target`, from the `before` array that `distances` returns."""
    path = [int(target)]
    while (p := int(before[path[-1]])) >= 0:
        path.append(p)
    return path[::-1]


UNNAMED = "an unnamed"


def _name(tags: dict[str, Any]) -> str:
    kind = str(tags.get("highway") or "road").removesuffix("_link").replace("_", " ")
    generic = {"unclassified": "minor road", "road": "road", "living street": "street"}.get(kind, f"{kind} road")
    return str(tags.get("name:en") or tags.get("name") or tags.get("ref") or f"{UNNAMED} {generic}")[:120]


def read(path: Path) -> Roads | None:
    """The largest connected road network in an Overpass reply, or None when it holds no roads.

    Reads one element at a time, and raises ValueError for anything malformed: the file may come from a browser."""
    ids, xs, ys = array("q"), array("d"), array("d")
    refs, ref_way, direction, names, seen = array("q"), array("i"), array("b"), [], {}
    try:
        for el in iter_items(path, "elements", max_item=4 << 20):
            if el["type"] == "node":
                ids.append(el["id"])
                xs.append(el["lon"])
                ys.append(el["lat"])
            elif el["type"] == "way":
                tags = el.get("tags") or {}
                one = tags.get("oneway")
                direction.append(-1 if one in BACKWARD else 1 if one in FORWARD or tags.get("junction") == "roundabout" else 0)
                refs.extend(el["nodes"])
                ref_way.extend([len(names)] * len(el["nodes"]))
                name = _name(tags)
                names.append(seen.setdefault(name, name))  # one copy of each name: a city has thousands of "minor road"
            if len(names) > MAX_WAYS or max(len(ids), len(refs) // 2) > MAX_POINTS:
                raise AnalysisError("too_many_roads", "This area has more roads than one run can handle. Choose a smaller "
                                                      "place, such as one city district.")
    except (KeyError, TypeError, AttributeError, OverflowError) as exc:
        raise ValueError(f"not a road network: {exc!r}") from exc

    del seen
    # A big city must fit beside the rest of the app in 512 MB: read the arrays in place, and keep indexes at 32 bits.
    node, x, y = np.frombuffer(ids, np.int64), np.frombuffer(xs), np.frombuffer(ys)
    if not (np.all(np.abs(x) <= 180) and np.all(np.abs(y) <= 90)):  # also false for NaN
        raise ValueError("coordinates out of range")
    node, first = np.unique(node, return_index=True)
    x, y = x[first], y[first]
    del ids, xs, ys
    ref, ref_way = np.frombuffer(refs, np.int64), np.frombuffer(ref_way, np.int32)
    if not len(node) or len(ref) < 2:
        return None
    at = np.minimum(np.searchsorted(node, ref), len(node) - 1).astype(np.int32)
    known = node[at] == ref
    pair = (ref_way[:-1] == ref_way[1:]) & known[:-1] & known[1:] & (at[:-1] != at[1:])
    a, b, w = at[:-1][pair], at[1:][pair], ref_way[:-1][pair]
    del ref, at, known, pair, refs, ref_way
    d = np.frombuffer(direction, np.int8)[w]
    u, v = np.concatenate((a[d >= 0], b[d <= 0])), np.concatenate((b[d >= 0], a[d <= 0]))
    way = np.concatenate((w[d >= 0], w[d <= 0]))
    del a, b, w, d
    if not len(u):
        return None

    _, label = connected_components(coo_matrix((np.ones(len(u), np.int8), (u, v)), shape=(len(node),) * 2), directed=False)
    keep = label == np.bincount(label).argmax()
    x, y, new = x[keep], y[keep], np.cumsum(keep, dtype=np.int32) - 1
    inside = keep[u]
    u, v, way = new[u[inside]], new[v[inside]], way[inside]
    first = np.unique(u.astype(np.int64) * len(x) + v, return_index=True)[1]  # sorts by (u, v) and drops duplicated segments
    u, v, way = u[first], v[first], way[first]

    p1, p2 = np.radians(y[u]), np.radians(y[v])
    h = np.sin((p2 - p1) / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(np.radians(x[v] - x[u]) / 2) ** 2
    length = np.maximum(2 * EARTH_M * np.arcsin(np.sqrt(h)), 0.01)  # never 0: SciPy may read 0 as "no road"
    return Roads(x, y, u, v, length, way, names)


MAX_STEPS = 5
SHORT_M = 250.0  # shorter stretches count as this long, so a 5 m puddle doesn't outrank a road serving six hospitals


def reopen_first(roads: Roads, hub: int, closed: np.ndarray, stranded: dict[str, int]) -> list[dict[str, Any]]:
    """Which flooded stretches to clear first to reconnect `stranded` ({facility id: road point}) with `hub`.

    For each facility, finds the route with the least flooded road on it. Then repeatedly picks the stretch that
    reconnects the most facilities per flooded kilometre, given what is already cleared."""
    dry_is_cheap = np.where(closed, roads.length, roads.length / 1000)
    cost, before = roads.distances(hub, dry_is_cheap)
    needs: dict[str, frozenset[int]] = {}
    for fid, point in stranded.items():
        if np.isfinite(cost[point]):
            on = roads.segments_on(route(before, point))
            needs[fid] = frozenset(on[closed[on]].tolist())
    needs = {f: s for f, s in needs.items() if s}
    metres = lambda segs: float(roads.length[list(segs)].sum())  # noqa: E731

    steps: list[dict[str, Any]] = []
    while needs and len(steps) < MAX_STEPS:
        options = [(stretch, [f for f, s in needs.items() if s <= stretch]) for stretch in set(needs.values())]
        stretch, back = max(options, key=lambda o: (len(o[1]) / max(metres(o[0]), SHORT_M), -metres(o[0]), sorted(o[1])))
        segs = np.array(sorted(stretch))
        by_name: dict[str, float] = {}
        for i in segs:
            name = roads.names[roads.way[i]]
            by_name[name] = by_name.get(name, 0) + float(roads.length[i])
        longest = roads.u[max(segs, key=lambda i: roads.length[i])]  # somewhere on it, for the map to fly to
        longest_first = sorted(by_name, key=by_name.get, reverse=True)
        named = [n for n in longest_first if not n.startswith(UNNAMED)]
        steps.append({"roads": named[:3] or longest_first[:1], "flooded_m": round(metres(stretch)),
                      "lat": round(float(roads.y[longest]), 6), "lon": round(float(roads.x[longest]), 6),
                      "reconnects": back, "geometry": roads.shape(segs)})
        needs = {f: s - stretch for f, s in needs.items() if f not in back}
    return steps
