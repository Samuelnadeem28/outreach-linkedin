import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import memory
import app

URL='https://www.linkedin.com/messaging/thread/example/'
class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.old=memory.DB;memory.DB=Path(self.tmp.name)/'test.sqlite3'
        with memory.connect() as db: db.execute("INSERT INTO settings VALUES ('token','test-token')")
        self.client=app.app.test_client()
    def tearDown(self):
        memory.DB=self.old;self.tmp.cleanup()
    def test_reply_survives_stale_observation(self):
        memory.observe(URL,'Riya',[dict(sender='Riya',text='Hello',direction='inbound')])
        memory.observe(URL,'Riya',[dict(sender='Me',text='Hi',direction='outbound')])
        self.assertTrue(memory.blocked(URL))
    def test_optout_survives_restart_and_stale_import(self):
        memory.observe(URL,'Riya',[dict(text='Please stop messaging',direction='inbound')])
        memory.observe(URL,'Riya',[])
        self.assertEqual(memory.all_contacts()[0]['status'],'dnc')
    def test_manual_name_survives_scrape(self):
        memory.update(URL,dict(name='Riya Yadav'))
        memory.observe(URL,'Wrong',[])
        self.assertEqual(memory.all_contacts()[0]['name'],'Riya Yadav')
    def test_profile_alias_blocks(self):
        profile='https://www.linkedin.com/in/riya/'
        memory.observe(URL,'Riya',[dict(text='unsubscribe',direction='inbound')],profile)
        self.assertTrue(memory.blocked(profile))
    def test_unknown_direction_blocks(self):
        memory.observe(URL,'Riya',[dict(text='Hello',direction='unknown')])
        self.assertTrue(memory.blocked(URL))
    def test_outbound_due_default(self):
        c=memory.observe(URL,'Riya',[dict(text='Hello',direction='outbound')])
        self.assertEqual(c['status'],'no_reply');self.assertGreater(c['due'],0)
    def test_idempotent_observation(self):
        for _ in range(3):memory.observe(URL,'Riya',[])
        self.assertEqual(len(memory.all_contacts()),1)
    def test_extension_requires_pairing(self):
        r=self.client.post('/api/memory/sync',json={},headers={'Origin':'chrome-extension://abc'})
        self.assertEqual(r.status_code,401)
    def test_cross_origin_rejected(self):
        self.assertEqual(self.client.get('/api/memory',headers={'Origin':'https://evil.example'}).status_code,403)
    def test_export_formula_escape(self):
        memory.update(URL,dict(name='=1+1'))
        self.assertIn("'=1+1",self.client.get('/api/memory/export').text)
    def test_invalid_url(self):
        self.assertEqual(self.client.post('/api/memory/contact',json={'url':'https://evil.example','name':'X'}).status_code,400)
    def test_reset_keeps_live_worker(self):
        class Worker:
            def is_alive(self):return True
        with patch.object(app,'automation_thread',Worker()):
            self.assertEqual(self.client.post('/reset').status_code,409)
            self.assertTrue(app.stop_event.is_set())
        app.stop_event.clear()
    def test_full_name_match(self):
        self.assertFalse(app._names_match_simple('Riya Yadav','Riya Sharma'))
        self.assertTrue(app._names_match_simple('Riya Yadav','RIYA YADAV'))
    def test_original_screens(self):
        html=self.client.get('/').text
        for name in ('setup','messages','library','controls','leads','scraper','dashboard','followups'):
            self.assertIn('id="view-'+name+'"',html)
if __name__=='__main__':unittest.main()
