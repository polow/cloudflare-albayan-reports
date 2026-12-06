#!/usr/bin/env python3
from __future__ import annotations
import argparse, asyncio, contextlib, json, logging, os, sqlite3, time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from iaai_auth import AuthError, mint_or_env_token
from iaai_bidder import BidderError, SignalRAuctionClient

LOG=logging.getLogger('iaai_capture')
SCHEMA='''
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
CREATE TABLE IF NOT EXISTS auctions(
 auction_id TEXT PRIMARY KEY, first_seen_utc TEXT NOT NULL,last_seen_utc TEXT NOT NULL,
 farm TEXT,connection_id TEXT,status TEXT NOT NULL,error TEXT);
CREATE TABLE IF NOT EXISTS events(
 id INTEGER PRIMARY KEY AUTOINCREMENT,received_at_utc TEXT NOT NULL,received_epoch REAL NOT NULL,
 auction_id TEXT NOT NULL,event_name TEXT NOT NULL,internal_item_id TEXT,event_when TEXT,
 event_order INTEGER,sequence_number INTEGER,amount NUMERIC,status TEXT,payload_json TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_events_auction_time ON events(auction_id,id);
CREATE INDEX IF NOT EXISTS ix_events_item_time ON events(internal_item_id,id);
CREATE INDEX IF NOT EXISTS ix_events_name_time ON events(event_name,id);
CREATE TABLE IF NOT EXISTS bids(
 id INTEGER PRIMARY KEY AUTOINCREMENT,received_at_utc TEXT NOT NULL,auction_id TEXT NOT NULL,
 internal_item_id TEXT NOT NULL,amount NUMERIC,bidder_id TEXT,bidder_type INTEGER,bid_type INTEGER,
 bid_created_at TEXT,display TEXT,payload_json TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_bids_item_time ON bids(internal_item_id,id);
CREATE TABLE IF NOT EXISTS item_state(
 auction_id TEXT NOT NULL,internal_item_id TEXT NOT NULL,first_seen_utc TEXT NOT NULL,last_seen_utc TEXT NOT NULL,
 last_bid NUMERIC,final_amount NUMERIC,status TEXT,last_event TEXT,last_event_when TEXT,
 PRIMARY KEY(auction_id,internal_item_id));
'''

def now(): return datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z')
def item_id(p): return str(p['InternalAuctionItemId']) if p.get('InternalAuctionItemId') else None
def amount(p):
 for k in ('Amount','CurrentHighBidAmount','AskingAmount'):
  if p.get(k) is not None:return p[k]
 return None
def when(p):
 for k in ('BidCreatedAt','When','CreatedAt'):
  if p.get(k):return str(p[k])
 return None

class Writer:
 def __init__(self,path,q): self.path,self.q=path,q; self.db=None
 def open(self):
  self.path.parent.mkdir(parents=True,exist_ok=True); self.path.touch(mode=0o600, exist_ok=True); os.chmod(self.path,0o600); self.db=sqlite3.connect(self.path,timeout=60)
  self.db.executescript(SCHEMA); self.db.commit()
 def close(self):
  if self.db:
   self.db.execute('PRAGMA wal_checkpoint(TRUNCATE)');self.db.commit();self.db.close();self.db=None
 def auction(self,aid,status,ctx=None,error=None):
  n=now();farm=getattr(ctx,'farm',None) if ctx else None;cid=getattr(ctx,'connection_id',None) if ctx else None
  self.db.execute('''INSERT INTO auctions VALUES(?,?,?,?,?,?,?) ON CONFLICT(auction_id) DO UPDATE SET
   last_seen_utc=excluded.last_seen_utc,farm=COALESCE(excluded.farm,auctions.farm),
   connection_id=COALESCE(excluded.connection_id,auctions.connection_id),status=excluded.status,error=excluded.error''',
   (aid,n,n,farm,cid,status,error))
 def event(self,r):
  aid=r['auction_id'];name=r['event_name'];p=r['payload'];n=r['received_at_utc'];iid=item_id(p);amt=amount(p);ew=when(p)
  self.auction(aid,'CONNECTED')
  status={'ItemSoldEvent':'SOLD','ItemIfBidEvent':'IF_BID','BiddingCompletedEvent':'BIDDING_COMPLETED','BiddingActivatedEvent':'BIDDING_ACTIVE'}.get(name)
  self.db.execute('''INSERT INTO events(received_at_utc,received_epoch,auction_id,event_name,internal_item_id,event_when,event_order,sequence_number,amount,status,payload_json)
   VALUES(?,?,?,?,?,?,?,?,?,?,?)''',(n,r['received_epoch'],aid,name,iid,ew,p.get('Order'),p.get('SequenceNumber'),amt,status,json.dumps(p,ensure_ascii=False,separators=(',',':'))))
  if iid:
   self.db.execute('''INSERT OR IGNORE INTO item_state VALUES(?,?,?,?,?,?,?,?,?)''',(aid,iid,n,n,None,None,'UNKNOWN',None,None))
   last_bid=amt if name=='BidAcceptedEvent' else None
   final=amt if name in ('ItemSoldEvent','ItemIfBidEvent') else None
   self.db.execute('''UPDATE item_state SET last_seen_utc=?,last_bid=COALESCE(?,last_bid),final_amount=COALESCE(?,final_amount),status=COALESCE(?,status),last_event=?,last_event_when=? WHERE auction_id=? AND internal_item_id=?''',
    (n,last_bid,final,status,name,ew,aid,iid))
   if name=='BidAcceptedEvent':
    self.db.execute('''INSERT INTO bids(received_at_utc,auction_id,internal_item_id,amount,bidder_id,bidder_type,bid_type,bid_created_at,display,payload_json)
     VALUES(?,?,?,?,?,?,?,?,?,?)''',(n,aid,iid,p.get('Amount'),p.get('BidderId') or p.get('UserId'),p.get('BidderType'),p.get('BidType'),p.get('BidCreatedAt'),p.get('Display'),json.dumps(p,ensure_ascii=False,separators=(',',':'))))
 async def run(self):
  self.open();count=0
  try:
   while True:
    r=await self.q.get()
    if r is None:self.q.task_done();break
    try:
     if r['kind']=='event':self.event(r);count+=1
     else:self.auction(r['auction_id'],r['status'],r.get('context'),r.get('error'))
     if count and count%100==0:self.db.commit()
    except Exception:LOG.exception('SQLite write failed')
    finally:self.q.task_done()
  finally:
   if self.db:self.db.commit()
   self.close();LOG.info('SQLite writer stopped; events=%d',count)

def attach(client,aid,q):
 original=client._handle_event
 async def handler(name,payload):
  await original(name,payload)
  if not isinstance(payload,dict):payload={'value':payload}
  await q.put({'kind':'event','received_at_utc':now(),'received_epoch':time.time(),'auction_id':aid,'event_name':name,'payload':payload})
 client._handle_event=handler

async def run_one(i,aid,token,q,timeout,hours):
 c=SignalRAuctionClient(aid,token,timeout=timeout,all_events=True);attach(c,aid,q)
 await q.put({'kind':'life','auction_id':aid,'status':'STARTING'})
 try:
  ctx=await c.connect();await q.put({'kind':'life','auction_id':aid,'status':'CONNECTED','context':ctx})
  inv=str(c._invocation_id);c._invocation_id+=1
  await c._send_json({'arguments':[{'CorrelationId':c._correlation_id(),'AuctionId':aid},False,False,None],'invocationId':inv,'target':'JoinAuction','type':1})
  ka=asyncio.create_task(c._keepalive());joined=False
  try:
   end=asyncio.get_running_loop().time()+timeout
   while asyncio.get_running_loop().time()<end:
    try:m=await asyncio.wait_for(c.ws.recv(),max(.1,end-asyncio.get_running_loop().time()))
    except asyncio.TimeoutError:break
    done,res=await c._process_message(m)
    if done and res and res.get('invocationId')==inv:
     if res.get('error'):raise BidderError(f"JoinAuction failed: {res['error']}")
     joined=True;break
  finally:ka.cancel();
  with contextlib.suppress(asyncio.CancelledError):await ka
  if not joined:raise BidderError('JoinAuction did not complete')
  await q.put({'kind':'life','auction_id':aid,'status':'JOINED','context':ctx});LOG.info('[%02d] JOINED %s',i,aid)
  end=asyncio.get_running_loop().time()+hours*3600;ka=asyncio.create_task(c._keepalive())
  try:
   while asyncio.get_running_loop().time()<end:
    try:m=await asyncio.wait_for(c.ws.recv(),max(.1,end-asyncio.get_running_loop().time()))
    except asyncio.TimeoutError:break
    await c._process_message(m)
  finally:
   ka.cancel();
   with contextlib.suppress(asyncio.CancelledError):await ka
  await q.put({'kind':'life','auction_id':aid,'status':'COMPLETED','context':ctx});return True
 except asyncio.CancelledError:raise
 except Exception as e:
  LOG.error('[%02d] FAILED %s: %s',i,aid,e);await q.put({'kind':'life','auction_id':aid,'status':'FAILED','error':str(e),'context':getattr(c,'context',None)});return False
 finally:await c.close()

def ids(path):
 return list(dict.fromkeys(x.strip() for x in Path(path).read_text().splitlines() if x.strip() and not x.lstrip().startswith('#')))

async def main(a):
 aids=ids(a.auction_file)
 if not aids:raise SystemExit('No auction IDs supplied')
 if len(aids)>a.max_auctions:raise SystemExit(f'{len(aids)} IDs supplied; max is {a.max_auctions}')
 db=Path(a.output or f"iaai_capture_{datetime.now().strftime('%Y%m%d')}.sqlite3")
 LOG.info('Capturing %d auctions -> %s; production DB is NOT used',len(aids),db)
 try:
     token = await asyncio.to_thread(
         mint_or_env_token, timeout=a.timeout
     )
 except AuthError as e:
     raise SystemExit(f'Authentication failed: {e}')
 q=asyncio.Queue(maxsize=a.queue_size);w=Writer(db,q);wt=asyncio.create_task(w.run())
 tasks=[asyncio.create_task(run_one(i,x,token,q,a.timeout,a.listen_hours)) for i,x in enumerate(aids,1)]
 try:res=await asyncio.gather(*tasks)
 finally:
  await q.join();await q.put(None);await wt
 print(f'CAPTURE RESULT: {sum(res)}/{len(res)} completed; SQLite={db}')

def cli():
    parser = argparse.ArgumentParser(
        description="Capture IAAI auction events to SQLite only"
    )

    parser.add_argument(
        "--auction-file",
        default="auctions.txt",
        help="One InternalAuctionId per line",
    )

    parser.add_argument(
        "--output",
        help="SQLite path; default iaai_capture_YYYYMMDD.sqlite3",
    )

    parser.add_argument(
        "--max-auctions",
        type=int,
        default=150,
        help="Maximum simultaneous auctions (default 150)",
    )

    parser.add_argument(
        "--listen-hours",
        type=float,
        default=12.0,
        help="Capture duration in hours (default 12)",
    )

    parser.add_argument(
        "--timeout",
        type=float,
        default=20.0,
    )

    parser.add_argument(
        "--queue-size",
        type=int,
        default=20000,
    )

    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )

    try:
        asyncio.run(main(args))
    except KeyboardInterrupt:
        LOG.info("stopped")


if __name__ == "__main__":
    cli()
