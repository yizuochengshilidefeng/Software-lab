"""Controlled timing and ID order. Run separately from the main test suite."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from uuid import UUID

base = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(base/'project'), str(base/'project/tests')]
import test_desktop

for ids in ((1,2), (2,1)):
    print("Same second, order IDs", ids, flush=True)
    with patch('meal_app.orders.now_text', return_value='2026-12-14 09:00:00'), \
         patch('meal_app.orders.uuid4', side_effect=[UUID(int=i) for i in ids]):
        suite = unittest.defaultTestLoader.loadTestsFromModule(test_desktop)
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        print("pass",result.wasSuccessful(), "skipped",result.skipped,flush=True)
