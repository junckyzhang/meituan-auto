"""Personal canvas layout validation. Business relationships are never editable here."""

import math
from backend.app.domain import DomainError


def visible_nodes(overview):
    nodes = {}
    for collection, kind in (("operators", "operator"), ("physical_stores", "physical"),
                             ("channel_stores", "channel"), ("agents", "agent")):
        for item in overview[collection]:
            nodes[kind + ":" + str(item["id"])] = kind
    return nodes


def finite(value, low, high):
    return (not isinstance(value, bool) and isinstance(value, (int, float))
            and low <= value <= high and math.isfinite(value))


def validate_layout(layout, allowed):
    if not isinstance(layout, dict) or set(layout) != {"positions", "collapsed", "viewport"}:
        raise DomainError("INVALID_LAYOUT", "画布格式不正确")
    positions, collapsed, viewport = layout["positions"], layout["collapsed"], layout["viewport"]
    if not isinstance(positions, dict) or len(positions) > 5000:
        raise DomainError("INVALID_LAYOUT", "画布节点数量超出限制")
    for key, point in positions.items():
        if key not in allowed:
            raise DomainError("CANVAS_SCOPE_CHANGED", "门店范围已变化，请重新加载画布", 409)
        if (not isinstance(point, dict) or set(point) != {"x", "y"}
                or not all(finite(point[axis], -1000000, 1000000) for axis in ("x", "y"))):
            raise DomainError("INVALID_LAYOUT", "节点坐标无效")
    if (not isinstance(collapsed, list) or len(collapsed) > 1000
            or any(not isinstance(key, str) for key in collapsed)
            or len(set(collapsed)) != len(collapsed)):
        raise DomainError("INVALID_LAYOUT", "折叠分组无效")
    if any(allowed.get(key) != "physical" for key in collapsed):
        raise DomainError("CANVAS_SCOPE_CHANGED", "只能折叠当前范围内的实体门店", 409)
    if (not isinstance(viewport, dict) or set(viewport) != {"x", "y", "zoom"}
            or not finite(viewport["x"], -1000000, 1000000)
            or not finite(viewport["y"], -1000000, 1000000)
            or not finite(viewport["zoom"], 0.12, 2)):
        raise DomainError("INVALID_LAYOUT", "画布视角无效")
    return layout


def filter_layout(layout, allowed):
    """Never disclose stale references after access to a store has been revoked."""
    return {"positions": {key: value for key, value in layout.get("positions", {}).items() if key in allowed},
            "collapsed": [key for key in layout.get("collapsed", []) if allowed.get(key) == "physical"],
            "viewport": layout.get("viewport", {"x": 50, "y": 50, "zoom": 0.8})}
