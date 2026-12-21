"""Pure DAG validation, cycle detection (Kahn's algorithm), and topological sorting."""

from collections import defaultdict, deque


class InvalidDAGError(ValueError):
    """Raised when a workflow graph is empty, malformed, or contains a cycle."""


def validate_and_sort_dag(
    node_keys: list[str],
    edges: list[tuple[str, str]],
) -> tuple[list[str], list[list[str]]]:
    """Validate a directed graph as a non-empty DAG and compute its topological levels.

    Returns:
        (topological_order, execution_levels) where each level contains nodes
        that have no unsatisfied dependencies on each other and can run in parallel.
    """
    if not node_keys:
        raise InvalidDAGError("Workflow must contain at least one node.")

    seen_nodes: set[str] = set()
    for key in node_keys:
        if not key or not key.strip():
            raise InvalidDAGError("Workflow node_key must not be blank.")
        if key in seen_nodes:
            raise InvalidDAGError(f"Duplicate workflow node_key '{key}'.")
        seen_nodes.add(key)

    adjacency: dict[str, list[str]] = defaultdict(list)
    in_degree: dict[str, int] = {key: 0 for key in node_keys}
    seen_edges: set[tuple[str, str]] = set()

    for parent, child in edges:
        if parent not in seen_nodes:
            raise InvalidDAGError(f"Dependency references unknown parent node '{parent}'.")
        if child not in seen_nodes:
            raise InvalidDAGError(f"Dependency references unknown child node '{child}'.")
        if parent == child:
            raise InvalidDAGError(f"Self-loop detected on node '{parent}'.")
        if (parent, child) in seen_edges:
            raise InvalidDAGError(f"Duplicate dependency edge '{parent}' -> '{child}'.")
        seen_edges.add((parent, child))
        adjacency[parent].append(child)
        in_degree[child] += 1

    # Kahn's algorithm producing deterministic level-by-level topological waves.
    current_level = deque(sorted(key for key, deg in in_degree.items() if deg == 0))
    execution_levels: list[list[str]] = []
    topo_order: list[str] = []

    while current_level:
        level_keys = list(current_level)
        current_level.clear()
        execution_levels.append(level_keys)
        topo_order.extend(level_keys)

        next_ready: list[str] = []
        for node in level_keys:
            for child in adjacency[node]:
                in_degree[child] -= 1
                if in_degree[child] == 0:
                    next_ready.append(child)
        current_level.extend(sorted(next_ready))

    if len(topo_order) != len(node_keys):
        cycle_nodes = sorted(key for key, deg in in_degree.items() if deg > 0)
        raise InvalidDAGError(
            f"Circular dependency detected involving nodes: {', '.join(cycle_nodes)}."
        )

    return topo_order, execution_levels


def compute_auto_layout(
    execution_levels: list[list[str]],
    *,
    x_spacing: float = 280.0,
    y_spacing: float = 140.0,
) -> dict[str, tuple[float, float]]:
    """Assign deterministic React Flow (x, y) coordinates from topological levels."""
    positions: dict[str, tuple[float, float]] = {}
    for layer_idx, level in enumerate(execution_levels):
        for row_idx, node_key in enumerate(level):
            positions[node_key] = (layer_idx * x_spacing, row_idx * y_spacing)
    return positions
