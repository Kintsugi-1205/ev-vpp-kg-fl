"""Fabric-style ledger anchor compatibility adapter.

Provides a Hyperledger-Fabric-shaped anchoring surface while delegating the
actual tamper-evident storage to the local Merkle block ledger. This keeps the
payload contract stable for a future Fabric gateway without blocking local use.

后端开关（``LEDGER_BACKEND`` 环境变量，``make_ledger_anchor`` 工厂统一派发）：
- 未设 / ``local``：``FabricStyleLedgerAnchor``（本地 Merkle 委托，离线可验证）；
- ``fabric``：``FabricGatewayAnchor``（真实 Fabric Gateway，需 ``fabric-gateway`` SDK
  + MSP 身份 + chaincode 部署；本地 Merkle 仍双写做链下快照）。
"""
from __future__ import annotations

import hashlib
import os

from carbon_trust.trust.ledger.anchor import BlockLedgerAnchor


class FabricStyleLedgerAnchor:
    def __init__(
        self,
        ledger_path: str,
        *,
        channel_name: str = "carbon-traceability",
        chaincode_name: str = "carbon-footprint",
    ):
        self._delegate = BlockLedgerAnchor(ledger_path)
        self._channel = channel_name
        self._chaincode = chaincode_name

    def anchor(self, payload_hashes: list, timestamp: str) -> dict:
        info = self._delegate.anchor(payload_hashes, timestamp)
        tx_seed = f"{self._channel}|{self._chaincode}|{info['block_hash']}|{timestamp}"
        tx_id = hashlib.sha256(tx_seed.encode()).hexdigest()[:32]
        return {
            **info,
            "backend": "fabric_compat",
            "channel": self._channel,
            "chaincode": self._chaincode,
            "tx_id": tx_id,
        }


class FabricGatewayAnchor:
    """经 Fabric Gateway 提交 chaincode，把批次 Merkle root 上链存证。

    生产后端：本地 Merkle 仍先成块（链下快照），再把 ``merkle_root`` 经
    ``AnchorBatch(root, ts)`` chaincode 上链锚定。验证方可独立 query 链上
    root 与本地块对比（双重可验证）。

    依赖：``fabric-gateway`` Python SDK（``pip install fabric-gateway``）+
    各 Org MSP 身份 + chaincode 已部署到 ``carbon-traceability`` 通道。
    任一缺失 → 构造时抛 ``RuntimeError`` 提示部署未就绪。
    """

    def __init__(
        self,
        ledger_path: str,
        *,
        endpoint: str,
        msp_id: str,
        cert_path: str,
        key_path: str,
        tls_root_cert: str,
        channel: str = "carbon-traceability",
        chaincode: str = "carbon-footprint",
    ):
        try:
            import fabric_gateway  # noqa: F401  类型在 _submit_onchain 内部用
        except ImportError as e:
            raise RuntimeError(
                "fabric-gateway SDK 未安装：pip install fabric-gateway，"
                "并完成 MSP 身份与 chaincode 部署后重试。"
            ) from e
        # 本地 Merkle 双写：链下快照 + 上链 root，便于事后核对
        self._delegate = BlockLedgerAnchor(ledger_path)
        self._cfg = dict(
            endpoint=endpoint,
            msp_id=msp_id,
            cert_path=cert_path,
            key_path=key_path,
            tls_root_cert=tls_root_cert,
            channel=channel,
            chaincode=chaincode,
        )

    def anchor(self, payload_hashes: list, timestamp: str) -> dict:
        info = self._delegate.anchor(payload_hashes, timestamp)  # 本地成块
        tx_id = self._submit_onchain(info["merkle_root"], timestamp)
        return {
            **info,
            "backend": "fabric_gateway",
            "channel": self._cfg["channel"],
            "chaincode": self._cfg["chaincode"],
            "tx_id": tx_id,
        }

    def _submit_onchain(self, merkle_root: str, timestamp: str) -> str:
        """提交 AnchorBatch(root, ts) 到 chaincode，返回 transaction_id。"""
        from fabric_gateway import connect  # 实际部署环境的 SDK 入口

        with connect(
            endpoint=self._cfg["endpoint"],
            msp_id=self._cfg["msp_id"],
            cert_path=self._cfg["cert_path"],
            key_path=self._cfg["key_path"],
            tls_root_cert=self._cfg["tls_root_cert"],
        ) as gw:
            contract = gw.get_contract(self._cfg["channel"], self._cfg["chaincode"])
            resp = contract.submit("AnchorBatch", args=[merkle_root, timestamp])
            return resp.transaction_id


def make_ledger_anchor(ledger_path: str):
    """账本锚定后端工厂（``LEDGER_BACKEND`` 选择 fabric / local）。

    - ``LEDGER_BACKEND=fabric``：``FabricGatewayAnchor``（需 SDK + MSP + chaincode）；
    - 其他 / 未设：``FabricStyleLedgerAnchor``（本地 Merkle 委托，默认）。
    """
    backend = os.environ.get("LEDGER_BACKEND", "local").lower()
    if backend == "fabric":
        required = (
            "FABRIC_ENDPOINT",
            "FABRIC_MSP_ID",
            "FABRIC_CERT",
            "FABRIC_KEY",
            "FABRIC_TLS_ROOT",
        )
        missing = [v for v in required if not os.environ.get(v)]
        if missing:
            raise RuntimeError(
                f"LEDGER_BACKEND=fabric 但缺少环境变量：{missing}。"
                "未配置时移除 LEDGER_BACKEND 走本地 Merkle 即可。"
            )
        return FabricGatewayAnchor(
            ledger_path,
            endpoint=os.environ["FABRIC_ENDPOINT"],
            msp_id=os.environ["FABRIC_MSP_ID"],
            cert_path=os.environ["FABRIC_CERT"],
            key_path=os.environ["FABRIC_KEY"],
            tls_root_cert=os.environ["FABRIC_TLS_ROOT"],
        )
    return FabricStyleLedgerAnchor(ledger_path)


__all__ = [
    "FabricStyleLedgerAnchor",
    "FabricGatewayAnchor",
    "make_ledger_anchor",
]
