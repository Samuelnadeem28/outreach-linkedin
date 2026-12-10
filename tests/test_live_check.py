import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
import app
import live_check
import memory
import workflow

URL='https://www.linkedin.com/messaging/thread/james/'

class LiveCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.old=memory.DB;memory.DB=Path(self.tmp.name)/'test.sqlite3'
        live_check.stop_event.clear();live_check.set_progress(running=False,done=0,total=0,results=[],error='')
    def tearDown(self):
        live_check.stop_event.clear();memory.DB=self.old;self.tmp.cleanup()
    def preview(self,name,direction='outbound'):
        with memory.connect() as db:
            db.execute('INSERT INTO inbox_previews VALUES (?,?)',(name,json.dumps(dict(key=name,name=name,preview='You: Hello',direction=direction))))

    def test_verified_recipient_beats_first_name_preview_collision(self):
        memory.observe(URL,'James Conway',[dict(sender='You',text='Hi James',direction='outbound')])
        self.preview('James Conway');self.preview('James Smith','inbound')
        a=memory.outreach_assessment(URL,'James')
        self.assertEqual(a['status'],'no_reply');self.assertEqual(a['matched_name'],'James Conway');self.assertTrue(a['identity_verified'])
        self.assertEqual(memory.outreach_state(URL,'Wrong Person'),'needs_check')

    def test_same_verified_person_reply_still_blocks(self):
        memory.observe(URL,'James Conway',[dict(sender='You',text='Hi',direction='outbound')])
        self.preview('James Conway','inbound')
        self.assertEqual(memory.outreach_state(URL,'James'),'replied')

    def test_missing_recipient_link_is_not_guessed_from_first_name(self):
        self.preview('James Conway')
        self.assertEqual(memory.outreach_state(URL,'James'),'needs_check')

    def test_full_146_row_list_is_retained_in_order(self):
        data=dict(names='\n'.join('Person '+str(i) for i in range(146)),urls='\n'.join('https://www.linkedin.com/messaging/thread/'+str(i)+'/' for i in range(146)))
        rows=live_check.recipients(data)
        self.assertEqual(len(rows),146);self.assertEqual(rows[-1][0],'Person 145')
        data['names']='James\n\nElad'
        with self.assertRaises(ValueError):live_check.recipients(data)

    def test_start_passes_entire_list_to_read_only_worker(self):
        data=dict(names='\n'.join('Person '+str(i) for i in range(146)),urls='\n'.join('https://www.linkedin.com/messaging/thread/'+str(i)+'/' for i in range(146)),li_at='test-only',own_name='Samuel Nadeem')
        with patch('live_check.threading.Thread') as worker:
            result=live_check.start(app,data)
            self.assertEqual(result['total'],146)
            self.assertEqual(len(worker.call_args.kwargs['args'][1]),146)
            worker.return_value.start.assert_called_once()
        live_check.set_progress(running=False)

    def test_incoming_live_message_saved_without_scrolling_or_sending(self):
        driver=Mock();driver.current_url=URL;driver.execute_script.side_effect=[True,None]
        api=Mock();api._logged_out.return_value=False;api._read_header_name.return_value='James Conway'
        api._names_match_simple.side_effect=app._names_match_simple
        api._scrape_full_transcript.return_value=[dict(sender='James Conway',text='Thanks, tell me more',time='Today')]
        result=live_check.inspect(driver,api,'James',URL,'Samuel Nadeem')
        self.assertEqual(result['status'],'replied');self.assertTrue(memory.blocked(URL))
        driver.get.assert_called_once_with(URL)
        self.assertFalse(any('scrollTop' in c.args[0] for c in driver.execute_script.call_args_list))
        driver.find_element.assert_not_called()

    def test_outbound_live_history_routes_followup_and_preserves_optout(self):
        driver=Mock();driver.current_url=URL;driver.execute_script.return_value=None
        api=Mock();api._logged_out.return_value=False;api._read_header_name.return_value='James Conway';api._names_match_simple.side_effect=app._names_match_simple
        api._scrape_full_transcript.return_value=[dict(sender='Samuel Nadeem',text='Hi James',time='Sep 15')]
        # Ready first, then scrolls and profile lookup.
        driver.execute_script.return_value=True
        with patch.object(live_check.stop_event,'wait'):
            # Avoid treating the fixture boolean as a profile URL.
            driver.execute_script.side_effect=lambda script: None if 'href||null' in script else True
            result=live_check.inspect(driver,api,'James',URL,'Samuel Nadeem')
        self.assertEqual(result['status'],'no_reply')
        memory.update(URL,{'status':'dnc'})
        self.assertEqual(memory.outreach_state(URL,'James'),'dnc')

    def test_review_146_verified_rows_uses_history_not_first_names(self):
        names=[];urls=[]
        for i in range(146):
            url='https://www.linkedin.com/messaging/thread/'+str(i)+'/'
            name='Person'+str(i)
            memory.observe(url,name+' Surname',[dict(sender='You',text='Hello',direction='outbound')])
            self.preview(name+' Surname');names.append(name);urls.append(url)
        rows=workflow.review_rows(dict(names='\n'.join(names),urls='\n'.join(urls),followups=[['Following up, [Name]']],openers=[['Hello']],sequence_mode=False))
        self.assertEqual(len(rows),146);self.assertTrue(all(r['eligible'] and r['kind']=='follow-up' for r in rows))

    def test_separate_sender_blocked_during_live_check(self):
        live_check.set_progress(running=True)
        try:self.assertEqual(app.app.test_client().post('/start',json={}).status_code,409)
        finally:live_check.set_progress(running=False)

if __name__=='__main__':unittest.main()
