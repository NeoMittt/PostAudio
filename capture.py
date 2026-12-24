"""Windows x64 WASAPI shared capture. COM interfaces stay on the recording thread."""
import ctypes as c
import uuid
import threading
import struct
import time
import numpy as np

P, U, L, Q = c.c_void_p, c.c_uint, c.c_long, c.c_longlong
ref = c.byref
ole = c.windll.ole32
def guid(s):
    return (c.c_byte*16).from_buffer_copy(uuid.UUID(s).bytes_le)

def check(hr):
    if hr < 0:
        raise RuntimeError(f'Windows HRESULT 0x{hr & 0xffffffff:08X}')

def call(obj, slot, *args):
    addr = c.cast(obj, c.POINTER(c.POINTER(P)))[0][slot]
    fn = c.WINFUNCTYPE(L, P, *(type(a) if isinstance(a,c._SimpleCData) else P for a in args))
    hr = fn(addr)(obj,*args)
    check(hr)
    return hr

def release(*objs):
    for obj in objs:
        if obj:
            call(obj,2)

CLIENT = guid('1cb9ad4c-dbfa-4c32-b178-c2f568a703b2')
def enumerator():
    ptr=P()
    check(ole.CoCreateInstance(guid('bcde0395-e52f-467c-8e3d-c4579291692e'),None,23,
          guid('a95664d2-9614-4f35-a746-de8db63617e6'),ref(ptr)))
    return ptr

def devices(flow):
    enum=enumerator()
    coll=P()
    out={}
    try:
        call(enum,3,U(flow),U(1),ref(coll))
        count=U()
        call(coll,3,ref(count))
        for i in range(count.value):
            dev,store,did=P(),P(),P()
            value=(Q*3)()
            try:
                call(coll,4,U(i),ref(dev))
                call(dev,5,ref(did))
                call(dev,4,U(0),ref(store))
                key=uuid.UUID('a45c254e-df1c-4efd-8020-67d146a850e0').bytes_le+struct.pack('<I',14)
                call(store,5,c.c_char_p(key),value)
                out[f'{i+1}. {c.wstring_at(value[1])}']=c.wstring_at(did)
            finally:
                ole.PropVariantClear(value)
                ole.CoTaskMemFree(did)
                release(store,dev)
        return out
    finally:
        release(coll,enum)

# Hold callback objects until COM releases its last reference.
_pending={}
def process_client(pid,exclude=False):
    done=threading.Event()
    result=P()
    status=L(-1)
    count=1
    @c.WINFUNCTYPE(U,P)
    def add(this):
        nonlocal count
        count+=1
        return count
    @c.WINFUNCTYPE(U,P)
    def drop(this):
        nonlocal count
        count-=1
        if not count:
            _pending.pop(this,None)
        return count
    allowed=[uuid.UUID(s).bytes_le for s in ('00000000-0000-0000-c000-000000000046',
        '94ea2b94-e9cc-49e0-c0ff-ee64ca8f5b90','41d949ab-9862-444a-80f6-c261334da5eb')]
    @c.WINFUNCTYPE(L,P,P,c.POINTER(P))
    def query(this,iid,out):
        out[0]=None
        if c.string_at(iid,16) not in allowed:
            return -2147467262
        out[0]=this
        add(this)
        return 0
    @c.WINFUNCTYPE(L,P,P)
    def complete(this,op):
        try:
            call(P(op),3,ref(status),ref(result))
        except Exception:
            status.value=-1
        done.set()
        return 0
    callbacks=(query,add,drop,complete)
    table=(P*4)(*(c.cast(f,P) for f in callbacks))
    obj=P(c.addressof(table))
    params=(U*3)(1,pid,int(exclude))
    variant=(Q*3)(65,12,c.addressof(params))
    op=P()
    _pending[c.addressof(obj)]=(obj,table,callbacks,variant,params)
    try:
        check(c.windll.Mmdevapi.ActivateAudioInterfaceAsync(
            c.c_wchar_p('VAD\\Process_Loopback'),CLIENT,variant,ref(obj),ref(op)))
        if not done.wait(8):
            raise RuntimeError('Нет ответа от WASAPI')
        check(status.value)
        return result
    finally:
        release(op)
        drop(c.addressof(obj))

RATE=48000
class Source:
    def __init__(self,device,mic=False):
        self.client,self.reader=P(),P()
        self.started=False
        try:
            if isinstance(device,tuple):
                self.client=process_client(device[1],exclude=True)
            elif isinstance(device,int):
                self.client=process_client(device)
            else:
                enum,dev=enumerator(),P()
                try:
                    call(enum,5,c.c_wchar_p(device),ref(dev))
                    call(dev,3,CLIENT,U(23),None,ref(self.client))
                finally:
                    release(dev,enum)
            fmt=struct.pack('<HHIIHHH',1,2,RATE,RATE*4,4,16,0)
            flags=0x88000000 | (0 if mic else 0x20000)
            call(self.client,3,U(0),U(flags),Q(1000000),Q(0),c.c_char_p(fmt),None)
            call(self.client,14,guid('c8adbd64-e71e-48a0-a4de-185c395cd317'),ref(self.reader))
        except Exception:
            self.close()
            raise
    def start(self):
        call(self.client,10)
        self.started=True
    def packets(self):
        data,n,flags,stamp=P(),U(),U(),Q()
        while True:
            call(self.reader,5,ref(n))
            if not n.value:
                return
            call(self.reader,3,ref(data),ref(n),ref(flags),None,ref(stamp))
            if not n.value:
                return
            try:
                raw=bytes(n.value*4) if flags.value&2 else c.string_at(data,n.value*4)
                t=stamp.value/1e7
                now=time.perf_counter()
                if flags.value&4 or abs(now-t)>2:
                    t=now-n.value/RATE
            finally:
                call(self.reader,4,n)
            yield t,np.frombuffer(raw,'<i2').reshape(-1,2)
    def close(self):
        try:
            if self.started:
                call(self.client,11)
        finally:
            release(self.reader,self.client)
