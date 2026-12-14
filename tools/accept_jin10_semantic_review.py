"""Record an explicitly selected, completed source-pinned agent review.

This verifies the submitted review's bindings; it does not perform or certify
semantic review itself. The coordinator chooses each review after receiving the
reviewer's completion report.
"""
import argparse
import hashlib
import json
from pathlib import Path
import jin10_batch as batch

def accept(path):
    path = Path(path).resolve()
    work = batch.WORK.resolve()
    assert path.is_relative_to(work / 'reviews')
    review = batch.load(path)
    assert review['whole_sources_read'] is True
    job, revision = review['job_id'], review['revision']
    receipt_path = batch._target(job, revision) / 'receipt.json'
    receipt_pin = hashlib.sha256(receipt_path.read_bytes()).hexdigest()
    assert receipt_pin == review['receipt_sha256']
    queue = batch.read_queue()
    receipt = batch._verified_receipt(receipt_path, queue)
    assert receipt['candidate_sha256'] == review['candidate_sha256']
    assert receipt['artifact_sha256']['support.zip'] == review['support_sha256']
    source = {x['record_id']: x['content_hash']['value'] for x in batch.show(job)['raw']}
    decisions = review['source_decisions']
    assert len(decisions) == len(source) == review['source_count']
    assert {d['source_record_id']: d['content_sha256'] for d in decisions} == source
    assert all(d['decision'].strip() for d in decisions)
    assert receipt['events'] == review['event_count']
    ledger_path = work / 'coordinator_acceptance.json'
    ledger = batch.load(ledger_path)
    ledger['jobs'][job] = {
        'status': 'accepted', 'revision': revision,
        'reviewer': review['reviewer'], 'reviewer_model': review['model'],
        'receipt_sha256': receipt_pin,
        'semantic_review': path.relative_to(work).as_posix(),
        'semantic_review_sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
        'reason': 'Assigned reviewer independently read every source and candidate, recorded per-source decisions and built the corrected immutable revision. Coordinator verified source/receipt/candidate bindings. Whole-window cross-source review still required; this is not independent gold accuracy certification.'}
    ledger_path.write_text(json.dumps(ledger, ensure_ascii=False, indent=2), encoding='utf8')
    return {k: receipt[k] for k in ['job_id', 'revision', 'sources', 'events', 'validation']}

if __name__ == '__main__':
    p = argparse.ArgumentParser(); p.add_argument('review'); args = p.parse_args()
    print(json.dumps(accept(args.review), ensure_ascii=False))
