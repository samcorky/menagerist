"""Remaking the rows a backup leaves out, for the restorers that write tables."""

from app.modules.graph.adapters.persistence.node_points import rebuild_points

rebuild_derived_rows = rebuild_points
