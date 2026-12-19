"""Import graph metrics: edges, cycles (Tarjan SCC), package rollup."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Graph:
    nodes: set[str] = field(default_factory=set)
    edges: set[tuple[str, str]] = field(default_factory=set)  # (from, to)
    external: set[tuple[str, str]] = field(default_factory=set)  # (file, package)

    def add_edge(self, src: str, dst: str) -> None:
        self.nodes.add(src)
        self.nodes.add(dst)
        self.edges.add((src, dst))

    def add_external(self, src: str, package: str) -> None:
        self.nodes.add(src)
        self.external.add((src, package))


def tarjan_scc(graph: Graph) -> list[list[str]]:
    """Iterative Tarjan strongly-connected components (no recursion limit)."""
    index_of: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    counter = [0]
    sccs: list[list[str]] = []

    for start in graph.nodes:
        if start in index_of:
            continue
        work: list[tuple[str, int]] = [(start, 0)]
        while work:
            node, pi = work[-1]
            if pi == 0:
                index_of[node] = low[node] = counter[0]
                counter[0] += 1
                stack.append(node)
                on_stack.add(node)
            recursed = False
            neighbors = [v for (u, v) in graph.edges if u == node]
            for i in range(pi, len(neighbors)):
                w = neighbors[i]
                if w not in index_of:
                    work[-1] = (node, i + 1)
                    work.append((w, 0))
                    recursed = True
                    break
                elif w in on_stack:
                    low[node] = min(low[node], index_of[w])
            if recursed:
                continue
            if low[node] == index_of[node]:
                scc = []
                while True:
                    w = stack.pop()
                    on_stack.discard(w)
                    scc.append(w)
                    if w == node:
                        break
                sccs.append(scc)
            work.pop()
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[node])
    return sccs


def find_cycles(graph: Graph) -> list[list[str]]:
    """Cycles = SCCs of size > 1, plus self-loops."""
    cycles = []
    for scc in tarjan_scc(graph):
        if len(scc) > 1:
            cycles.append(sorted(scc))
        elif len(scc) == 1 and (scc[0], scc[0]) in graph.edges:
            cycles.append(scc)
    return sorted(cycles, key=lambda c: -len(c))


def package_of(path: str) -> str:
    """Monorepo-aware grouping: apps/x, packages/x, modules/x as unit; else the
    first path segment; root files -> '(root)'."""
    parts = path.replace("\\", "/").split("/")
    if parts[0] in ("apps", "packages", "modules", "tooling") and len(parts) > 1:
        return f"{parts[0]}/{parts[1]}"
    return parts[0] if len(parts) > 1 else "(root)"


def package_graph(graph: Graph) -> tuple[set[str], set[tuple[str, str]]]:
    nodes, edges = set(), set()
    for src, dst in graph.edges:
        ps, pd = package_of(src), package_of(dst)
        nodes.update((ps, pd))
        if ps != pd:
            edges.add((ps, pd))
    return nodes, edges