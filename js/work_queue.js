"use strict";
// Bounded priority queues. Normal reading takes precedence over thumbnails.
function workQueue({workers=4,maxPending=128,maxWait=45000,lowWorkers=workers}={}){
 let active=0,lowActive=0;const high=[],low=[];
 function run(){
  while(active<workers){
   const job=high.shift()||(lowActive<lowWorkers?low.shift():null);if(!job)return;
   clearTimeout(job.timer);if(job.cancelled)continue;
   active++;if(job.low)lowActive++;
   let done=false;const finish=()=>{if(done)return;done=true;active--;if(job.low)lowActive--;run();};
   try{job.start(finish);}catch(e){finish();job.reject(e);}
  }
 }
 return function enqueue(start,reject,lowPriority=false){
  if(high.length+low.length>=maxPending){reject(new Error("Queue full"));return;}
  const list=lowPriority?low:high,job={start,reject,low:lowPriority,cancelled:false};
  job.timer=setTimeout(()=>{job.cancelled=true;const i=list.indexOf(job);if(i>=0)list.splice(i,1);reject(new Error("Queue timeout"));},maxWait);
  list.push(job);run();
 };
}
module.exports={workQueue};
