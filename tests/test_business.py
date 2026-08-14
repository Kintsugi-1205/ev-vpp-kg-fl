import numpy as np

from vpp_kg.business import build_business_report
from vpp_kg.rules import dispatch_from_forecast


def test_business_report_contains_provenance_and_feasible_dispatch():
    prediction = {"flexibility": np.ones((1, 2, 2, 2), dtype=np.float32)}
    dispatch = dispatch_from_forecast(np.ones((1, 2, 2), dtype=np.float32), prediction["flexibility"], np.full((1, 2, 2), 2.0, dtype=np.float32))
    report = build_business_report(graph={"nodes": 2}, prediction=prediction, dispatch=dispatch)
    assert report["schema_version"] == "kgv4-business-report-1.0"
    assert report["report_hash"]
    assert dispatch["valid"]
