import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import isolated_home
import router as r

class ActivityTests(unittest.TestCase):
 def setUp(self):
    self.tmp=tempfile.TemporaryDirectory(dir='/tmp');self.addCleanup(self.tmp.cleanup)
    root=Path(self.tmp.name).resolve();state=root/'RouterState';state.mkdir()
    p=patch.multiple(r,DESKTOP_DIR=root/'desktop',GATEWAY_DIR=root/'gateway',STATE=state,CONFIG=state/'config.json');p.start();self.addCleanup(p.stop)
 def test_activity_is_atomic_newest_first_and_capped(self):
    for i in range(103):
     r._record_usage('Codex',activity={'service':'Codex','timestamp':i,'error':False})
    data=r.usage_data()
    self.assertEqual(len(data['activity']),100)
    self.assertEqual(data['activity'][0]['timestamp'],102)
    self.assertEqual(data['activity'][-1]['timestamp'],3)
    self.assertEqual(next(x for x in data['services'] if x['name']=='Codex')['requests'],103)
 def test_missing_measurements_are_omitted_and_bad_model_is_not_saved(self):
    r._record_usage('Codex',activity={'service':'Codex','error':True,'timestamp':1,'duration_ms':4})
    item=r.usage_data()['activity'][0]
    self.assertNotIn('input',item);self.assertNotIn('output',item)
    self.assertNotIn('requested_model',item);self.assertNotIn('actual_model',item)
