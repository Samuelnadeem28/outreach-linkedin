import itertools
import unittest
from unittest.mock import Mock, patch
import sending_reader

class SendingReaderTests(unittest.TestCase):
    def test_empty_compose_waits_for_stability(self):
        driver=Mock();driver.execute_script.return_value=dict(ready=True,empty=True,messages=[])
        with patch('sending_reader.time.monotonic',side_effect=itertools.count(0,.5)),patch('sending_reader.time.sleep'):
            self.assertEqual(sending_reader.read(driver,'Talib'),[])
        self.assertEqual(driver.execute_script.call_count,3)

    def test_loading_is_not_new(self):
        driver=Mock();driver.execute_script.return_value=dict(ready=False,messages=[])
        with patch('sending_reader.time.monotonic',side_effect=[0,0,9]),patch('sending_reader.time.sleep'):
            self.assertIsNone(sending_reader.read(driver,'Talib',timeout=8))

    def test_reports_loading_reason(self):
        driver=Mock();driver.execute_script.return_value=dict(ready=False,reason='No visible message editor found',messages=[])
        diagnostics={}
        with patch('sending_reader.time.monotonic',side_effect=[0,0,16]),patch('sending_reader.time.sleep'):
            self.assertIsNone(sending_reader.read(driver,'Talib',diagnostics=diagnostics))
        self.assertEqual(diagnostics['reason'],'No visible message editor found')

    def test_delayed_reply_wins_over_empty(self):
        driver=Mock();reply=[dict(sender='Talib',text='No thanks')]
        driver.execute_script.side_effect=[dict(ready=True,empty=True,messages=[]),dict(ready=True,messages=reply)]
        with patch('sending_reader.time.monotonic',side_effect=itertools.count(0,.5)),patch('sending_reader.time.sleep'):
            self.assertEqual(sending_reader.read(driver,'Talib'),reply)
