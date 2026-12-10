"""Isolated local UI fixture; never opens LinkedIn or starts a sender."""
import sys
import tempfile
from pathlib import Path
from datetime import datetime, timedelta
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import memory
temp=tempfile.TemporaryDirectory()
memory.DB=Path(temp.name)/'fixture.sqlite3'
memory.ROOT=Path(temp.name)
import app
import workflow

base='https://www.linkedin.com/messaging/thread/'
now=datetime.now().astimezone()
people=[('lateef','LATEEF AHMED','R u in Dubai as we speak or u work remotely','inbound','Conversation started'),('maya','Maya Thompson',"I'll send the development details tomorrow",'outbound','Qualified'),('simon','Simon Pivec','Thanks, this is interesting. What is the starting price?','inbound','Opportunity'),('jessica','Jessica Pacheco','Hi Jessica, lovely to be connected.','outbound','Connected'),('guy','Guy Tomer','Contact me next month','inbound','Nurture'),('paige','Paige Waterbury','Hi Paige, how are you?','outbound','Call arranged')]
def seed():
    client=app.app.test_client()
    for i,(key,name,text,direction,stage) in enumerate(people):
        url=base+key+'/'
        memory.observe(url,name,[dict(id=key,text=text,direction=direction,date=(now-timedelta(days=2+i)).isoformat(),sender='You' if direction=='outbound' else name)])
        client.post('/api/memory/workflow',json=dict(url=url,action='stage',stage=stage))
        if key=='maya':
            p=workflow.promise_suggestions(next(c for c in memory.all_contacts() if c['url']==url))[0]
            client.post('/api/memory/workflow',json=dict(url=url,action='promise',id=p['id'],status='confirmed',date=(now-timedelta(days=1)).date().isoformat()))
        if key=='guy': client.post('/api/memory/workflow',json=dict(url=url,action='handled'))

@app.app.post('/fixture/reset')
def reset_fixture():
    with memory.connect() as db:
        workflow.init(db)
        db.execute('DELETE FROM relationship_workflow')
    seed()
    return {'ok':True}
seed()
if __name__=='__main__':app.app.run(port=5002,debug=False,use_reloader=False)
