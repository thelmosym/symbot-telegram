"""Verifica a interface instalada, sem conectar ao Telegram."""
import inspect
import telethon
from telethon import functions, types

def check():
    if telethon.__version__ != '1.45.0':
        raise RuntimeError('Versão inesperada do Telethon: '+telethon.__version__)
    for name,fields in [('GetForumTopicsRequest',{'offset_date','offset_id','offset_topic','limit'}),('GetForumTopicsByIDRequest',{'topics'}),('CreateForumTopicRequest',{'title','random_id','icon_color','icon_emoji_id'}),('EditForumTopicRequest',{'topic_id','title'})]:
        cls=getattr(functions.messages,name,None) or getattr(functions.channels,name,None)
        assert cls is not None, name
        params=set(inspect.signature(cls).parameters)
        assert fields <= params and bool({'peer','channel'} & params), (name,params)
    assert {'from_peer','to_peer','id','random_id','top_msg_id','silent','drop_author','drop_media_captions'} <= set(inspect.signature(functions.messages.ForwardMessagesRequest).parameters)
    assert {'title','about','megagroup','forum'} <= set(inspect.signature(functions.channels.CreateChannelRequest).parameters)
    for name in ['Message','MessageService','UpdateMessageID','MessageActionTopicCreate','Channel']:
        assert hasattr(types,name), name
    print('Interface Telethon validada:',telethon.__version__)
if __name__=='__main__': check()
