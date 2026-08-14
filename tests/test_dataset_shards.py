from pathlib import Path

import numpy as np

from vpp_kg.data.stgnn import _aligned_matrix


def test_headerless_csv_shards_reconstruct_the_original_matrix(tmp_path: Path) -> None:
    header = "time,1001,1002\n"
    rows = [
        "2022-09-01T00:00:00,1,2\n",
        "2022-09-01T01:00:00,3,4\n",
        "2022-09-01T02:00:00,5,6\n",
    ]
    first = tmp_path / "volume.part-001.csv"
    second = tmp_path / "volume.part-002.csv"
    first.write_bytes((header + rows[0]).encode())
    second.write_bytes("".join(rows[1:]).encode())

    value, source = _aligned_matrix(
        tmp_path,
        ("volume.csv",),
        np.zeros((3, 2), dtype=np.float32),
        ["1001", "1002"],
    )

    assert source == "volume.csv shards"
    np.testing.assert_array_equal(value, np.asarray([[1, 2], [3, 4], [5, 6]], dtype=np.float32))
    assert b"".join(path.read_bytes() for path in (first, second)) == (header + "".join(rows)).encode()
