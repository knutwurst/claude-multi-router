import hashlib,json,threading,time

from sessions import blocks,digest,strip,system_parts

WINDOW_SECONDS=300
MIN_TOKENS=4096
MIN_SHARE=0.8
STOP_TOKENS=20000
STOP_AFTER=2
MAX_CHATS=200


class CacheIgnored(ValueError):
    pass


class CacheGuard:
    def __init__(self):
        self.lock=threading.Lock();self.chats=[]

    def before(self,service,model,request):
        now=time.monotonic();hashes=[digest(x) for x in blocks(request.get('messages'))]
        setup=digest([system_parts(request.get('system')),strip(request.get('tools') or [])])
        with self.lock:
            self.chats=[x for x in self.chats if now-x['time']<WINDOW_SECONDS][-MAX_CHATS:]
            known=[x for x in self.chats if x['key']==(service,model) and len(x['hashes'])<len(hashes) and hashes[:len(x['hashes'])]==x['hashes']]
            previous=max(known,key=lambda x:len(x['hashes']),default=None)
            if previous and previous['misses']>=STOP_AFTER:
                lost=previous['lost'];previous.update(misses=0,lost=0)
                raise CacheIgnored(f'Stopped to protect your limit: {service} ignored the cache {STOP_AFTER} times in a row and charged about {lost:,} tokens again. Send your message again to continue anyway.')
        return {'key':(service,model),'hashes':hashes,'setup':setup,'previous':previous}

    def after(self,check,usage):
        previous=check['previous'];usage=usage if isinstance(usage,dict) else {}
        usage=usage.get('cache_basis') or usage
        total,cached=usage.get('input'),usage.get('cached')
        entry={'key':check['key'],'hashes':check['hashes'],'setup':check['setup'],'time':time.monotonic(),'input':total or 0,'misses':0,'lost':0}
        state='new'
        if previous and type(total) is int:
            expected=min(previous['input'],total)
            if expected<MIN_TOKENS:state='small'
            elif type(cached) is int and cached>=MIN_SHARE*expected:state='hit'
            else:
                state='unreported' if type(cached) is not int else 'changed' if previous['setup']!=check['setup'] else 'missed'
                lost=expected-(cached or 0)
                if lost>=STOP_TOKENS:entry.update(misses=previous['misses']+1,lost=previous['lost']+lost)
        elif previous:state='unreported';entry['input']=previous['input']
        with self.lock:self.chats.append(entry)
        return state
