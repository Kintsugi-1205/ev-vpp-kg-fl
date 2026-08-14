from .legacy import LegacyKGAdapter, load_legacy_kg
from .stgnn import (
    STData,
    TemporalWindowDataset,
    WindowScaler,
    load_st_data,
    make_window_starts,
    make_windows,
    split_window_starts,
)
from .events import TemporalEventStore


def canonicalize_dataset(*args, **kwargs):
    """Lazy import to keep graph builders independent from dataset orchestration."""
    from .canonical import canonicalize_dataset as _canonicalize_dataset

    return _canonicalize_dataset(*args, **kwargs)

__all__ = [
    "LegacyKGAdapter", "STData", "TemporalEventStore", "WindowScaler", "TemporalWindowDataset",
    "canonicalize_dataset", "load_legacy_kg", "load_st_data", "make_window_starts", "make_windows",
    "split_window_starts",
]
