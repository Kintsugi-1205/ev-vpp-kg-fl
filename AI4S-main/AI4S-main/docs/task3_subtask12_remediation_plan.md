# 建设任务三(子任务1&2)问题修复方案与实施手册

> 配套文档:`docs/task3_subtask12_product_report.md`(第 5 章问题诊断)。
> 本手册对报告第 5 章逐条给出**定位 → 修复代码/配置 → 实施步骤 → 验证方法 → 对应考核指标**。
> 处理优先级:**安全(P0) > 性能(P1) > 结构/功能(P2)**。
> 所有行号基于当前工作区实测;修复代码为建议实现,尚未落盘业务源码,落地前请按"实施步骤"逐项 review。

## 0. 优先级总览

| 编号 | 问题 | 严重度 | 类别 | 主文件 | 落地成本 |
|------|------|--------|------|--------|----------|
| S1 | HMAC 对称密钥硬编码 | P0 | 安全 | `carbon_trust/trust/signed_assertion.py` | 小(即时)/ 中(PKI) |
| S2 | Fabric 为本地模拟 | P0 | 安全 | `carbon_trust/trust/ledger/fabric_anchor.py` | 大 |
| S3 | 外部 API 关闭 SSL 校验 | P0 | 安全 | `infrastructure/data_sources/nasa_weather.py` | 小 |
| P1 | JSONL 全量扫描 | P1 | 性能 | `points_ledger.py` / `anti_double_count.py` | 中 |
| P2 | ZK 计算偏重 | P1 | 性能 | `carbon_trust/trust/zkp/` | 中/大 |
| F1 | CI 预测层硬编码查表 | P2 | 结构 | `ev_charging/recsys/ci_forecast.py` | 中 |
| F2 | 行程闭环模拟核算 | P2 | 结构 | `api/trip_api.py` | 中 |
| F3 | 额外性基线口径不一致 | P2 | 结构 | `carbon_trust/credit/additionality.py` | 小 |

处置节奏建议:S1(即时硬化)、S3、F3 当周可完成;S1(PKI)、P1、F1、F2 纳入短期(1-3 月);S2、P2 纳入中期(3-6 月,生产化)。

---

# 一、安全问题(P0)

## S1 HMAC 对称密钥硬编码

**定位**:`carbon_trust/trust/signed_assertion.py`

- `_get_signing_key()` L26-L36:缺省 `LCA_SIGNING_KEY` 时降级为固定密钥 `hashlib.sha256(b"vpp-ev-lca-trust-layer-v4")`(L35)。
- `sign_assertion()` L68 与 `verify_assertion()` L98 均以 `hmac.new(_get_signing_key(), ...)` 对称签名/验签。

**根因**:对称密钥 + 硬编码回退 ⇒ 任何知悉密钥者可伪造断言,不具备第三方可验证的抗抵赖性。

### 修复步骤一(即时硬化,当周):移除硬编码回退,失败即拒绝

将 L26-L36 的 `_get_signing_key` 替换为:

```python
def _get_signing_key() -> bytes:
    """从环境/KMS 获取 HMAC 密钥;缺省即失败,禁止使用硬编码开发密钥。"""
    key = os.environ.get("LCA_SIGNING_KEY", "")
    if not key:
        raise RuntimeError(
            "LCA_SIGNING_KEY 未配置:拒绝以硬编码开发密钥签名。"
            "请从 KMS/HSM 或部署密钥管理注入后重试。"
        )
    if len(key) < 32:
        raise ValueError("LCA_SIGNING_KEY 长度不足 32 字符,密钥强度不达标。")
    return key.encode()
```

同步在 `tests/conftest.py` 顶部加入(避免测试因缺省密钥失败,同时不回退硬编码):

```python
import os
os.environ.setdefault("LCA_SIGNING_KEY", "test-only-" + "0" * 32)
```

部署侧在 `env.local` / 运行环境注入真实密钥(勿入库):

```bash
export LCA_SIGNING_KEY="$(openssl rand -hex 32)"   # 由 KMS/HSM 下发,非明文入库
```

### 修复步骤二(生产目标,短期):迁移非对称签名(ECDSA/PKI)

新增 `carbon_trust/trust/pki_assertion.py`,私钥签名、公钥公开验证(依赖 `cryptography`):

```python
"""PKI(ECDSA-P256)签名断言 — 替代对称 HMAC,实现第三方可验证抗抵赖。"""
from __future__ import annotations
import os, hashlib
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, utils
from cryptography.exceptions import InvalidSignature


def _load_private_key():
    pem = os.environ.get("LCA_SIGNING_KEY_PEM")           # 由 KMS/HSM 注入
    if not pem:
        raise RuntimeError("LCA_SIGNING_KEY_PEM 未配置")
    return serialization.load_pem_private_key(pem.encode(), password=None)


def load_public_key_pem() -> str:
    """公开发布的验签公钥(可随断言分发/挂网站)。"""
    return os.environ["LCA_VERIFY_PUBKEY_PEM"]


def sign_payload(payload: str) -> str:
    digest = hashlib.sha256(payload.encode()).digest()
    sig = _load_private_key().sign(digest, ec.ECDSA(utils.Prehashed(hashes.SHA256())))
    return sig.hex()


def verify_payload(payload: str, signature_hex: str, pubkey_pem: str | None = None) -> bool:
    pub = serialization.load_pem_public_key((pubkey_pem or load_public_key_pem()).encode())
    digest = hashlib.sha256(payload.encode()).digest()
    try:
        pub.verify(bytes.fromhex(signature_hex),
                   digest, ec.ECDSA(utils.Prehashed(hashes.SHA256())))
        return True
    except InvalidSignature:
        return False
```

在 `signed_assertion.py` 中新增签名后端开关(默认 hmac,`LCA_SIG_BACKEND=pki` 切换),`sign_assertion` L68 与 `verify_assertion` L98 改为:

```python
_BACKEND = os.environ.get("LCA_SIG_BACKEND", "hmac")

def _sign(payload: str) -> str:
    if _BACKEND == "pki":
        from carbon_trust.trust.pki_assertion import sign_payload
        return sign_payload(payload)
    return hmac.new(_get_signing_key(), payload.encode(), hashlib.sha256).hexdigest()

def _verify(payload: str, signature: str) -> bool:
    if _BACKEND == "pki":
        from carbon_trust.trust.pki_assertion import verify_payload
        return verify_payload(payload, signature)
    return hmac.compare_digest(
        hmac.new(_get_signing_key(), payload.encode(), hashlib.sha256).hexdigest(),
        signature,
    )
```

> `SignedAssertion` 结构无需改字段;`signer_id` 建议携带公钥指纹便于验签方选钥。依赖:`cryptography>=42`(加入 `requirements.txt`)。

### 验证方法

```bash
# 1) 硬化后:未设密钥应拒绝签名(预期抛 RuntimeError)
python -c "import os; os.environ.pop('LCA_SIGNING_KEY',None); \
from carbon_trust.trust.signed_assertion import sign_assertion; \
sign_assertion('x', {}, 'test')"   # 应报错

# 2) 回归:信任层与断言测试
pytest tests/test_zk_assertion.py tests/test_v4_trust_credit.py -q

# 3) 安全基准
python benchmark/verify_blockchain_security.py
```

**考核指标**:碳效可信计算结果的可信背书;溯源完整度 ≥ 98%;支撑碳效可信计算知识产权。

---

## S2 Fabric 为本地模拟

**定位**:`carbon_trust/trust/ledger/fabric_anchor.py` L14-L37

- `FabricStyleLedgerAnchor.__init__` L22 委托 `BlockLedgerAnchor(ledger_path)`(本地 Merkle 块账本),`anchor()` L26-L36 仅拼装 `channel/chaincode/tx_id` 形态,**无真实 Fabric 网络**。
- 调用入口:`carbon_trust/trust/ledger/anchor.py` 的 `anchor_credit_records()` L28-L42 目前直连 `BlockLedgerAnchor`(L40)。

**根因**:缺少 MSP 身份、背书策略、排序服务与 chaincode 部署 ⇒ 无多方共识与外部不可篡改性。

### 修复方案:新增真实 Fabric Gateway 后端 + 后端工厂开关(保留本地作离线回退)

在 `fabric_anchor.py` 追加真实网关实现(依赖 `fabric-gateway`/`fabric-sdk-py`,契约与现有 `.anchor()` 完全一致):

```python
class FabricGatewayAnchor:
    """经 Fabric Gateway 提交 chaincode,把批次 Merkle root 上链存证。"""
    def __init__(self, ledger_path: str, *,
                 endpoint: str, msp_id: str, cert_path: str, key_path: str,
                 tls_root_cert: str, channel: str = "carbon-traceability",
                 chaincode: str = "carbon-footprint"):
        # 本地 Merkle 仍保留:先本地成块再上链锚定其 root(双重可验证)
        self._delegate = BlockLedgerAnchor(ledger_path)
        self._cfg = dict(endpoint=endpoint, msp_id=msp_id, cert_path=cert_path,
                         key_path=key_path, tls_root_cert=tls_root_cert,
                         channel=channel, chaincode=chaincode)

    def anchor(self, payload_hashes: list, timestamp: str) -> dict:
        info = self._delegate.anchor(payload_hashes, timestamp)   # 本地成块
        tx_id = self._submit_onchain(info["merkle_root"], timestamp)  # 上链锚定 root
        return {**info, "backend": "fabric_gateway",
                "channel": self._cfg["channel"], "chaincode": self._cfg["chaincode"],
                "tx_id": tx_id}

    def _submit_onchain(self, merkle_root: str, timestamp: str) -> str:
        from fabric_gateway import connect_gateway   # 部署时的真实 SDK 封装
        with connect_gateway(**self._cfg) as gw:
            contract = gw.get_contract(self._cfg["channel"], self._cfg["chaincode"])
            resp = contract.submit("AnchorBatch", args=[merkle_root, timestamp])
            return resp.transaction_id
```

在 `fabric_anchor.py` 末尾加后端工厂,由环境变量选择:

```python
import os

def make_ledger_anchor(ledger_path: str):
    """LEDGER_BACKEND=fabric 走真实网关,否则本地 Merkle(默认)。"""
    if os.environ.get("LEDGER_BACKEND") == "fabric":
        return FabricGatewayAnchor(
            ledger_path,
            endpoint=os.environ["FABRIC_ENDPOINT"],
            msp_id=os.environ["FABRIC_MSP_ID"],
            cert_path=os.environ["FABRIC_CERT"],
            key_path=os.environ["FABRIC_KEY"],
            tls_root_cert=os.environ["FABRIC_TLS_ROOT"],
        )
    return FabricStyleLedgerAnchor(ledger_path)
```

`anchor.py` 的 `anchor_credit_records()` L40 由 `anchor = BlockLedgerAnchor(ledger_path)` 改为经工厂获取:

```python
from carbon_trust.trust.ledger.fabric_anchor import make_ledger_anchor
anchor = make_ledger_anchor(ledger_path)
```

配套 chaincode(Go/Node,`AnchorBatch(root, ts)` 写 `PutState`、`QueryBatch(root)` 读),`fabric-samples/test-network` 起链、`peer chaincode deploy`。

### 实施步骤

1. 起 test-network(2 Org + Orderer),部署 `carbon-footprint` chaincode 至 `carbon-traceability` 通道。
2. 生成各 Org MSP 身份,配置 `FABRIC_*` 环境变量。
3. `pip install fabric-gateway` 并封装 `fabric_gateway.connect_gateway`。
4. 设 `LEDGER_BACKEND=fabric` 联调;默认(未设)仍走本地,保证离线可用。

### 验证方法

```bash
# 链上锚定后独立验证 Merkle root 一致
peer chaincode query -C carbon-traceability -n carbon-footprint \
  -c '{"Args":["QueryBatch","<merkle_root>"]}'
# 本地/链上双验证 + 篡改检测
python -m carbon_trust.trust.verify --receipt <receipt.json>
python benchmark/verify_blockchain_security.py
pytest tests/test_ledger_anchor.py tests/test_block_ledger.py tests/test_merkle.py -q
```

**考核指标**:"基于 Hyperledger Fabric 构建碳足迹存证链"生产化达成;溯源完整度 ≥ 98%。

---

## S3 外部 API 关闭 SSL 校验

**定位**:`infrastructure/data_sources/nasa_weather.py`

- L12 `urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)`;
- L38 `requests.get(url, timeout=20, verify=False)`。

**根因**:关闭证书校验 ⇒ 中间人可篡改气象数据源,污染 InputManifest 数据哈希溯源。

### 修复方案:启用证书校验(certifi CA)+ 源数据哈希双校验

`requirements.txt` 增加 `certifi>=2024.2.2`。文件头改动:

```python
# 删除 L10 的 import urllib3 与 L12 的 disable_warnings
import certifi
```

L38 改为:

```python
        response = requests.get(url, timeout=20, verify=certifi.where())
```

在 L52 返回前,对原始 CSV 文本记录 SHA-256 并写入溯源(供 InputManifest 记账):

```python
        import hashlib
        raw_hash = hashlib.sha256(response.content).hexdigest()
        df.attrs["source_sha256"] = raw_hash
        df.attrs["source_url"] = url
```

> 若企业网络需内网代理根证书,用 `verify="/path/to/corp-ca-bundle.pem"` 或设 `REQUESTS_CA_BUNDLE`,**不得**回退 `verify=False`。

### 验证方法

```bash
# 校验开启后仍可拉取(需联网)
python -c "from infrastructure.data_sources.nasa_weather import fetch_nasa_weather; \
d=fetch_nasa_weather(2025,6); print(None if d is None else (len(d), d.attrs.get('source_sha256')))"
# 物理模型回归不受影响
pytest tests/test_physical_models.py -q
```

**考核指标**:溯源完整度 ≥ 98%(数据源可信 + 哈希可追)。

---

# 二、性能问题(P1)

## P1 JSONL 全量扫描

**定位**:

- `carbon_trust/credit/points/points_ledger.py`:`read_all()` L86-L99 逐行解析;`_exists()` L110-L111 每次查重都 `read_all()` 全扫。
- `carbon_trust/credit/anti_double_count.py`:`check_duplicate()` L96-L107、`get_registered_credits()` L132-L139 逐行全扫。

**根因**:查重/汇总为 O(N),随记录增长退化,难支撑高并发实时结算(策略响应 < 5s)。

### 修复方案 A(轻量,进程内索引缓存):`points_ledger.py`

`__init__`(L41-L45)增加缓存字段;新增索引加载;`_exists` 改 O(1);`record` 写后维护缓存:

```python
    def __init__(self, ledger_path: str):
        self._path = ledger_path
        parent = os.path.dirname(self._path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._txn_index: set[str] | None = None   # 新增:txn_id 索引缓存

    def _load_index(self) -> set[str]:
        if self._txn_index is None:
            self._txn_index = {e["txn_id"] for e in self.read_all()}
        return self._txn_index

    def _exists(self, txn_id: str) -> bool:      # 替换 L110-111
        return txn_id in self._load_index()
```

`record()` 成功写盘后(L82 `return` 前)追加维护索引:

```python
        with open(self._path, "a") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")
        if self._txn_index is not None:
            self._txn_index.add(txn_id)      # 新增:增量更新索引
        return {"success": True, "txn_id": txn_id, "duplicate": False}
```

### 修复方案 B(生产,SQLite 索引 + JSONL 审计):`anti_double_count.py`

`anti_double_count.py` 为无状态模块函数,新增 `carbon_trust/credit/registry_index.py`:

```python
"""credit_id 查重索引(SQLite);JSONL 仍作为不可变审计快照。"""
import os, sqlite3

def _db(registry_dir: str) -> sqlite3.Connection:
    os.makedirs(registry_dir, exist_ok=True)
    con = sqlite3.connect(os.path.join(registry_dir, "index.sqlite"))
    con.execute("CREATE TABLE IF NOT EXISTS credits("
                "credit_id TEXT PRIMARY KEY, accounting_date TEXT)")
    return con

def exists(credit_id: str, registry_dir: str) -> bool:
    with _db(registry_dir) as con:
        return con.execute("SELECT 1 FROM credits WHERE credit_id=?",
                           (credit_id,)).fetchone() is not None

def add(credit_id: str, accounting_date: str, registry_dir: str) -> None:
    with _db(registry_dir) as con:
        con.execute("INSERT OR IGNORE INTO credits VALUES(?,?)",
                    (credit_id, accounting_date))
        con.commit()
```

`check_duplicate()` L86-L107 优先查 SQLite;`register_credit()` L109-L123 写 JSONL 后 `registry_index.add(...)`:

```python
def check_duplicate(credit_record, registry_dir=CREDIT_REGISTRY_DIR) -> bool:
    from carbon_trust.credit import registry_index
    return registry_index.exists(credit_record.credit_id, registry_dir)

# register_credit 内,append JSONL 之后:
    registry_index.add(credit_record.credit_id, credit_record.accounting_date, registry_dir)
```

> 首次接入用一次性回填脚本把历史 JSONL 灌入 SQLite;PRIMARY KEY 保证唯一性,DB 与 JSONL 双写审计可交叉核对。多进程写入需加文件锁或用 WAL 模式。

### 验证方法

```bash
pytest tests/test_points_ledger.py tests/test_v4_trust_credit.py -q
python benchmark/verify_points_conservation.py     # 积分守恒不破坏
# 延迟微基准(N=1e5 记录下查重 < 数十 ms)
python -c "import time; from carbon_trust.credit.points.points_ledger import PointsLedger; \
l=PointsLedger('/tmp/pl.jsonl'); \
[l.record(f'u{i}',10,'issue',ref=str(i)) for i in range(100000)]; \
t=time.time(); l.record('uZ',10,'issue',ref='Z'); print('write+dedup', time.time()-t)"
```

**考核指标**:个性化充电策略响应 < 5s(单次请求 20 桩 + 10 节点);高并发结算可扩展。

---

## P2 ZK 计算偏重

**定位**:`carbon_trust/trust/zkp/zk_assertion.py` — `_N_BITS=10`(L22)、`_SCALE=1000`(L20),`create_zk_green_ratio_assertion()` L52 调 `prove_range(..., n_bits=_N_BITS)`(比特分解 + OR-proof,纯标准库大整数)。

**根因**:证明/验证开销随位宽线性上升,高并发下 ZK 生成成瓶颈。

### 修复方案(分层,先优化后升级)

1. **热点缓存(短期,立即见效)**:门限固定(如 30%)时,同一 `value_pm/threshold_pm` 的**验证结果**在批处理内复用。注意:证明本身应逐 commitment 新鲜生成(复用致盲会泄密),仅缓存"给定 commitment+proof 的验签结果":

```python
from functools import lru_cache

@lru_cache(maxsize=4096)
def _verify_cached(commitment: str, proof_digest: str, threshold_pm: int) -> bool:
    # 内部调用现有 verify_range;key 用 commitment 与 proof 摘要,避免重复验签
    ...
```

2. **批量验证(短期)**:一批断言的范围证明合并做一次多标量验证,摊薄单条开销。

3. **Bulletproofs 迁移(中期,R&D)**:引入 Bulletproofs——证明体积 O(log n)、支持聚合验证,较当前比特分解 + OR-proof 显著缩短证明长度与验证时间;评估 `bulletproofs`/`curve25519` 绑定或以 Rust 扩展加速。此为架构升级项,需单独立项。

> 谨慎:降低 `_N_BITS` 仅在业务确认 green_ratio 精度需求下限后进行,不能以牺牲区间正确性换性能。

### 验证方法

```bash
pytest tests/test_range_proof.py tests/test_pedersen.py tests/test_zk_assertion.py -q
python benchmark/verify_zk_soundness.py            # 可靠性(soundness)不破坏
# 生成/验证耗时微基准
python -c "import time; from carbon_trust.trust.zkp.zk_assertion import create_zk_green_ratio_assertion as f; \
t=time.time(); [f(0.62,0.30,i) for i in range(200)]; print('avg ms', (time.time()-t)/200*1000)"
```

**考核指标**:策略响应 < 5s;高并发存证吞吐提升。

---

# 三、结构 / 功能问题(P2)

## F1 CI 预测层硬编码查表

**定位**:`ev_charging/recsys/ci_forecast.py` — `TariffBasedCIProvider`(L31-L53),`_CI_MAP`(L38 谷 150/平 350/峰 520)、`_GREEN_MAP`(L39)以分时电价映射输出 CI,非真实预测。已具备注入点 `set_provider()`(L64-L67)。

**根因**:推荐的"碳效"维度未由真实碳强度预测背书。

### 修复方案:实现 `ForecastCIProvider` 并在启动时注入

在 `ci_forecast.py` 追加(遵守既有 `CIProvider` Protocol L26-L28):

```python
class ForecastCIProvider:
    """包装真实预测器(carbon_trust/engine/deep_forecast 或 forecast/forecaster),
    输出真实 CI 与绿电占比。"""
    def __init__(self, forecaster, region_default: str = "shanghai_public"):
        self._f = forecaster
        self._region_default = region_default
        from ev_charging.recsys.tariff import TariffModel
        self._tariff = TariffModel()

    def get_ci(self, hour: int, region: str = "shanghai_public") -> CIReading:
        pred = self._f.predict_hour(hour, region)     # 需返回 ci_g_kwh / green_ratio
        period = self._tariff.get_period(hour, region)
        return CIReading(hour=hour, region=region, period=period.name,
                         ci_g_kwh=float(pred.ci_g_kwh),
                         green_ratio=float(pred.green_ratio))
```

启动装配(`scripts/carbon_api_server.py` 或推荐服务初始化处,失败回退查表):

```python
from ev_charging.recsys.ci_forecast import set_provider, ForecastCIProvider
try:
    from carbon_trust.engine.deep_forecast import load_forecaster
    set_provider(ForecastCIProvider(load_forecaster()))
except Exception as e:            # 模型缺失时保留查表兜底,不阻断服务
    import logging; logging.warning("CI 预测器加载失败,回退查表: %s", e)
```

> 需在预测器侧提供 `predict_hour(hour, region) -> {ci_g_kwh, green_ratio}` 适配层;`trip_api.py` L46 `_CI_PROVIDER = get_provider()` 与推荐链路同源,注入后自动生效。

### 验证方法

```bash
pytest tests/test_recsys_full.py tests/test_uk_forward_models.py -q
python benchmark/verify_forecast_accuracy.py       # 预测准确率 ≥ 95%
pytest tests/test_recsys_integration.py -q         # 绿电选择率链路
```

**考核指标**:预测准确率 ≥ 95%;绿电选择率 > 40%;CO₂ 减排 ↑ 20%。

---

## F2 行程闭环模拟核算

**定位**:`api/trip_api.py` — `_simulate_session()`(L103-L129,分时 CI 查表 + 站名 hash 站级偏移)被 `trip_complete()`(L144-L213)在 L150 调用驱动核算,而非真实遥测 + LCA。

**根因**:端到端"推荐→核算→存证→积分"可跑通但未由真实数据闭环,费用/减排量为示意值。

### 修复方案:新增遥测+LCA 适配,按数据可得性调度(真实优先,模拟兜底)

`TripCompleteRequest` 扩展可选遥测字段(能量曲线/电网 CI 实测/绿电占比);新增分发函数,`trip_complete` L150 由直调 `_simulate_session` 改为调分发器:

```python
import os

def _account_session(req, hour: int) -> dict:
    """有真实遥测 → realtime_engine LCA;否则(演示/缺数)→ _simulate_session。"""
    has_telemetry = getattr(req, "telemetry", None) is not None
    if has_telemetry and os.environ.get("TRIP_MODE", "auto") != "demo":
        from carbon_trust.engine.realtime_engine import account_from_telemetry
        return account_from_telemetry(
            station=req.station_name, energy_kwh=req.energy_kwh,
            telemetry=req.telemetry,
        )   # 返回 {ci_mean, ci_low, ci_high, green_ratio, saved_kg, coal_saved_kg}
    return _simulate_session(req.station_name, req.energy_kwh, hour)
```

L150-L152 改为:

```python
    session = _account_session(req, _charge_hour(ended_at))
```

> `realtime_engine.account_from_telemetry(...)` 为待补适配层,内部调 5-min CEF 曲线 + Monte Carlo CI95,输出字段与 `_simulate_session` 对齐,后续存证/积分链路(L153-L213)零改动。演示环境设 `TRIP_MODE=demo` 保持现状。

### 验证方法

```bash
pytest tests/test_task3_e2e.py -q                  # 端到端闭环
# 带遥测样例请求 → 核算结果可被独立验证
python -m carbon_trust.trust.verify --receipt <trip_receipt.json>
```

**考核指标**:费用节约 15%;CO₂ 减排 ↑ 20%;溯源完整度 ≥ 98%。

---

## F3 额外性基线口径不一致

**定位**:

- `carbon_trust/credit/additionality.py`:`assess_additionality()` 默认 `baseline_intensity=793.4`(L32,煤电口径)。
- `api/trip_api.py`:`_SCENARIO_BASELINE_G_PER_KWH=570.0`(L42,场景均值/额外性核算基线)、`_COAL_BASELINE_G_PER_KWH=793.4`(L43,仅文案)。评级/积分已统一用 570(L158-L159)。

**根因**:重构后积分/评级基线为场景均值 570,而额外性默认仍用 793.4,存在跨模块口径漂移。

### 修复方案:抽取单一真实源常量,各模块共享

新增 `carbon_trust/credit/baselines.py`:

```python
"""碳核算基线单一真实源(额外性/评级/积分共用,避免口径漂移)。"""
SCENARIO_BASELINE_G_PER_KWH = 570.0   # 场景均值:额外性/评级/积分核算基线
COAL_BASELINE_G_PER_KWH = 793.4       # 煤电口径:仅用于"相当于替代煤电"文案展示
GREEN_RATIO_THRESHOLD = 0.05          # 绿电占比"绿色充电"下限
```

`additionality.py` 改默认基线来源(L29-L35 签名):

```python
from carbon_trust.credit.baselines import SCENARIO_BASELINE_G_PER_KWH, GREEN_RATIO_THRESHOLD

def assess_additionality(
    green_ratio: float,
    avg_carbon_intensity: float,
    baseline_intensity: float = SCENARIO_BASELINE_G_PER_KWH,   # 793.4 → 570 场景均值
    is_vpp_scheduled: bool = False,
    scenario_avg_intensity: float = 0.0,
    green_ratio_threshold: float = GREEN_RATIO_THRESHOLD,
) -> AdditionalityResult:
```

`api/trip_api.py` L42-L44 改为引用共享常量:

```python
from carbon_trust.credit.baselines import (
    SCENARIO_BASELINE_G_PER_KWH as _SCENARIO_BASELINE_G_PER_KWH,
    COAL_BASELINE_G_PER_KWH as _COAL_BASELINE_G_PER_KWH,
)
```

> 注意:性能测试(intensity < baseline×0.9)门限随基线由 793.4 降至 570 同步收紧,这正是与积分/评级口径对齐的目标结果;调整后需复核额外性通过率是否符合方法学预期。

### 验证方法

```bash
pytest tests/test_v3_2_additionality_verification.py tests/test_task3_e2e.py -q
python benchmark/verify_credit_grading.py          # 分级/额外性一致性
```

**考核指标**:碳效计算准确率 ≥ 90%(跨模块口径统一)。

---

# 四、整体回归与验收

修复分批合入后执行全量回归与 KPI 基准:

```bash
# 全量单测(150+)
pytest -q

# KPI 一键基准(注:verify_all_kpis.sh 依赖本地 .venv 且路径硬编码,
# 在项目根、已激活 .venv 下运行;或逐条执行 benchmark/verify_*.py)
bash benchmark/verify_all_kpis.sh
```

**验收清单(与考核指标对照)**:

| 指标 | 目标 | 验证脚本 | 相关修复 |
|------|------|----------|----------|
| 碳效计算准确率 | ≥ 90% | `verify_credit_grading.py` | S1 / F3 |
| 预测准确率 | ≥ 95% | `verify_forecast_accuracy.py` | F1 |
| 溯源完整度 | ≥ 98% | `verify_blockchain_security.py` + `-m carbon_trust.trust.verify` | S2 / S3 / F2 |
| 策略响应时间 | < 5s | `test_ranking_performance_v3_6.py` + P1/P2 微基准 | P1 / P2 |
| 绿电选择率 | > 40% | `test_recsys_integration.py` | F1 |
| CO₂ 减排 | ↑ 20% | `verify_co2_reduction.py`（生产链路，2h 有效移峰 cohort） | F1 / F2 |
| 费用节约 | 15% | 真实链路结果；`verify_cost_savings.py` 仅历史对照 | F2 |
| ZK 可靠性 | soundness | `verify_zk_soundness.py` | P2 |
| 积分守恒 | 守恒 | `verify_points_conservation.py` | P1 |

**落地顺序建议**:S1(即时硬化)→ S3 → F3 →(短期)S1(PKI)/ P1 / F1 / F2 →(中期)S2 / P2。每批合入后先跑对应模块测试,再跑对应 `benchmark/verify_*.py`,最后全量回归。
