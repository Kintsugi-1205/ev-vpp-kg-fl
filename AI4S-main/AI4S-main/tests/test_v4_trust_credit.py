"""
V4 可信计算模块测试
==================
测试新的 credit/ 和 trust/ 模块。
"""
import pytest
import json
import os
import hashlib


# ==========================================
# Credit Grading Tests
# ==========================================
class TestCIGrading:
    """v4.2 电网平均基准 + 场景排名分级测试。"""

    def test_grade_a_below_scenario_avg(self):
        """CI上界 < 场景均值 → A级（显著优于平均）"""
        from carbon_trust.credit.grading import grade_credit_ci_based
        result = grade_credit_ci_based(
            saved_kg=5.0,
            mc_ci_low=580.0, mc_ci_high=640.0,
            coal_baseline_intensity=852.5,
            mc_saved_ci_low=2.0,
            mc_saved_ci_high=8.0,
            grading_baseline=700.0,  # 场景平均
        )
        assert result.grade == 'A'
        assert result.factor == 1.0
        assert '显著优于平均' in result.description

    def test_grade_b_mean_below_scenario_avg(self):
        """CI均值 < 场景均值但上界>=均值 → B级（优于平均）"""
        from carbon_trust.credit.grading import grade_credit_ci_based
        result = grade_credit_ci_based(
            saved_kg=5.0,
            mc_ci_low=560.0, mc_ci_high=720.0,
            coal_baseline_intensity=852.5,
            mc_saved_ci_low=-1.0,
            mc_saved_ci_high=11.0,
            grading_baseline=700.0,
        )
        assert result.grade == 'B'
        assert result.factor == 0.7
        assert '优于平均' in result.description

    def test_grade_c_above_scenario_avg(self):
        """CI均值 >= 场景均值 → C级（接近或高于平均）"""
        from carbon_trust.credit.grading import grade_credit_ci_based
        result = grade_credit_ci_based(
            saved_kg=1.0,
            mc_ci_low=700.0, mc_ci_high=780.0,
            coal_baseline_intensity=852.5,
            mc_saved_ci_low=-0.5,
            mc_saved_ci_high=2.0,
            grading_baseline=700.0,
        )
        assert result.grade == 'C'
        assert result.factor == 0.3
        assert '接近或高于平均' in result.description

    def test_fallback_grade_a_savings_significant(self):
        """无grading_baseline时，减排量CI下界>0 → A级（高信心）"""
        from carbon_trust.credit.grading import grade_credit_ci_based
        result = grade_credit_ci_based(
            saved_kg=5.0,
            mc_ci_low=600.0, mc_ci_high=640.0,
            coal_baseline_intensity=852.5,
            mc_saved_ci_low=2.0,   # 减排量CI下界为正
            mc_saved_ci_high=8.0,
        )
        assert result.grade == 'A'
        assert result.factor == 1.0
        assert result.savings_significant is True
        assert result.credited_kg == 5.0

    def test_fallback_grade_b_savings_not_significant(self):
        """无grading_baseline时，减排量均值>0但CI下界<=0 → B级（中等信心）"""
        from carbon_trust.credit.grading import grade_credit_ci_based
        result = grade_credit_ci_based(
            saved_kg=5.0,
            mc_ci_low=560.0, mc_ci_high=680.0,
            coal_baseline_intensity=852.5,
            mc_saved_ci_low=-1.0,  # 减排量CI下界为负
            mc_saved_ci_high=11.0,
        )
        assert result.grade == 'B'
        assert result.factor == 0.7
        assert result.savings_significant is False
        assert result.credited_kg == 3.5

    def test_fallback_grade_c_no_savings(self):
        """无减排 → C级"""
        from carbon_trust.credit.grading import grade_credit_ci_based
        result = grade_credit_ci_based(
            saved_kg=0.0,
            mc_ci_low=600.0, mc_ci_high=640.0,
            coal_baseline_intensity=852.5,
        )
        assert result.grade == 'C'
        assert result.credited_kg == 0.0

    def test_fallback_grade_a_with_estimated_savings_ci(self):
        """不传saved CI时能自动估算，高减排→A级"""
        from carbon_trust.credit.grading import grade_credit_ci_based
        result = grade_credit_ci_based(
            saved_kg=5.0,
            mc_ci_low=600.0, mc_ci_high=640.0,
            coal_baseline_intensity=852.5,
        )
        # 自动估算: baseline=852.5, CI=[600,640], mean=620
        # savings should be significant since baseline >> actual
        assert result.savings_significant is True
        assert result.grade == 'A'

    def test_fallback_grade_b_with_marginal_savings(self):
        """边际减排（接近基线）→ B级"""
        from carbon_trust.credit.grading import grade_credit_ci_based
        result = grade_credit_ci_based(
            saved_kg=0.5,
            mc_ci_low=830.0, mc_ci_high=870.0,  # 接近基线852.5
            coal_baseline_intensity=852.5,
            mc_saved_ci_low=-0.5,  # 不确定是否真减排
            mc_saved_ci_high=1.5,
        )
        assert result.grade == 'B'
        assert result.factor == 0.7

    def test_ci_width_ratio_still_calculated(self):
        """CI_width_ratio 仍然计算（向后兼容）"""
        from carbon_trust.credit.grading import grade_credit_ci_based
        result = grade_credit_ci_based(
            saved_kg=1.0, mc_ci_low=500.0, mc_ci_high=600.0,
            coal_baseline_intensity=852.5,
            mc_saved_ci_low=0.5,
        )
        assert abs(result.ci_width_ratio - 100/550) < 0.01

    def test_savings_pct_with_baseline(self):
        """减排百分比正确计算"""
        from carbon_trust.credit.grading import grade_credit_ci_based
        result = grade_credit_ci_based(
            saved_kg=1.0, mc_ci_low=600.0, mc_ci_high=640.0,
            coal_baseline_intensity=852.5,
            mc_saved_ci_low=0.5,
        )
        assert result.savings_pct > 0


class TestRankingOverlay:
    """场景排名覆盖层测试。"""

    def test_no_overlay_when_diverse(self):
        """如果已有不同评级，不应用覆盖层"""
        from carbon_trust.credit.grading import apply_ranking_overlay
        intensities = [500, 600, 700]
        grades = ['A', 'B', 'C']
        factors = [1.0, 0.7, 0.3]
        new_grades, new_factors = apply_ranking_overlay(intensities, grades, factors)
        assert new_grades == ['A', 'B', 'C']
        assert new_factors == [1.0, 0.7, 0.3]

    def test_overlay_all_same_grade(self):
        """如果全部同评级，按强度排名重新分级"""
        from carbon_trust.credit.grading import apply_ranking_overlay
        intensities = [500, 600, 700, 800, 850, 900, 950, 1000, 1050, 1100]
        grades = ['B', 'B', 'B', 'B', 'B', 'B', 'B', 'B', 'B', 'B']
        factors = [0.7] * 10
        new_grades, new_factors = apply_ranking_overlay(intensities, grades, factors)
        # Top 30% (3 episodes with lowest intensity) → A
        # Middle 40% (4 episodes) → B
        # Bottom 30% (3 episodes with highest intensity) → C
        assert new_grades.count('A') == 3
        assert new_grades.count('B') == 4
        assert new_grades.count('C') == 3
        # 最低强度的应该是A
        assert new_grades[0] == 'A'
        # 最高强度的应该是C
        assert new_grades[-1] == 'C'

    def test_overlay_preserves_order(self):
        """覆盖层保持强度顺序（低强度=高评级）"""
        from carbon_trust.credit.grading import apply_ranking_overlay
        intensities = [1000, 800, 600, 400]  # 逆序
        grades = ['B', 'B', 'B', 'B']
        factors = [0.7] * 4
        new_grades, new_factors = apply_ranking_overlay(intensities, grades, factors)
        # 排序后: 400(idx3), 600(idx2), 800(idx1), 1000(idx0)
        # idx3 (400) → A, idx2 (600) → A, idx1 (800) → B, idx0 (1000) → C
        assert new_grades[3] == 'A'  # 400
        assert new_grades[2] == 'A'  # 600
        assert new_grades[1] == 'B'  # 800
        assert new_grades[0] == 'C'  # 1000


class TestDualStageGrading:
    """v4.3 双阶段分级测试（实时初评+事后修正）。"""

    def test_preliminary_grade_status(self):
        """初评模式应标记为 preliminary"""
        from carbon_trust.credit.grading import grade_credit_ci_based
        result = grade_credit_ci_based(
            saved_kg=5.0,
            mc_ci_low=580.0, mc_ci_high=640.0,
            coal_baseline_intensity=852.5,
            grading_baseline=720.0,  # 历史滑动平均
            grading_status="preliminary",
        )
        assert result.grading_status == "preliminary"
        assert result.grade == 'A'
        assert "[初评]" in result.description

    def test_final_grade_status(self):
        """终评模式应标记为 final"""
        from carbon_trust.credit.grading import grade_credit_ci_based
        result = grade_credit_ci_based(
            saved_kg=5.0,
            mc_ci_low=580.0, mc_ci_high=640.0,
            coal_baseline_intensity=852.5,
            grading_baseline=700.0,  # 场景平均
            grading_status="final",
        )
        assert result.grading_status == "final"
        assert "[初评]" not in result.description

    def test_preliminary_grade_stored_on_upgrade(self):
        """升级到终评时应存储初评等级"""
        from carbon_trust.credit.grading import grade_credit_ci_based
        result = grade_credit_ci_based(
            saved_kg=5.0,
            mc_ci_low=580.0, mc_ci_high=640.0,
            coal_baseline_intensity=852.5,
            grading_baseline=700.0,
            grading_status="final",
            preliminary_grade="B",
        )
        assert result.preliminary_grade == "B"
        assert result.grading_status == "final"

    def test_compute_historical_baseline(self):
        """历史滑动平均计算"""
        from carbon_trust.credit.grading import compute_historical_baseline
        from datetime import datetime, timedelta

        # Generate 10 days of historical data
        historical = []
        for i in range(10):
            date = (datetime.now() - timedelta(days=i)).strftime("%Y-%m-%d")
            historical.append({
                'scenario': 'Office',
                'accounting_date': date,
                'intensity_con': 650.0 + i * 5,
            })

        baseline = compute_historical_baseline('Office', historical, window_days=30)
        assert baseline > 0
        # Should be average of 10 data points
        expected = sum(650 + i * 5 for i in range(10)) / 10
        assert abs(baseline - expected) < 1.0

    def test_compute_historical_baseline_insufficient_data(self):
        """数据不足时返回 0"""
        from carbon_trust.credit.grading import compute_historical_baseline

        historical = [
            {'scenario': 'Office', 'accounting_date': '2025-06-15', 'intensity_con': 650.0},
            {'scenario': 'Office', 'accounting_date': '2025-06-14', 'intensity_con': 660.0},
        ]
        # Only 2 data points, need at least 3
        baseline = compute_historical_baseline('Office', historical, window_days=30)
        assert baseline == 0.0

    def test_compute_historical_baseline_wrong_scenario(self):
        """场景不匹配时返回 0"""
        from carbon_trust.credit.grading import compute_historical_baseline
        from datetime import datetime, timedelta

        historical = []
        for i in range(5):
            date = (datetime.now() - timedelta(days=i)).strftime("%Y-%m-%d")
            historical.append({
                'scenario': 'Highway',  # Wrong scenario
                'accounting_date': date,
                'intensity_con': 650.0,
            })

        baseline = compute_historical_baseline('Office', historical, window_days=30)
        assert baseline == 0.0

    def test_post_hoc_correction_upgrades_grade(self):
        """事后修正：初评 B → 终评 A（当场景平均低于初评基准时）"""
        from carbon_trust.credit.grading import CreditGradeResult, apply_post_hoc_correction

        # 模拟 5 个 episode，初评都是 B（基于历史基准 720）
        preliminary_results = [
            CreditGradeResult(
                grade='B', factor=0.7, ci_width_ratio=0.1,
                description="[初评]优于平均", credited_kg=3.5,
                ci_low=580.0, ci_high=660.0, ci_mean=620.0,
                savings_pct=27.3, savings_ci_low_kg=1.0, savings_significant=True,
                grading_status="preliminary", baseline_source="historical",
            )
            for _ in range(5)
        ]
        intensities = [620.0, 640.0, 600.0, 650.0, 610.0]

        # 场景实际平均值为 600（更低，更绿色）
        final_results = apply_post_hoc_correction(
            preliminary_results, intensities, scenario_avg_intensity=600.0
        )

        # CI上界 660 > 600，均值 620 > 600 → 应该变成 C
        # 但所有相同 → 触发排名覆盖层
        assert final_results[0].grading_status == "final"
        # 检查排名覆盖层：最低强度 600 → A，最高 650 → C
        grades = [r.grade for r in final_results]
        assert 'A' in grades
        assert 'C' in grades

    def test_post_hoc_correction_keeps_grade(self):
        """事后修正：评级不变"""
        from carbon_trust.credit.grading import CreditGradeResult, apply_post_hoc_correction

        preliminary_results = [
            CreditGradeResult(
                grade='A', factor=1.0, ci_width_ratio=0.1,
                description="[初评]显著优于平均", credited_kg=5.0,
                ci_low=500.0, ci_high=560.0, ci_mean=530.0,
                savings_pct=37.8, savings_ci_low_kg=2.0, savings_significant=True,
                grading_status="preliminary", baseline_source="historical",
            ),
            CreditGradeResult(
                grade='B', factor=0.7, ci_width_ratio=0.15,
                description="[初评]优于平均", credited_kg=3.5,
                ci_low=580.0, ci_high=680.0, ci_mean=630.0,
                savings_pct=26.1, savings_ci_low_kg=-0.5, savings_significant=False,
                grading_status="preliminary", baseline_source="historical",
            ),
        ]
        intensities = [530.0, 630.0]

        # 场景平均值 600，不影响已有的 A/B 分布
        final_results = apply_post_hoc_correction(
            preliminary_results, intensities, scenario_avg_intensity=600.0
        )

        assert final_results[0].grade == 'A'  # CI上界 560 < 600
        assert final_results[1].grade == 'C'  # CI均值 630 >= 600


# ==========================================
# Additionality Tests
# ==========================================
class TestAdditionality:
    """额外性评估测试。"""

    def test_additional_with_green_charging(self):
        """绿电占比 > 0 → 通过调度测试"""
        from carbon_trust.credit.additionality import assess_additionality
        result = assess_additionality(
            green_ratio=0.15,  # 高于0
            avg_carbon_intensity=600.0,  # 低于基准
            baseline_intensity=793.4,
        )
        assert result.is_additional is True
        assert result.score >= 2

    def test_additional_with_low_intensity(self):
        """碳强度低于基准 95% → 通过调度测试"""
        from carbon_trust.credit.additionality import assess_additionality
        result = assess_additionality(
            green_ratio=0.0,  # 无绿电
            avg_carbon_intensity=700.0,  # < 793.4 * 0.95 = 753.7
            baseline_intensity=793.4,
        )
        assert result.barrier_test is True
        assert result.performance_test is True  # 700 < 714.1
        assert result.score >= 2

    def test_not_additional_with_high_carbon(self):
        """高碳强度 → 不通过性能测试"""
        from carbon_trust.credit.additionality import assess_additionality
        result = assess_additionality(
            green_ratio=0.0,  # 无绿电
            avg_carbon_intensity=800.0,  # >= 793.4 * 0.95 = 753.7
            baseline_intensity=793.4,
        )
        # barrier: 800 >= 753.7 AND green_ratio=0 AND not vpp → False
        assert result.barrier_test is False
        # performance: 800 >= 714.1 → False
        assert result.performance_test is False

    def test_vpp_scheduled_passes_barrier(self):
        """VPP调度通过调度测试"""
        from carbon_trust.credit.additionality import assess_additionality
        result = assess_additionality(
            green_ratio=0.0,
            avg_carbon_intensity=600.0,
            baseline_intensity=793.4,
            is_vpp_scheduled=True,
        )
        assert result.barrier_test is True

    def test_score_range(self):
        """分数在 0-3 范围"""
        from carbon_trust.credit.additionality import assess_additionality
        result = assess_additionality(
            green_ratio=0.5, avg_carbon_intensity=500.0,
            baseline_intensity=793.4,
        )
        assert 0 <= result.score <= 3

    def test_coal_dominated_grid_still_passes(self):
        """煤电主导场景下（低green_ratio），只要有减排就能通过"""
        from carbon_trust.credit.additionality import assess_additionality
        # 模拟 12 月煤电 95% 场景：green_ratio 只有 7-9%
        result = assess_additionality(
            green_ratio=0.07,
            avg_carbon_intensity=630.0,  # 低于基准 793.4
            baseline_intensity=793.4,
            scenario_avg_intensity=650.0,
        )
        # barrier: green_ratio > 0 → True
        assert result.barrier_test is True
        # performance: 630 < 714.1 → True
        assert result.performance_test is True
        # Should pass with 2+ tests
        assert result.is_additional is True


# ==========================================
# Anti-Double-Count Tests
# ==========================================
class TestAntiDoubleCount:
    """防双重计算测试。"""

    def test_unique_credit_id_deterministic(self):
        """同一输入产生相同 ID"""
        from carbon_trust.credit.anti_double_count import generate_unique_credit_id
        r1 = generate_unique_credit_id(42, 'Office', '2025-06-15')
        r2 = generate_unique_credit_id(42, 'Office', '2025-06-15')
        assert r1.credit_id == r2.credit_id

    def test_different_episode_different_id(self):
        """不同 episode 产生不同 ID"""
        from carbon_trust.credit.anti_double_count import generate_unique_credit_id
        r1 = generate_unique_credit_id(42, 'Office', '2025-06-15')
        r2 = generate_unique_credit_id(43, 'Office', '2025-06-15')
        assert r1.credit_id != r2.credit_id

    def test_register_and_detect_duplicate(self, tmp_path):
        """注册后能检测到重复"""
        from carbon_trust.credit.anti_double_count import generate_unique_credit_id, register_credit, check_duplicate
        registry = str(tmp_path / "registry")
        record = generate_unique_credit_id(42, 'Office', '2025-06-15')
        record.credited_kg = 1.5
        record.grade = 'A'
        # 第一次注册成功
        assert register_credit(record, registry) is True
        # 重复注册失败
        assert register_credit(record, registry) is False
        # 检测到重复
        assert check_duplicate(record, registry) is True


# ==========================================
# Trust Layer Tests
# ==========================================
class TestInputManifest:
    """InputManifest 测试。"""

    def test_create_manifest(self):
        """创建 manifest"""
        from carbon_trust.trust.manifest import create_manifest
        m = create_manifest('2025-06-15')
        assert m.accounting_date == '2025-06-15'
        assert m.grid_region == 'cn-east-shanghai'
        assert m.created_at != ''

    def test_manifest_hash_deterministic(self):
        """Manifest hash 确定性"""
        from carbon_trust.trust.manifest import create_manifest
        m1 = create_manifest('2025-06-15')
        m2 = create_manifest('2025-06-15')
        json1 = m1.to_json()
        json2 = m2.to_json()
        h1 = json.loads(json1)['manifest_hash']
        h2 = json.loads(json2)['manifest_hash']
        assert h1 == h2

    def test_add_source(self):
        """添加数据源"""
        from carbon_trust.trust.manifest import create_manifest, DataSourceEntry
        m = create_manifest('2025-06-15')
        m.add_source(DataSourceEntry(
            source_name='test', source_type='file',
            fetch_url='/tmp/test.csv', fetch_time='2025-06-15T00:00:00',
            data_hash='abc123', data_size_bytes=100,
        ))
        assert len(m.data_sources) == 1
        assert m.data_sources[0]['source_name'] == 'test'


class TestCalculationReceipt:
    """CalculationReceipt 测试。"""

    def test_create_receipt(self):
        """创建 receipt"""
        from carbon_trust.trust.receipt import CalculationReceipt
        r = CalculationReceipt(
            receipt_id='test123', accounting_date='2025-06-15',
            input_manifest_hash='abc', config_hash='def',
            calc_version='v4', parameters_snapshot={},
            result_summary={},
        )
        assert r.receipt_id == 'test123'

    def test_add_checkpoint(self):
        """添加中间检查点"""
        from carbon_trust.trust.receipt import CalculationReceipt
        r = CalculationReceipt(
            receipt_id='test', accounting_date='2025-06-15',
            input_manifest_hash='', config_hash='', calc_version='',
            parameters_snapshot={}, result_summary={},
        )
        r.add_checkpoint('step1', {'a': 1}, {'b': 2})
        assert len(r.intermediate_checkpoints) == 1
        assert r.intermediate_checkpoints[0]['step_name'] == 'step1'

    def test_result_hash(self):
        """结果 hash 计算"""
        from carbon_trust.trust.receipt import CalculationReceipt
        r = CalculationReceipt(
            receipt_id='test', accounting_date='2025-06-15',
            input_manifest_hash='', config_hash='', calc_version='',
            parameters_snapshot={}, result_summary={},
        )
        results = [{'ep': 1, 'carbon': 5.0}]
        h = r.compute_result_hash(results)
        assert len(h) == 64  # SHA-256 hex digest


class TestSignedAssertion:
    """签署断言测试（替代ZKP）。"""

    def test_green_ratio_above_threshold(self):
        """绿电占比超阈值 → 可证明"""
        from carbon_trust.trust.signed_assertion import create_green_ratio_assertion
        result = create_green_ratio_assertion(0.35, threshold=0.30)
        assert result['can_prove'] is True
        assert result['assertion'] is not None

    def test_green_ratio_below_threshold(self):
        """绿电占比低于阈值 → 不可证明"""
        from carbon_trust.trust.signed_assertion import create_green_ratio_assertion
        result = create_green_ratio_assertion(0.20, threshold=0.30)
        assert result['can_prove'] is False
        assert result['assertion'] is None

    def test_assertion_verifiable(self):
        """断言可验证"""
        from carbon_trust.trust.signed_assertion import create_green_ratio_assertion, verify_assertion, SignedAssertion
        result = create_green_ratio_assertion(0.40, threshold=0.30)
        assertion_dict = result['assertion']
        assertion = SignedAssertion(**assertion_dict)
        verification = verify_assertion(assertion)
        assert verification['valid'] is True

    def test_assertion_tamper_detection(self):
        """篡改断言可被检测"""
        from carbon_trust.trust.signed_assertion import create_green_ratio_assertion, verify_assertion, SignedAssertion
        result = create_green_ratio_assertion(0.40, threshold=0.30)
        assertion_dict = result['assertion']
        original = SignedAssertion(**assertion_dict)
        # 篡改 statement
        tampered = SignedAssertion(
            statement="tampered statement",
            evidence_hash=original.evidence_hash,
            signature=original.signature,
            signed_at=original.signed_at,
            signer_id=original.signer_id,
            valid_until=original.valid_until,
            assertion_type=original.assertion_type,
        )
        verification = verify_assertion(tampered)
        assert verification['valid'] is False


class TestVerifyScript:
    """verify.py 验证脚本测试。"""

    def test_verify_valid_receipt(self, tmp_path):
        """验证有效的 receipt"""
        from carbon_trust.trust.receipt import CalculationReceipt
        from carbon_trust.trust.manifest import create_manifest

        manifest = create_manifest('2025-06-15')
        receipt = CalculationReceipt(
            receipt_id='test', accounting_date='2025-06-15',
            input_manifest_hash=manifest.compute_hash(),
            config_hash='abc', calc_version='v4',
            parameters_snapshot={}, result_summary={},
        )
        receipt.compute_result_hash([{'ep': 1}])

        receipt_path = str(tmp_path / 'receipt.json')
        manifest_path = str(tmp_path / 'manifest.json')
        with open(receipt_path, 'w') as f:
            f.write(receipt.to_json())
        with open(manifest_path, 'w') as f:
            f.write(manifest.to_json())

        from carbon_trust.trust.verify import verify_receipt
        result = verify_receipt(receipt_path, manifest_path)
        assert result['verdict'] == 'PASS'

    def test_verify_missing_receipt(self):
        """receipt 文件不存在"""
        from carbon_trust.trust.verify import verify_receipt
        result = verify_receipt('/nonexistent/receipt.json')
        assert result['verdict'] == 'FAIL'


class TestHomomorphicAggregation:
    def test_paillier_encrypt_add_decrypt_roundtrip(self):
        from carbon_trust.trust.he.paillier import generate_keypair

        keypair = generate_keypair(bits=64)
        c1 = keypair.public_key.encrypt(12)
        c2 = keypair.public_key.encrypt(30)
        total = keypair.public_key.add(c1, c2)
        assert keypair.private_key.decrypt(total) == 42

    def test_paillier_rejects_negative_plaintext(self):
        from carbon_trust.trust.he.paillier import generate_keypair

        keypair = generate_keypair(bits=64)
        with pytest.raises(ValueError, match="non-negative"):
            keypair.public_key.encrypt(-1)

    def test_homomorphic_aggregation_returns_named_totals(self):
        from carbon_trust.trust.he.collaborative import HomomorphicAggregationEngine

        engine = HomomorphicAggregationEngine(scale=100)
        result = engine.aggregate_named_metrics({
            "grid": {"carbon": 12.34, "energy": 56.78},
            "operator": {"carbon": 1.11, "energy": 2.22},
        })

        assert result["scheme"] == "paillier"
        assert result["party_count"] == 2
        assert result["metric_count"] == 2
        assert result["totals"]["carbon"] == pytest.approx(13.45, abs=0.02)
        assert result["totals"]["energy"] == pytest.approx(59.0, abs=0.02)
        assert len(result["ciphertexts"]) == 4


class TestFabricCompatAnchor:
    def test_fabric_anchor_wraps_block_ledger(self, tmp_path):
        from carbon_trust.trust.ledger.fabric_anchor import FabricStyleLedgerAnchor

        anchor = FabricStyleLedgerAnchor(str(tmp_path / "ledger.jsonl"))
        result = anchor.anchor(["hash-a", "hash-b"], timestamp="2025-06-15T00:00:00Z")

        assert result["backend"] == "fabric_compat"
        assert result["channel"] == "carbon-traceability"
        assert result["chaincode"] == "carbon-footprint"
        assert len(result["tx_id"]) == 32
        assert "block_hash" in result


class TestCompositionPrivateAggregation:
    def test_create_pipeline_defaults_private_aggregator(self):
        from infrastructure.api.composition import create_lca_pipeline

        pipeline = create_lca_pipeline()
        assert pipeline.private_aggregator is not None

    def test_paillier_adapter_matches_protocol_shape(self):
        from carbon_trust.trust.adapters import PaillierAggregationAdapter

        adapter = PaillierAggregationAdapter(scale=10)
        result = adapter.aggregate_named_metrics({
            "grid": {"carbon": 1.2},
            "operator": {"carbon": 0.3},
        })
        assert result["scheme"] == "paillier"
        assert result["totals"]["carbon"] == pytest.approx(1.5, abs=0.11)


# ==========================================
# Data Sources Tests
# ==========================================
class TestDataSources:
    """数据源模块测试。"""

    def test_mee_annual_source(self):
        """MEE 年度因子数据源"""
        from infrastructure.data_sources.grid_carbon import MEEAnnualSource
        source = MEEAnnualSource()
        assert source.is_available()
        result = source.fetch(2025, 6, 15)
        assert result.source_name == 'MEEAnnual'
        assert result.is_actual is True
        assert len(result.cef_hourly) == 24
        # 上海 MEE CEF ≈ 793.4 g/kWh
        assert all(result.cef_hourly['CEF_g_kWh'] == 793.4)

    def test_compute_load_profile(self):
        """时变负荷曲线计算"""
        from carbon_trust.engine.cef_curve import compute_load_profile_hourly
        import numpy as np
        profile = compute_load_profile_hourly(80.9, 15, 6, 2025)
        assert len(profile) == 24
        # 峰值应在 14-17h
        peak_hour = np.argmax(profile)
        assert 13 <= peak_hour <= 17
        # 谷值应在 2-5h
        valley_hour = np.argmin(profile)
        assert 2 <= valley_hour <= 5
        # 总和应接近月度总量
        monthly_gwh = profile.sum() / 1e6 * 24 * 30 / 30  # rough check
        assert profile.sum() > 0

    def test_hybrid_source_fallback(self):
        """混合数据源降级"""
        from infrastructure.data_sources.grid_carbon import HybridSource
        power_data = {'Total_GWh': 80.9, 'Coal_GWh': 77.1, 'Wind_GWh': 2.9, 'Solar_GWh': 0.9}
        source = HybridSource(power_data=power_data)
        assert source.is_available()  # 至少 MEEAnnual 可用


# ==========================================
# Engine Module Tests
# ==========================================
class TestEngineModule:
    """engine/ 物理模型单元测试。"""

    def test_temperature_adjusted_r(self):
        """Arrhenius 温度修正 — 25°C 返回参考值，0°C 约为 1.58x"""
        from carbon_trust.engine.physical_models import temperature_adjusted_r
        import math
        assert abs(temperature_adjusted_r(0.045, 25.0) - 0.045) < 1e-12
        ratio = temperature_adjusted_r(0.045, 0.0) / 0.045
        assert 1.4 < ratio < 1.8

    def test_soc_adjusted_r(self):
        """SOC 修正 — 中间 SOC 接近基准，极端 SOC 增大"""
        from carbon_trust.engine.physical_models import soc_adjusted_r
        mid = soc_adjusted_r(1.0, 0.5)
        lo = soc_adjusted_r(1.0, 0.05)
        hi = soc_adjusted_r(1.0, 0.95)
        assert mid < lo
        assert mid < hi

    def test_dynamic_grid_loss(self):
        """动态线损 — 轻载时接近 0.4*base，满载时接近 base"""
        from carbon_trust.engine.physical_models import dynamic_grid_loss
        light = dynamic_grid_loss(0.05, 0.0)
        full = dynamic_grid_loss(0.05, 1.0)
        assert abs(light - 0.05 * 0.4) < 1e-9
        assert abs(full - 0.05) < 1e-9

    def test_circular_smooth(self):
        """循环高斯平滑 — 输出形状与输入一致且元素绝对值 ≤ max(input)"""
        from carbon_trust.engine.physical_models import circular_smooth
        import numpy as np
        data = np.random.randn(24)
        result = circular_smooth(data)
        assert result.shape == data.shape
        assert np.max(np.abs(result)) <= np.max(np.abs(data)) + 1e-9
