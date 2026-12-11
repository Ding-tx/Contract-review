"""adp_eval_kit：评测运行器（docs/02-工程规范.md §10）。"""

from adp_eval_kit.metrics import (
    CaseResult,
    Metric,
    accuracy,
    mrr_at_k,
    p95_seconds,
    percentile,
    recall_at_k,
)
from adp_eval_kit.registry import Subset, register

__version__ = "0.1.0"

__all__ = [
    "CaseResult",
    "Metric",
    "Subset",
    "accuracy",
    "mrr_at_k",
    "p95_seconds",
    "percentile",
    "recall_at_k",
    "register",
]
