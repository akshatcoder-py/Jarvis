import os
import pytest
from app import create_app, db

@pytest.fixture
def client(tmp_path):
    app = create_app({'TESTING': True, 'JWT_SECRET_KEY': 'x'*40, 'SQLALCHEMY_DATABASE_URI': 'sqlite:///' + str(tmp_path/'test.db'), 'RATELIMIT_ENABLED': False})
    with app.app_context(): db.create_all()
    with app.test_client() as c: yield c
    with app.app_context(): db.drop_all()

def register_login(c, email):
    data={'email':email,'password':'verysecure123'}
    assert c.post('/auth/register',json=data).status_code == 201
    return {'Authorization':'Bearer '+c.post('/auth/login',json=data).json['access_token']}

def test_auth_validation(client):
    assert client.get('/notes').status_code == 401
    assert client.post('/auth/register',json={'email':'bad','password':'x'}).status_code == 400
    h=register_login(client,'a@example.com')
    assert client.get('/me',headers=h).json['email']=='a@example.com'
    assert client.post('/auth/login',json={'email':'a@example.com','password':'wrongpassword'}).status_code == 401

def test_confirmation_and_isolation(client):
    a=register_login(client,'a@example.com'); b=register_login(client,'b@example.com')
    p=client.post('/confirmations',headers=a,json={'action':'create_note','arguments':{'title':'private','body':'secret'}})
    assert p.status_code == 201
    cid=p.json['confirmation_id']
    assert client.get('/notes',headers=a).json == []
    assert client.post(f'/confirmations/{cid}/confirm',headers=b,json={'confirm':True}).status_code == 404
    assert client.post(f'/confirmations/{cid}/confirm',headers=a,json={'confirm':False}).status_code == 400
    result=client.post(f'/confirmations/{cid}/confirm',headers=a,json={'confirm':True})
    assert result.status_code == 200
    assert client.post(f'/confirmations/{cid}/confirm',headers=a,json={'confirm':True}).status_code == 404
    assert client.get('/notes',headers=b).json == []
    assert client.post('/confirmations',headers=b,json={'action':'delete_note','arguments':{'id':result.json['result']['id']}}).status_code == 404

def test_tasks_and_invalid_actions(client):
    h=register_login(client,'a@example.com')
    assert client.post('/confirmations',headers=h,json={'action':'exec','arguments':{}}).status_code == 400
    p=client.post('/confirmations',headers=h,json={'action':'create_task','arguments':{'title':'work'}}).json
    task=client.post('/confirmations/'+p['confirmation_id']+'/confirm',headers=h,json={'confirm':True}).json['result']
    p=client.post('/confirmations',headers=h,json={'action':'update_task','arguments':{'id':task['id'],'done':True}}).json
    assert client.post('/confirmations/'+p['confirmation_id']+'/confirm',headers=h,json={'confirm':True}).json['result']['done'] is True
    assert client.post('/chat',headers=h,json={'message':'hello'}).status_code == 503

def test_expiry(client):
    from datetime import datetime, timedelta
    from app import Confirmation
    h=register_login(client,'a@example.com')
    cid=client.post('/confirmations',headers=h,json={'action':'create_task','arguments':{'title':'x'}}).json['confirmation_id']
    with client.application.app_context():
        c=db.session.get(Confirmation,cid); c.expires_at=datetime.utcnow()-timedelta(seconds=1); db.session.commit()
    assert client.post('/confirmations/'+cid+'/confirm',headers=h,json={'confirm':True}).status_code == 404


def test_versioned_history_and_isolation(client, monkeypatch):
    import openai
    from types import SimpleNamespace
    seen = []
    class Responses:
        def create(self, **kwargs):
            seen.append(kwargs['input'][:])
            return SimpleNamespace(output=[], output_text='answer')
    class FakeClient:
        def __init__(self, **kwargs): self.responses = Responses()
    monkeypatch.setenv('OPENAI_API_KEY', 'test')
    monkeypatch.setattr(openai, 'OpenAI', FakeClient)
    a=register_login(client,'a@example.com'); b=register_login(client,'b@example.com')
    first=client.post('/api/v1/chat', headers=a, json={'message':'hello'})
    assert first.status_code == 200
    cid=first.json['conversation_id']
    assert client.post('/api/v1/chat',headers=b,json={'message':'steal','conversation_id':cid}).status_code == 404
    assert client.get(f'/api/v1/conversations/{cid}/messages', headers=b).status_code == 404
    second=client.post('/api/v1/chat',headers=a,json={'message':'again','conversation_id':cid})
    assert second.status_code == 200
    assert [x['content'] for x in seen[1]] == ['hello', 'answer', 'again']
    messages=client.get(f'/api/v1/conversations/{cid}/messages',headers=a).json
    assert len(messages) == 4 and all(m['created_at'].endswith('Z') for m in messages)
    assert client.get('/api/v1/conversations',headers=b).json == []


def test_calculator_and_summary():
    from jarvis.api import read_tool
    assert read_tool('calculator', {'expression':'(2+3)*4'}, 1) == {'result':20}
    for expression in ['__import__("os")', '1/0', '2**100']:
        with pytest.raises(ValueError): read_tool('calculator', {'expression':expression}, 1)
    assert read_tool('summarize', {'text':'one two'}, 1)['summary'] == 'one two'
