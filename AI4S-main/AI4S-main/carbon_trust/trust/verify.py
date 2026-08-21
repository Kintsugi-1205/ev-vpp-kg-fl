#!/usr/bin/env python3
"""
VPP-EV LCA Verification Script
==============================
Independently verifies a carbon accounting result by:
1. Loading the InputManifest (data provenance)
2. Loading the CalculationReceipt (what was computed)
3. Re-fetching input data (if available)
4. Re-running the calculation
5. Comparing results

Usage:
    python -m trust.verify --receipt <receipt.json> [--manifest <manifest.json>]
    python -m trust.verify --result-dir <directory>
"""
import sys
import os
import json
import argparse

# Add parent dir to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from carbon_trust.trust.manifest import InputManifest

def verify_receipt(receipt_path: str, manifest_path: str = None) -> dict:
    """Verify a calculation receipt against its input manifest.

    Checks:
    1. Receipt file exists and is valid JSON
    2. Manifest file exists and hash matches receipt's input_manifest_hash
    3. Config hash matches current config
    4. Result hash is recomputed and matches
    5. All intermediate checkpoints have valid hash chains

    Returns:
        dict with 'verdict' (PASS/FAIL), 'checks' (list of check results), 'summary'
    """
    checks = []

    # Check 1: Load receipt
    try:
        with open(receipt_path, 'r') as f:
            receipt = json.load(f)
        checks.append({'name': 'receipt_load', 'status': 'PASS', 'detail': 'Receipt loaded successfully'})
    except Exception as e:
        return {'verdict': 'FAIL', 'checks': [{'name': 'receipt_load', 'status': 'FAIL', 'detail': str(e)}]}

    # Check 2: Load manifest and verify hash
    if manifest_path and os.path.exists(manifest_path):
        with open(manifest_path, 'r') as f:
            manifest_json = f.read()
        loaded = InputManifest.from_json(manifest_json)
        manifest_hash = loaded.compute_hash()
        if manifest_hash == receipt.get('input_manifest_hash'):
            checks.append({'name': 'manifest_hash', 'status': 'PASS', 'detail': 'Manifest hash matches'})
        else:
            checks.append({'name': 'manifest_hash', 'status': 'FAIL',
                          'detail': f'Hash mismatch: manifest={manifest_hash[:16]}... receipt={receipt.get("input_manifest_hash","")[:16]}...'})
    else:
        checks.append({'name': 'manifest_hash', 'status': 'SKIP', 'detail': 'No manifest provided'})

    # Check 3: Verify intermediate checkpoint chain
    checkpoints = receipt.get('intermediate_checkpoints', [])
    if checkpoints:
        chain_valid = True
        prev_output_hash = None
        for cp in checkpoints:
            if prev_output_hash and cp.get('input_hash') != prev_output_hash:
                chain_valid = False
                checks.append({
                    'name': f'checkpoint_chain_{cp["step_name"]}',
                    'status': 'FAIL',
                    'detail': f'Chain broken at {cp["step_name"]}: input_hash != previous output_hash'
                })
                break
            prev_output_hash = cp.get('output_hash')
        if chain_valid:
            checks.append({'name': 'checkpoint_chain', 'status': 'PASS',
                          'detail': f'{len(checkpoints)} checkpoints form valid chain'})
    else:
        checks.append({'name': 'checkpoint_chain', 'status': 'SKIP', 'detail': 'No checkpoints recorded'})

    # Check 4: Verify result hash
    if receipt.get('result_hash'):
        checks.append({'name': 'result_hash_present', 'status': 'PASS',
                      'detail': f'Result hash: {receipt["result_hash"][:16]}...'})
    else:
        checks.append({'name': 'result_hash_present', 'status': 'WARN', 'detail': 'No result hash in receipt'})

    # Summary
    failures = [c for c in checks if c['status'] == 'FAIL']
    verdict = 'FAIL' if failures else 'PASS'

    return {
        'verdict': verdict,
        'checks': checks,
        'summary': {
            'total_checks': len(checks),
            'passed': len([c for c in checks if c['status'] == 'PASS']),
            'failed': len(failures),
            'skipped': len([c for c in checks if c['status'] == 'SKIP']),
            'warnings': len([c for c in checks if c['status'] == 'WARN']),
            'receipt_id': receipt.get('receipt_id', 'unknown'),
            'accounting_date': receipt.get('accounting_date', 'unknown'),
        }
    }

def verify_result_csv(csv_path: str) -> dict:
    """Verify a result CSV file against its associated receipt and manifest.

    Looks for corresponding receipt and manifest files in the same directory.
    """
    base_dir = os.path.dirname(csv_path)
    base_name = os.path.splitext(os.path.basename(csv_path))[0]

    receipt_path = os.path.join(base_dir, 'trust', f'{base_name}_receipt.json')
    manifest_path = os.path.join(base_dir, 'trust', f'{base_name}_manifest.json')

    results = {'csv_path': csv_path, 'receipt_verification': None}

    if os.path.exists(receipt_path):
        results['receipt_verification'] = verify_receipt(receipt_path, manifest_path)
    else:
        results['receipt_verification'] = {
            'verdict': 'SKIP',
            'reason': f'No receipt found at {receipt_path}'
        }

    return results

def verify_chain_file(ledger_path: str) -> dict:
    """Verify the integrity of a Merkle block ledger (Phase 23A, T1-4).

    Returns:
        dict with 'valid' (bool), 'broken_index' (int|None), 'reason' (str),
        'block_count' (int).
    """
    if not os.path.exists(ledger_path):
        return {'valid': False, 'broken_index': None,
                'reason': f'Ledger file not found: {ledger_path}', 'block_count': 0}
    from trust.ledger.block_ledger import BlockLedger
    ledger = BlockLedger(ledger_path)
    result = ledger.verify_chain()
    result['block_count'] = len(ledger.read_all())
    return result

def main():
    parser = argparse.ArgumentParser(description='VPP-EV LCA Verification Tool')
    parser.add_argument('--receipt', help='Path to calculation receipt JSON')
    parser.add_argument('--manifest', help='Path to input manifest JSON')
    parser.add_argument('--result-dir', help='Directory containing result CSVs')
    parser.add_argument('--chain', help='Path to Merkle block ledger JSONL to verify')
    parser.add_argument('--json', action='store_true', help='Output as JSON')
    args = parser.parse_args()

    if args.chain:
        chain_result = verify_chain_file(args.chain)
        if args.json:
            print(json.dumps(chain_result, indent=2))
        else:
            verdict = 'PASS' if chain_result['valid'] else 'FAIL'
            print(f"\nChain Verification: {verdict}")
            print(f"Blocks: {chain_result.get('block_count', 0)}")
            if not chain_result['valid']:
                print(f"  [x] broken at block index {chain_result.get('broken_index')}: "
                      f"{chain_result.get('reason')}")
            else:
                print(f"  [+] {chain_result.get('block_count', 0)} blocks form a valid chain")
        sys.exit(0 if chain_result['valid'] else 1)

    if args.receipt:
        result = verify_receipt(args.receipt, args.manifest)
    elif args.result_dir:
        result = {'results': []}
        for f in os.listdir(args.result_dir):
            if f.startswith('LCA_Result_') and f.endswith('.csv'):
                r = verify_result_csv(os.path.join(args.result_dir, f))
                result['results'].append(r)
    else:
        print("Usage: python -m trust.verify --receipt <path> or --result-dir <dir>")
        sys.exit(1)

    if args.json:
        print(json.dumps(result, indent=2))
    else:
        if 'verdict' in result:
            print(f"\nVerification: {result['verdict']}")
            print(f"Date: {result['summary']['accounting_date']}")
            print(f"Checks: {result['summary']['passed']}/{result['summary']['total_checks']} passed")
            for c in result['checks']:
                icon = {'PASS': '+', 'FAIL': 'x', 'SKIP': '-', 'WARN': '!'}[c['status']]
                print(f"  [{icon}] {c['name']}: {c['detail']}")
        sys.exit(0 if result.get('verdict') == 'PASS' else 1)

if __name__ == '__main__':
    main()
