"""Run from the submission directory. A failed or skipped test fails the job."""
from pathlib import Path
import os
import json
import sys
import unittest
import coverage

base = Path(__file__).resolve().parents[1]
os.chdir(base)
sys.path[:0] = [str(base/'project'), str(base/'project/tests')]
out = Path(os.environ.get('LAB4_RESULTS', 'results')).resolve()
out.mkdir(exist_ok=True, parents=True)
failed = False
for name, folder in [('original', 'project/tests'), ('unit','test/unit'), ('integration','test/integration')]:
    cov = coverage.Coverage(source=['project/meal_app'], branch=True, data_file=None, config_file=False)
    cov.start()
    tests = unittest.TestLoader().discover(folder)
    print('===', name, '===', flush=True)
    result = unittest.TextTestRunner(verbosity=2).run(tests)
    cov.stop()
    failed |= not result.wasSuccessful() or bool(result.skipped) or not result.testsRun
    report = out / (name + '.json')
    cov.json_report(outfile=str(report))
    files = json.loads(report.read_text(encoding='utf-8'))['files']
    print('Executed:', [Path(k).name for k,v in files.items() if v['executed_lines']])
    if name == 'unit':
        amounts = next(v for k,v in files.items() if Path(k).name == 'presentation.py')
        print("cents_from_text", amounts['functions']['cents_from_text']['summary'])
        orders = next(v for k,v in files.items() if Path(k).name == 'orders.py')
        target = orders['functions']['OrderService.create_order']['summary']
        print('OrderService.create_order', target)
        failed |= target['covered_lines'] < 0.8 * target['num_statements']
sys.exit(int(failed))
