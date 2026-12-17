import {closeSync, openSync, readSync, readdirSync, statSync} from 'node:fs';
import {join} from 'node:path';

// A turn has a private DSH_HOME. SDK notifications alone may omit child sessions.
// Tail completed JSONL records once, never forwarding content or partial streams.
export function watchUsage(home, notify){
  const base=join(home,'sessions'), cursors=new Map(), totals={};
  let dirty=false;
  function record(cursor,line){
    if (!line.includes('assistant/message') && !line.includes('subagent/descriptor') && !line.includes('"session"')) return;
    let evt;
    try {evt=JSON.parse(line);} catch {return;}
    if(evt.type==='session') cursor.stage=evt.parentSession?'other':'main';
    if(evt.type==='subagent/descriptor'){
      const label=evt.data.label||'';
      cursor.stage=label.endsWith(' · 异常页复核')?'review':label.endsWith(' · 汇总')?'summary':
        / 第 \d+–\d+ 页$/.test(label)?'write':'other';
    }
    const usage=evt.type==='assistant/message' && evt.data.usage;
    if(!usage) return;
    const bucket=totals[cursor.stage]??={sessions:0};
    if(!cursor.counted){cursor.counted=true;bucket.sessions++;}
    for(const k of ['inputTokens','cacheReadTokens','outputTokens','totalTokens'])
      bucket[k]=(bucket[k]||0)+(Number.isSafeInteger(usage[k])?usage[k]:0);
    dirty=true;
  }
  function scan(){
    try {
      for(const rel of readdirSync(base,{recursive:true})){
        if(!rel.endsWith('session.v4.jsonl')) continue;
        const file=join(base,rel);
        const cursor=cursors.get(file)||{stage:'other',offset:0};
        cursors.set(file,cursor);
        let fd;
        try{
          const size=statSync(file).size-cursor.offset;
          if(size<=0) continue;
          fd=openSync(file,'r');
          const bytes=Buffer.allocUnsafe(size);
          const n=readSync(fd,bytes,0,size,cursor.offset);
          const end=bytes.subarray(0,n).lastIndexOf(10)+1;
          if(end){
            for(const line of bytes.toString('utf8',0,end).split('\n')) record(cursor,line);
            cursor.offset+=end;
          }
        }catch{ /* A writer may still be creating a session. */ }
        finally{if(fd!==undefined)closeSync(fd);}
      }
      if(dirty){notify(totals);dirty=false;}
    }catch{ /* Telemetry must never fail a study task. */ }
  }
  const timer=setInterval(scan,2000);
  timer.unref();
  return ()=>{clearInterval(timer);scan();};
}
